# name: validate_email
# layer: backend
# purpose: Validate an email address format.
import re
_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
def validate_email(email: str) -> bool:
    return bool(_RE.match(email))
