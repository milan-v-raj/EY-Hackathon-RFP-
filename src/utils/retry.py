import logging
import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

logger = logging.getLogger(__name__)

# Non-transient programming / validation errors that should fail fast
_NON_RETRYABLE = (
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    ImportError,
    SyntaxError,
)


def _is_transient_error(exc: BaseException) -> bool:
    """
    Retry transient network, timeout, rate-limit (429), and 5xx provider errors
    across Groq, HTTP clients, and LangChain wrappers. Never retry 401/403 auth errors.
    """
    if isinstance(exc, _NON_RETRYABLE):
        return False

    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int) and status in (400, 401, 403, 404, 422):
        return False

    msg = str(exc).lower()
    if any(auth_err in msg for auth_err in ("401", "403", "expired_api_key", "invalid_api_key", "invalid api key", "unauthorized")):
        return False

    if isinstance(exc, (httpx.HTTPError, TimeoutError, ConnectionError, OSError)):
        return True

    if isinstance(status, int) and (status == 429 or 500 <= status < 600):
        return True
    transient_markers = (
        "rate limit",
        "rate_limit",
        "429",
        "500",
        "502",
        "503",
        "504",
        "timeout",
        "timed out",
        "temporarily unavailable",
        "connection",
        "overloaded",
    )
    return any(m in msg for m in transient_markers)


def invoke_with_retry(chain, inputs: dict):
    """
    Invoke a LangChain chain with up to 4 attempts on transient API/network errors.
    Exponential back-off: 2s -> 4s -> 8s -> 12s.
    """
    @retry(
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=12),
        retry=retry_if_exception(_is_transient_error),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _inner():
        return chain.invoke(inputs)

    return _inner()
