from typing import List, Optional

from typing_extensions import TypedDict


class CreateProfileParams(TypedDict, total=False):
    """Parameters for creating a browser profile."""

    name: Optional[str]


class ForkProfileParams(TypedDict, total=False):
    """Parameters for forking a browser profile."""

    name: Optional[str]


class UpdateProfileParams(TypedDict, total=False):
    """Parameters for updating a browser profile."""

    name: Optional[str]


class BatchDeleteProfilesParams(TypedDict):
    """Parameters for deleting multiple browser profiles."""

    ids: List[str]


class ProfileListParams(TypedDict, total=False):
    """Filters and pagination for listing browser profiles."""

    page: int
    limit: int
    name: Optional[str]


__all__ = [
    "BatchDeleteProfilesParams",
    "CreateProfileParams",
    "ForkProfileParams",
    "ProfileListParams",
    "UpdateProfileParams",
]
