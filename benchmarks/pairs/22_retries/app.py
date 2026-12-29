# Gets ADDRESS PATH; a broken connection or a server error is tried again with growing pauses, five times in all.
import sys

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential


def temporary(problem):
    if isinstance(problem, httpx.HTTPStatusError):
        return problem.response.is_server_error
    return isinstance(problem, httpx.TransportError)


@retry(
    retry=retry_if_exception(temporary),
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=0.1),
    reraise=True,
)
def get(url):
    return httpx.get(url).raise_for_status().text


try:
    print(get(sys.argv[1] + sys.argv[2]))
except httpx.HTTPStatusError as problem:
    print(f"gave up: HTTP {problem.response.status_code}")
    sys.exit(1)
except httpx.TransportError:
    print("gave up: no connection")
    sys.exit(1)
