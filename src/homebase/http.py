"""One place for outbound HTTP: timeouts plus retries with exponential backoff and jitter.

Retries on network errors, 429 and 5xx. Honors Retry-After when the server sends it.
Other 4xx responses are returned immediately, since retrying will not fix them.
"""

import random
import time

import httpx

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4
BASE_DELAY = 1.0
MAX_DELAY = 60.0


def _delay(attempt: int, response: httpx.Response | None) -> float:
    if response is not None:
        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            return min(float(retry_after), MAX_DELAY)
    # Full jitter: random point between 0 and the exponential cap
    return random.uniform(0, min(BASE_DELAY * 2**attempt, MAX_DELAY))


def request(client: httpx.Client, method: str, url: str, sleep=None, **kwargs) -> httpx.Response:
    sleep = sleep or time.sleep  # looked up at call time so tests can patch it
    last_error: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        response = None
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code not in RETRY_STATUSES:
                return response
            last_error = httpx.HTTPStatusError(
                f"{response.status_code} from {url}", request=response.request, response=response
            )
        except httpx.TransportError as e:
            last_error = e
        if attempt < MAX_ATTEMPTS - 1:
            sleep(_delay(attempt, response))
    raise last_error  # type: ignore[misc]


def new_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0))
