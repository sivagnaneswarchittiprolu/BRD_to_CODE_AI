# name: issue_and_verify_jwt
# layer: backend
# purpose: Issue a short-lived JWT session token and verify it.
import jwt, time
def issue_token(sub: str, secret: str, ttl: int = 1800) -> str:
    return jwt.encode({"sub": sub, "exp": time.time() + ttl}, secret, algorithm="HS256")
def verify_token(token: str, secret: str) -> dict:
    return jwt.decode(token, secret, algorithms=["HS256"])
