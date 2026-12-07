"""Polite, bounded HTTP fetching shared by the adapters and the discovery probe."""
import time
from email.message import Message
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

USER_AGENT = ("Mozilla/5.0 (compatible; PathwaysWorkforceDirectory/2.0; "
              "+https://github.com/ajolguin/california-wioa-workforce-map-preview)")
MAX_BYTES = 5_000_000
RETRY_STATUSES = {429, 500, 502, 503, 504}
_cache = {}


class FetchError(Exception):
    pass


def site(hostname):
    host = (hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def same_site(url, other):
    return site(urlsplit(url).hostname) == site(urlsplit(other).hostname)


def fetch(url, *, retries=2, timeout=25, accept="*/*", allow_offsite_redirect=False, cache=True):
    """Return (final_url, text). Retries transient failures with backoff.

    Successful responses are cached for the life of the process so several
    sources can share one organizer calendar page without refetching it.
    """
    key = (url, accept, allow_offsite_redirect)
    if cache and key in _cache:
        return _cache[key]
    if urlsplit(url).scheme not in {"http", "https"}:
        raise FetchError(f"Unsupported URL scheme: {url}")
    last_error = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(2 ** attempt)
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
            with urlopen(request, timeout=timeout) as response:
                final_url = response.url
                if not allow_offsite_redirect and not same_site(url, final_url):
                    raise FetchError(f"{url} redirected to another site ({final_url})")
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise FetchError(f"{url} exceeds the {MAX_BYTES:,}-byte limit")
                result = final_url, decode(body, response.headers)
                if cache:
                    _cache[key] = result
                return result
        except HTTPError as error:
            last_error = FetchError(f"{url} returned HTTP {error.code}")
            if error.code not in RETRY_STATUSES:
                break
        except (URLError, TimeoutError, ConnectionError, HTTPException) as error:
            last_error = FetchError(f"{url} could not be reached ({getattr(error, 'reason', error)})")
    raise last_error


def clear_cache():
    _cache.clear()


def decode(body, headers):
    charset = headers.get_content_charset() if isinstance(headers, Message) else None
    for encoding in filter(None, (charset, "utf-8")):
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("latin-1")
