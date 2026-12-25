import asyncio
import time
from typing import Awaitable, Callable, Optional, Union

from ..._request import dump_request
from ....models.vault import (
    CollectionLink,
    CollectionLinkListParams,
    CollectionLinkListResponse,
    CreateCollectionLinkParams,
    CreatedCollectionLink,
)
from ....types import CollectionLinkListParams as CollectionLinkListParamsDict
from ....types import CreateCollectionLinkParams as CreateCollectionLinkParamsDict
from ....vaults_common import collection_link_path, link_poll_delay
from .secret import SecretManager


class CollectionLinkManager:
    """One-time links to a hosted page where your user types a login into one
    of your vaults.

    The values are encrypted in their browser and can only be filled into
    browser sessions, on the origins each field allows; no method returns
    them. Methods that take ``vault`` accept its ID or exact name.
    """

    def __init__(
        self,
        control: SecretManager,
        resolve_vault_id: Callable[[str], Awaitable[str]],
    ):
        self._control = control
        self._resolve_vault_id = resolve_vault_id

    async def create(
        self,
        vault: str,
        params: Union[CreateCollectionLinkParamsDict, CreateCollectionLinkParams],
    ) -> CreatedCollectionLink:
        """Create a link. Send its ``url``, which is returned only here, to
        nobody but the person whose login it is."""
        body = dump_request(params, CreateCollectionLinkParams)
        vault_id = await self._resolve_vault_id(vault)
        payload = await self._control._request(
            "POST", f"/vaults/{vault_id}/collection-links", data=body
        )
        return CreatedCollectionLink(**payload)

    async def list(
        self,
        vault: str,
        params: Optional[
            Union[CollectionLinkListParamsDict, CollectionLinkListParams]
        ] = None,
    ) -> CollectionLinkListResponse:
        """A vault's links, newest first."""
        query = dump_request(
            params if params is not None else {}, CollectionLinkListParams
        )
        vault_id = await self._resolve_vault_id(vault)
        payload = await self._control._request(
            "GET", f"/vaults/{vault_id}/collection-links", params=query
        )
        return CollectionLinkListResponse(**payload)

    async def get(self, link_id: str) -> CollectionLink:
        payload = await self._control._request("GET", collection_link_path(link_id))
        return CollectionLink(**payload)

    async def revoke(self, link_id: str) -> CollectionLink:
        """Stop a pending link from being used."""
        payload = await self._control._request("DELETE", collection_link_path(link_id))
        return CollectionLink(**payload)

    async def wait_for_completion(
        self,
        link_id: str,
        *,
        timeout: Optional[float] = None,
        poll_interval: float = 2,
    ) -> CollectionLink:
        """Poll a link until it's no longer pending.

        Check the result's ``status``: it is ``"completed"`` only when the
        login was stored, and otherwise ``"expired"`` or ``"revoked"``.
        ``timeout`` and ``poll_interval`` are in seconds. Without a timeout
        this waits as long as the link lasts; with one, it raises a
        ``HyperbrowserError`` with the code ``wait_timeout`` if one
        last check at the deadline still finds it pending.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            link = await self.get(link_id)
            if link.status != "pending":
                return link
            await asyncio.sleep(link_poll_delay(link_id, deadline, poll_interval))
