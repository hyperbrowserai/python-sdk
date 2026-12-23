import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models.consts import POLLING_ATTEMPTS


@pytest.fixture(
    params=[
        (mode, module, manager)
        for mode in ("sync", "async")
        for module, manager in (
            ("crawl", "CrawlManager"),
            ("scrape", "BatchScrapeManager"),
            ("web.crawl", "WebCrawlManager"),
            ("web.batch_fetch", "BatchFetchManager"),
            ("extract", "ExtractManager"),
        )
    ]
)
def job(request, monkeypatch):
    mode, module_name, manager_name = request.param
    module = importlib.import_module(
        f"hyperbrowser.client.managers.{mode}_manager.{module_name}"
    )
    manager = getattr(module, manager_name)(Mock())
    is_async = mode == "async"
    make_mock = AsyncMock if is_async else Mock
    monkeypatch.setattr(
        module,
        "asyncio" if is_async else "time",
        SimpleNamespace(sleep=make_mock()),
    )
    manager.start = make_mock(return_value=SimpleNamespace(job_id="job-id"))
    manager.get_status = make_mock()
    manager.get = make_mock(return_value=SimpleNamespace(data=None))
    options = {} if module_name == "extract" else {"return_all_pages": False}

    def wait():
        result = manager.start_and_wait({}, **options)
        return asyncio.run(result) if is_async else result

    return manager, wait


@pytest.mark.parametrize("terminal", ["completed", "failed"])
def test_successful_nonterminal_polls_reset_failure_budget(job, terminal):
    manager, wait = job
    failures = [RuntimeError("transient")] * (POLLING_ATTEMPTS - 1)
    manager.get_status.side_effect = [
        *failures,
        SimpleNamespace(status="pending"),
        *failures,
        SimpleNamespace(status="running"),
        *failures,
        SimpleNamespace(status=terminal),
    ]
    assert wait() is manager.get.return_value
    assert manager.get_status.call_count == 3 * POLLING_ATTEMPTS
    manager.get.assert_called_once_with("job-id")


def test_consecutive_poll_failures_still_exhaust_budget(job):
    manager, wait = job
    manager.get_status.side_effect = [
        RuntimeError("transient"),
        SimpleNamespace(status="running"),
        *([RuntimeError("offline")] * POLLING_ATTEMPTS),
    ]
    with pytest.raises(
        HyperbrowserError, match=f"job-id after {POLLING_ATTEMPTS} attempts: offline"
    ):
        wait()
    assert manager.get_status.call_count == POLLING_ATTEMPTS + 2
    manager.get.assert_not_called()
