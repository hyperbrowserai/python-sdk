import asyncio
from typing import Optional, Union

from hyperbrowser.client._request import dump_request
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.types import (
    AgentTaskListParams as AgentTaskListParamsDict,
    StartTaskParams as StartTaskParamsDict,
)

from .....models import (
    POLLING_ATTEMPTS,
    BasicResponse,
    AgentTaskListParams,
    AgentTaskListResponse,
    StartTaskParams,
    StartTaskResponse,
    TaskResponse,
    TaskStatusResponse,
)


class TaskManager:
    def __init__(self, client):
        self._client = client

    async def start(
        self,
        params: Union[StartTaskParamsDict, StartTaskParams],
    ) -> StartTaskResponse:
        response = await self._client.transport.post(
            self._client._build_url("/task"),
            data=dump_request(params, StartTaskParams),
        )
        return StartTaskResponse(**response.data)

    async def get(self, job_id: str) -> TaskResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/task/{job_id}")
        )
        return TaskResponse(**response.data)

    async def get_status(self, job_id: str) -> TaskStatusResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/task/{job_id}/status")
        )
        return TaskStatusResponse(**response.data)

    async def stop(self, job_id: str) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/task/{job_id}/stop")
        )
        return BasicResponse(**response.data)

    async def list(
        self,
        params: Optional[Union[AgentTaskListParamsDict, AgentTaskListParams]] = None,
    ) -> AgentTaskListResponse:
        response = await self._client.transport.get(
            self._client._build_url("/task"),
            params=dump_request(
                params if params is not None else {},
                AgentTaskListParams,
            ),
        )
        return AgentTaskListResponse(**response.data)

    async def start_and_wait(
        self,
        params: Union[StartTaskParamsDict, StartTaskParams],
    ) -> TaskResponse:
        job_start_resp = await self.start(params)
        job_id = job_start_resp.job_id
        if not job_id:
            raise HyperbrowserError("Failed to start task job")

        failures = 0
        while True:
            try:
                job_response = await self.get_status(job_id)
                if job_response.status in ("completed", "failed", "stopped"):
                    return await self.get(job_id)
                failures = 0
            except Exception as e:
                failures += 1
                if failures >= POLLING_ATTEMPTS:
                    raise HyperbrowserError(
                        f"Failed to poll task job {job_id} after {POLLING_ATTEMPTS} attempts: {e}"
                    )
            await asyncio.sleep(2)
