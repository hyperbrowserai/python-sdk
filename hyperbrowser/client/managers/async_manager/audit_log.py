from typing import Optional, Union

from ..._request import dump_request
from ....models.audit_log import (
    AuditLogListParams,
    AuditLogListResponse,
)
from ....types import AuditLogListParams as AuditLogListParamsDict


class AuditLogManager:
    """Who did what in your team.

    Needs an API key with the ``audit-logs.read`` scope, and a plan that
    includes audit logs.
    """

    def __init__(self, client):
        self._client = client

    async def list(
        self,
        params: Optional[Union[AuditLogListParamsDict, AuditLogListParams]] = None,
    ) -> AuditLogListResponse:
        """Return one page of events, newest first.

        Searches the last 24 hours by default. Pass ``next_cursor`` as
        ``cursor``, with the same filters, for the next page.
        """
        response = await self._client.transport.get(
            self._client._build_url("/audit-logs"),
            params=dump_request(
                params if params is not None else {}, AuditLogListParams
            ),
        )
        return AuditLogListResponse(**response.data)
