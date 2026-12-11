# name: rate_limit
# layer: backend
# purpose: Fixed-window rate limiter — allow N actions per key per window seconds.
import time
from collections import defaultdict
_hits = defaultdict(list)
def allow(key: str, limit: int, window: int = 60) -> bool:
    now = time.time()
    _hits[key] = [t for t in _hits[key] if now - t < window]
    if len(_hits[key]) >= limit:
        return False
    _hits[key].append(now); return True
