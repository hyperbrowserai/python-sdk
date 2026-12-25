"""Typed dictionary requests for vaults."""

from typing import Dict, List, Literal, Optional, Union

from typing_extensions import Required, TypedDict


class StoredEntry(TypedDict, total=False):
    """A stored secret for one variable; an omitted version (or ``"latest"``)
    follows the latest version."""

    name: Required[str]
    version: Optional[Union[int, Literal["latest"]]]


class CreateVaultParams(TypedDict, total=False):
    """A new vault: environment variable names mapped to stored secrets."""

    name: Required[str]
    description: Optional[str]
    entries: Optional[Dict[str, StoredEntry]]


class UpdateVaultParams(TypedDict, total=False):
    """Changes to a vault. An entry set to ``None`` removes that variable."""

    description: Optional[str]
    entries: Optional[Dict[str, Optional[StoredEntry]]]


class VaultUnwrappedEntry(TypedDict):
    """One customer-protected entry, unwrapped: the version it was unwrapped
    from and its envelope."""

    version: int
    unwrapped: str


class VaultReference(TypedDict):
    """A vault with its customer-protected entries unwrapped, as
    ``vaults.unwrap()`` returns it."""

    name: str
    unwrapped: Dict[str, VaultUnwrappedEntry]


class VaultListParams(TypedDict, total=False):
    """Filters and pagination for listing vaults."""

    page: Optional[int]
    limit: Optional[int]
    search: Optional[str]


class CollectionFieldParams(TypedDict, total=False):
    """One input on a collection link's page, stored as the vault entry it
    names. ``required`` defaults to true."""

    entry: Required[str]
    type: Required[Literal["text", "email", "password", "totp"]]
    label: Optional[str]
    required: Optional[bool]


class CreateCollectionLinkParams(TypedDict, total=False):
    """A new collection link. ``allowed_origins`` is needed when the vault
    doesn't have one of the entries yet."""

    fields: Required[List[CollectionFieldParams]]
    allowed_origins: Optional[List[str]]
    site_name: Optional[str]
    expires_in_seconds: Optional[int]
    success_url: Optional[str]
    error_url: Optional[str]


class CollectionLinkListParams(TypedDict, total=False):
    """Pagination for listing a vault's collection links."""

    page: Optional[int]
    limit: Optional[int]


__all__ = [
    "CollectionFieldParams",
    "CollectionLinkListParams",
    "CreateCollectionLinkParams",
    "CreateVaultParams",
    "StoredEntry",
    "UpdateVaultParams",
    "VaultListParams",
    "VaultReference",
    "VaultUnwrappedEntry",
]
