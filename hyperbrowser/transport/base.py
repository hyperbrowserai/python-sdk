from abc import ABC, abstractmethod
from typing import Optional, TypeVar, Generic, Type, Union

from hyperbrowser.exceptions import HyperbrowserError

T = TypeVar("T")

# The transports follow redirects manually so the API key never leaves the
# origin it belongs to. These are the statuses that count as a redirect and
# the maximum number of redirects one request follows.
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5

_DEFAULT_PORTS = {"http": 80, "https": 443}


def url_origin(url) -> tuple:
    """(scheme, host, port) identifying the origin of a request URL.

    The scheme's default port is applied, so http://host and http://host:80
    are the same origin.
    """
    port = url.port
    if port is None:
        port = _DEFAULT_PORTS.get(url.scheme)
    return (url.scheme, url.host, port)


class APIResponse(Generic[T]):
    """
    Wrapper for API responses to standardize sync/async handling.
    """

    def __init__(self, data: Optional[Union[dict, T]] = None, status_code: int = 200):
        self.data = data
        self.status_code = status_code

    @classmethod
    def from_json(cls, json_data: dict, model: Type[T]) -> "APIResponse[T]":
        """Create an APIResponse from JSON data with a specific model."""
        try:
            return cls(data=model(**json_data))
        except Exception as e:
            raise HyperbrowserError("Failed to parse response data", original_error=e)

    @classmethod
    def from_status(cls, status_code: int) -> "APIResponse[None]":
        """Create an APIResponse from just a status code."""
        return cls(data=None, status_code=status_code)

    def is_success(self) -> bool:
        """Check if the response indicates success."""
        return 200 <= self.status_code < 300


class TransportStrategy(ABC):
    """Abstract base class for different transport implementations"""

    @abstractmethod
    def __init__(self, api_key: str):
        pass

    @abstractmethod
    def close(self) -> None:
        pass

    @abstractmethod
    def post(
        self,
        url: str,
        data: Optional[dict] = None,
        files: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        pass

    @abstractmethod
    def get(
        self,
        url: str,
        params: Optional[dict] = None,
        follow_redirects: bool = False,
        *,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        pass

    @abstractmethod
    def put(
        self,
        url: str,
        data: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        pass

    @abstractmethod
    def delete(
        self,
        url: str,
        timeout: Optional[float] = None,
    ) -> APIResponse:
        pass
