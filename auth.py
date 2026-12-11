"""JWT authentication, password hashing, and local user/outbox persistence."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import bcrypt  # type: ignore
except ImportError:  # pragma: no cover
    bcrypt = None  # type: ignore

try:
    import psycopg  # type: ignore
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LEN = 6
DEFAULT_JWT_TTL = 24 * 60 * 60


class AuthError(Exception):
    """Raised on validation, registration, login, or token errors."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_credentials(email: str, password: str) -> str:
    clean_email = normalize_email(email)
    if not clean_email or not EMAIL_RE.match(clean_email):
        raise AuthError("Please enter a valid email address.", status=400)
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LEN:
        raise AuthError(
            f"Password must be at least {MIN_PASSWORD_LEN} characters long.",
            status=400,
        )
    return clean_email


def hash_password(password: str) -> str:
    """Hash a password using bcrypt (or PBKDF2-SHA256 fallback)."""
    raw = password.encode("utf-8")
    if bcrypt is not None:
        return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("utf-8")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", raw, salt.encode("utf-8"), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt or PBKDF2 hash."""
    if not stored_hash:
        return False
    raw = password.encode("utf-8")
    if stored_hash.startswith("pbkdf2_sha256$"):
        parts = stored_hash.split("$", 2)
        if len(parts) != 3:
            return False
        _, salt, expected = parts
        actual = hashlib.pbkdf2_hmac("sha256", raw, salt.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(actual, expected)
    if bcrypt is not None:
        try:
            return bool(bcrypt.checkpw(raw, stored_hash.encode("utf-8")))
        except ValueError:
            return False
    return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_jwt(email: str, secret: str, ttl_seconds: int = DEFAULT_JWT_TTL) -> str:
    """Sign a standard HS256 JWT token for the registered user email."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": email,
        "email": email,
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_jwt(token: str, secret: str) -> Dict[str, Any]:
    """Validate an HS256 JWT signature and expiration, returning claims."""
    if not token or not isinstance(token, str):
        raise AuthError("Missing authentication token.", status=401)
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthError("Invalid JWT token format.", status=401)
    h_b64, p_b64, sig_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise AuthError("Invalid JWT signature.", status=401)
        header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            raise AuthError("Unsupported JWT algorithm.", status=401)
        claims = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError(f"Invalid JWT payload: {exc}", status=401) from exc

    exp = claims.get("exp")
    if exp is not None and time.time() > float(exp):
        raise AuthError("Session expired. Please log in again.", status=401)
    if not claims.get("email") and not claims.get("sub"):
        raise AuthError("JWT missing subject claim.", status=401)
    return claims


class UserStore:
    """Thread-safe user store (PostgreSQL via DATABASE_URL, or JSON fallback)
    with bcrypt password hashing and HS256 JWT tokens."""

    def __init__(
        self,
        users_path: Optional[Path] = None,
        secret_path: Optional[Path] = None,
        database_url: Optional[str] = None,
    ):
        base_dir = Path(os.getenv("AUTH_DIR", ".auth"))
        self.users_path = Path(users_path) if users_path else base_dir / "users.json"
        self.secret_path = Path(secret_path) if secret_path else base_dir / "jwt_secret"
        resolved_db = (
            database_url
            if database_url is not None
            else ("" if users_path is not None else os.getenv("DATABASE_URL", ""))
        ).strip()
        self.database_url = resolved_db
        self.backend_name = "postgres" if self.database_url else "json"
        self._lock = threading.Lock()
        self._pg_initialized = False

    def _get_secret(self) -> str:
        env_secret = os.getenv("AUTH_SECRET", "").strip()
        if env_secret:
            return env_secret
        self.secret_path.parent.mkdir(parents=True, exist_ok=True)
        if self.secret_path.exists():
            val = self.secret_path.read_text(encoding="utf-8").strip()
            if val:
                return val
        val = secrets.token_urlsafe(32)
        self.secret_path.write_text(val, encoding="utf-8")
        return val

    def _pg_connect(self):
        if psycopg is None:
            raise AuthError(
                "DATABASE_URL is configured but 'psycopg' is not installed.",
                status=500,
            )
        return psycopg.connect(self.database_url, autocommit=True)

    def _ensure_pg_schema(self) -> None:
        if self._pg_initialized:
            return
        with self._pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        email TEXT PRIMARY KEY,
                        password_hash TEXT NOT NULL,
                        created_at BIGINT NOT NULL
                    )
                    """
                )
        self._pg_initialized = True

    def _load_users(self) -> Dict[str, Dict[str, Any]]:
        if not self.users_path.exists():
            return {}
        try:
            data = json.loads(self.users_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_users(self, users: Dict[str, Dict[str, Any]]) -> None:
        self.users_path.parent.mkdir(parents=True, exist_ok=True)
        self.users_path.write_text(json.dumps(users, indent=2, sort_keys=True), encoding="utf-8")

    def signup(self, email: str, password: str) -> Dict[str, Any]:
        clean_email = validate_credentials(email, password)
        created_at = int(time.time())
        pw_hash = hash_password(password)

        if self.database_url:
            with self._lock:
                self._ensure_pg_schema()
                with self._pg_connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO users (email, password_hash, created_at)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (email) DO NOTHING
                            RETURNING email
                            """,
                            (clean_email, pw_hash, created_at),
                        )
                        inserted = cur.fetchone()
                if not inserted:
                    raise AuthError(
                        "An account with this email already exists. Please log in.",
                        status=409,
                    )
                token = issue_jwt(clean_email, self._get_secret())
            return {
                "token": token,
                "user": {"email": clean_email, "created_at": created_at},
            }

        with self._lock:
            users = self._load_users()
            if clean_email in users:
                raise AuthError("An account with this email already exists. Please log in.", status=409)
            users[clean_email] = {
                "email": clean_email,
                "password_hash": pw_hash,
                "created_at": created_at,
            }
            self._save_users(users)
            token = issue_jwt(clean_email, self._get_secret())
        return {
            "token": token,
            "user": {"email": clean_email, "created_at": created_at},
        }

    def login(self, email: str, password: str) -> Dict[str, Any]:
        clean_email = normalize_email(email)
        if not clean_email or not password:
            raise AuthError("Email and password are required.", status=400)

        if self.database_url:
            with self._lock:
                self._ensure_pg_schema()
                with self._pg_connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT password_hash, created_at FROM users WHERE email = %s",
                            (clean_email,),
                        )
                        row = cur.fetchone()
                if not row or not verify_password(password, row[0]):
                    raise AuthError("Invalid email or password.", status=401)
                token = issue_jwt(clean_email, self._get_secret())
                created_at = int(row[1])
            return {
                "token": token,
                "user": {"email": clean_email, "created_at": created_at},
            }

        with self._lock:
            users = self._load_users()
            rec = users.get(clean_email)
            if not rec or not verify_password(password, rec.get("password_hash", "")):
                raise AuthError("Invalid email or password.", status=401)
            token = issue_jwt(clean_email, self._get_secret())
            created_at = rec.get("created_at")
        return {
            "token": token,
            "user": {"email": clean_email, "created_at": created_at},
        }

    def verify_user_token(self, token: str) -> Dict[str, Any]:
        claims = verify_jwt(token, self._get_secret())
        email = normalize_email(str(claims.get("email") or claims.get("sub") or ""))

        if self.database_url:
            with self._lock:
                self._ensure_pg_schema()
                with self._pg_connect() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT created_at FROM users WHERE email = %s",
                            (email,),
                        )
                        row = cur.fetchone()
                if not row:
                    raise AuthError("User account not found. Please sign up.", status=401)
                return {"email": email, "created_at": int(row[0]), "claims": claims}

        with self._lock:
            users = self._load_users()
            rec = users.get(email)
            if not rec:
                raise AuthError("User account not found. Please sign up.", status=401)
            return {"email": email, "created_at": rec.get("created_at"), "claims": claims}
