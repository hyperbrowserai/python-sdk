"""Shared by the sync and async managers that run code in a session."""

from typing import Any, NoReturn, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from hyperbrowser.exceptions import HyperbrowserError

# Failures to encode the code or to connect: it never left this machine.
_NOT_SENT = (
    UnicodeEncodeError,
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
)

ResponseT = TypeVar("ResponseT", bound=BaseModel)


def _outcome_unknown(error: Exception) -> HyperbrowserError:
    failure = error if isinstance(error, HyperbrowserError) else None
    reason = str(failure.args[0]) if failure and failure.args else "unreadable response"
    return HyperbrowserError(
        "The code was sent but its outcome is unknown, so it may have run "
        f"({reason}). Check the page before running it again.",
        status_code=failure.status_code if failure else None,
        response=failure.response if failure else None,
        original_error=error,
        code="outcome_unknown",
        request_id=failure.request_id if failure else None,
        retryable=False,
        service="control",
        details=failure.details if failure else None,
    )


def raise_code_error(error: HyperbrowserError) -> NoReturn:
    """Re-raise a failed request, as ``outcome_unknown`` if the code may have run.

    The API's own errors carry a code and say for themselves. Without one, a
    lost connection or a gateway's 5xx says nothing about whether the code ran.
    """
    status = error.status_code
    if (
        error.code is None
        and not isinstance(error.cause, _NOT_SENT)
        and (status is None or status < 400 or status >= 500)
    ):
        raise _outcome_unknown(error) from error
    raise error


def parse_code_response(model: Type[ResponseT], data: Any) -> ResponseT:
    """Parse a successful answer. The code has run, so a bad one is unknown."""
    try:
        return model.model_validate(data)
    except ValidationError as error:
        raise _outcome_unknown(error) from error
