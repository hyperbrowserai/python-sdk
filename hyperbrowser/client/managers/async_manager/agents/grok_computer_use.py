import asyncio
from typing import Optional, Union

from hyperbrowser.client._request import dump_request
from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.types import (
    AgentTaskListParams as AgentTaskListParamsDict,
    StartGrokComputerUseTaskParams as StartGrokComputerUseTaskParamsDict,
)

from .....models import (
    POLLING_ATTEMPTS,
    AgentTaskListParams,
    AgentTaskListResponse,
    BasicResponse,
    GrokComputerUseTaskResponse,
    GrokComputerUseTaskStatusResponse,
    StartGrokComputerUseTaskParams,
    StartGrokComputerUseTaskResponse,
)


class GrokComputerUseManager:
    def __init__(self, client):
        self._client = client

    async def start(
        self,
        params: Union[
            StartGrokComputerUseTaskParamsDict,
            StartGrokComputerUseTaskParams,
        ],
    ) -> StartGrokComputerUseTaskResponse:
        response = await self._client.transport.post(
            self._client._build_url("/task/grok-computer-use"),
            data=dump_request(params, StartGrokComputerUseTaskParams),
        )
        return StartGrokComputerUseTaskResponse(**response.data)

    async def get(self, job_id: str) -> GrokComputerUseTaskResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/task/grok-computer-use/{job_id}")
        )
        return GrokComputerUseTaskResponse(**response.data)

    async def get_status(self, job_id: str) -> GrokComputerUseTaskStatusResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/task/grok-computer-use/{job_id}/status")
        )
        return GrokComputerUseTaskStatusResponse(**response.data)

    async def stop(self, job_id: str) -> BasicResponse:
        response = await self._client.transport.put(
            self._client._build_url(f"/task/grok-computer-use/{job_id}/stop")
        )
        return BasicResponse(**response.data)

    async def list(
        self,
        params: Optional[Union[AgentTaskListParamsDict, AgentTaskListParams]] = None,
    ) -> AgentTaskListResponse:
        response = await self._client.transport.get(
            self._client._build_url("/task/grok-computer-use"),
            params=dump_request(
                params if params is not None else {},
                AgentTaskListParams,
            ),
        )
        return AgentTaskListResponse(**response.data)

    async def start_and_wait(
        self,
        params: Union[
            StartGrokComputerUseTaskParamsDict,
            StartGrokComputerUseTaskParams,
        ],
    ) -> GrokComputerUseTaskResponse:
        job_start_resp = await self.start(params)
        job_id = job_start_resp.job_id
        if not job_id:
            raise HyperbrowserError("Failed to start Grok Computer Use task job")

        failures = 0
        while True:
            try:
                job_response = await self.get_status(job_id)
                if (
                    job_response.status == "completed"
                    or job_response.status == "failed"
                    or job_response.status == "stopped"
                ):
                    return await self.get(job_id)
                failures = 0
            except Exception as e:
                failures += 1
                if failures >= POLLING_ATTEMPTS:
                    raise HyperbrowserError(
                        f"Failed to poll Grok Computer Use task job {job_id} after {POLLING_ATTEMPTS} attempts: {e}"
                    )
            await asyncio.sleep(2)
