import pytest
from pydantic import ValidationError

from hyperbrowser.client._request import dump_request
from hyperbrowser.models.agents.browser_use import StartBrowserUseTaskParams
from hyperbrowser.tools.schema import BROWSER_USE_SCHEMA

MODEL_FIELDS = ["llm", "planner_llm", "page_extraction_llm"]


@pytest.mark.parametrize(
    "llm",
    ["gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gemini-3.5-flash-lite"],
)
def test_start_browser_use_accepts_models(llm: str) -> None:
    params = {field: llm for field in MODEL_FIELDS}

    dumped = dump_request(
        {"task": "Inspect the page", **params}, StartBrowserUseTaskParams
    )
    model = StartBrowserUseTaskParams(task="Inspect the page", **params)

    assert [dumped[key] for key in ("llm", "plannerLlm", "pageExtractionLlm")] == [
        llm
    ] * 3
    assert [getattr(model, field) for field in MODEL_FIELDS] == [llm] * 3


def test_start_browser_use_rejects_unknown_model() -> None:
    with pytest.raises(ValidationError):
        StartBrowserUseTaskParams(task="Inspect the page", llm="gpt-6-orbit")


@pytest.mark.parametrize("field", MODEL_FIELDS)
def test_browser_use_tool_schema_offers_models(field: str) -> None:
    assert {
        "gpt-6.2-sol",
        "gpt-6.1-terra",
        "gpt-6-luna",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    } <= set(BROWSER_USE_SCHEMA["properties"][field]["enum"])
