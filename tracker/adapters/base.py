from __future__ import annotations

from abc import ABC, abstractmethod
import gzip
from html import unescape
import re
import ssl
import time
import urllib.error
import urllib.request

from tracker.models import Job

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_SSL_CONTEXT = ssl.create_default_context()
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_BLOCK_TAG_RE = re.compile(r"</?(?:p|div|li|br|h[1-6]|tr|ul|ol)\b[^>]*>", re.I)


def strip_html(text: str) -> str:
    """Convert HTML snippet to clean plain text while keeping readable spacing."""
    if not text:
        return ""
    cleaned = _BLOCK_TAG_RE.sub(" ", text)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = unescape(cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def http_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    max_bytes: int = 30_000_000,
    retries: int = 2,
    backoff_seconds: float = 1.5,
) -> bytes:
    """Perform an HTTP request using stdlib urllib with retries and gzip support."""
    req_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip",
    }
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, context=_SSL_CONTEXT, timeout=timeout) as resp:
                raw = resp.read(max_bytes)
                if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as exc:
            last_err = RuntimeError(f"HTTP {exc.code} {exc.reason}")
            # Do not retry client errors except 429
            if exc.code != 429 and 400 <= exc.code < 500:
                raise last_err from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = RuntimeError(f"{type(exc).__name__}: {exc}")

        if attempt < retries:
            time.sleep(backoff_seconds * (attempt + 1))

    assert last_err is not None
    raise last_err


class JobAdapter(ABC):
    """Base interface implemented by each platform adapter."""

    def __init__(self, name: str, config: dict) -> None:
        self.name = name
        self.config = config

    @abstractmethod
    def fetch_jobs(self) -> list[Job]:
        """Fetch all active job postings for this company."""

    def fetch_full_description(self, job: Job) -> str | None:
        """Attempt to retrieve the full description when search text is truncated."""
        return None
