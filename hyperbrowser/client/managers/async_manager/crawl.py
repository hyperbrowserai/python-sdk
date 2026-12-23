import asyncio
from typing import Optional, Union

from hyperbrowser.client._request import dump_request
from hyperbrowser.models.consts import POLLING_ATTEMPTS
from hyperbrowser.types import (
    GetCrawlJobParams as GetCrawlJobParamsDict,
    StartCrawlJobParams as StartCrawlJobParamsDict,
)
from ....models.crawl import (
    CrawlJobResponse,
    CrawlJobStatus,
    CrawlJobStatusResponse,
    GetCrawlJobParams,
    StartCrawlJobParams,
    StartCrawlJobResponse,
)
from ....exceptions import HyperbrowserError


class CrawlManager:
    def __init__(self, client):
        self._client = client

    async def start(
        self,
        params: Union[StartCrawlJobParamsDict, StartCrawlJobParams],
    ) -> StartCrawlJobResponse:
        response = await self._client.transport.post(
            self._client._build_url("/crawl"),
            data=dump_request(params, StartCrawlJobParams),
        )
        return StartCrawlJobResponse(**response.data)

    async def get_status(self, job_id: str) -> CrawlJobStatusResponse:
        response = await self._client.transport.get(
            self._client._build_url(f"/crawl/{job_id}/status")
        )
        return CrawlJobStatusResponse(**response.data)

    async def get(
        self,
        job_id: str,
        params: Optional[Union[GetCrawlJobParamsDict, GetCrawlJobParams]] = None,
    ) -> CrawlJobResponse:
        if params is None:
            params = GetCrawlJobParams()
        response = await self._client.transport.get(
            self._client._build_url(f"/crawl/{job_id}"),
            params=dump_request(params, GetCrawlJobParams),
        )
        return CrawlJobResponse(**response.data)

    async def start_and_wait(
        self,
        params: Union[StartCrawlJobParamsDict, StartCrawlJobParams],
        return_all_pages: bool = True,
    ) -> CrawlJobResponse:
        job_start_resp = await self.start(params)
        job_id = job_start_resp.job_id
        if not job_id:
            raise HyperbrowserError("Failed to start crawl job")

        job_status: CrawlJobStatus = "pending"
        failures = 0
        while True:
            try:
                job_status_resp = await self.get_status(job_id)
                job_status = job_status_resp.status
                if job_status == "completed" or job_status == "failed":
                    break
                failures = 0
            except Exception as e:
                failures += 1
                if failures >= POLLING_ATTEMPTS:
                    raise HyperbrowserError(
                        f"Failed to poll crawl job {job_id} after {POLLING_ATTEMPTS} attempts: {e}"
                    )
            await asyncio.sleep(2)

        failures = 0
        if not return_all_pages:
            while True:
                try:
                    return await self.get(job_id)
                except Exception as e:
                    failures += 1
                    if failures >= POLLING_ATTEMPTS:
                        raise HyperbrowserError(
                            f"Failed to get crawl job {job_id} after {POLLING_ATTEMPTS} attempts: {e}"
                        )
                await asyncio.sleep(0.5)

        failures = 0
        job_response = CrawlJobResponse(
            jobId=job_id,
            status=job_status,
            data=[],
            currentPageBatch=0,
            totalPageBatches=0,
            totalCrawledPages=0,
            batchSize=100,
        )
        first_check = True
        while (
            first_check
            or job_response.current_page_batch < job_response.total_page_batches
        ):
            try:
                tmp_job_response = await self.get(
                    job_start_resp.job_id,
                    GetCrawlJobParams(
                        page=job_response.current_page_batch + 1, batch_size=100
                    ),
                )
                if tmp_job_response.data:
                    job_response.data.extend(tmp_job_response.data)
                job_response.current_page_batch = tmp_job_response.current_page_batch
                job_response.total_crawled_pages = tmp_job_response.total_crawled_pages
                job_response.total_page_batches = tmp_job_response.total_page_batches
                job_response.batch_size = tmp_job_response.batch_size
                job_response.error = tmp_job_response.error
                failures = 0
                first_check = False
            except Exception as e:
                failures += 1
                if failures >= POLLING_ATTEMPTS:
                    raise HyperbrowserError(
                        f"Failed to get crawl batch page {job_response.current_page_batch} for job {job_id} after {POLLING_ATTEMPTS} attempts: {e}"
                    )
            await asyncio.sleep(0.5)

        return job_response
