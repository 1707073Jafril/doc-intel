import hmac
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(
    key: str | None = Depends(api_key_header),
    settings: Settings = Depends(get_settings),
) -> str:
    if key and any(hmac.compare_digest(key, valid) for valid in settings.api_keys):
        return key
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key")


class SlidingWindowLimiter:
    """In-process limiter. Good enough for a single API replica; swap for Redis when scaling out."""

    def __init__(self, limit: int, window_s: float = 60.0):
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[client]
            while hits and now - hits[0] > self.window_s:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


_limiter: SlidingWindowLimiter | None = None


def rate_limit(request: Request, settings: Settings = Depends(get_settings)) -> None:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)
    client = request.headers.get("X-API-Key") or (request.client.host if request.client else "?")
    if not _limiter.allow(client):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Rate limit exceeded")
