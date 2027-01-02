import pytest
from pydantic import ValidationError

from hyperbrowser.client._request import dump_request
from hyperbrowser.models.agents.browser_use import StartBrowserUseTaskParams
from hyperbrowser.tools.schema import BROWSER_USE_LLM_SCHEMA


BROWSER_USE_PARITY_MODELS = (
    "gpt-6.2-sol",
    "gpt-6.1-terra",
    "gpt-6-luna",
    "gemini-2.5-pro",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
)


@pytest.mark.parametrize("llm", BROWSER_USE_PARITY_MODELS)
def test_start_browser_use_accepts_model_in_all_llm_fields(llm: str) -> None:
    params = {
        "task": "Inspect the page",
        "llm": llm,
        "planner_llm": llm,
        "page_extraction_llm": llm,
    }
    legacy = StartBrowserUseTaskParams.model_validate(params)
    expected = {
        "task": "Inspect the page",
        "llm": llm,
        "plannerLlm": llm,
        "pageExtractionLlm": llm,
    }
    assert dump_request(params, StartBrowserUseTaskParams) == expected
    assert dump_request(legacy, StartBrowserUseTaskParams) == expected


def test_browser_use_tool_schema_includes_parity_models() -> None:
    assert set(BROWSER_USE_PARITY_MODELS) <= set(BROWSER_USE_LLM_SCHEMA["enum"])


def test_start_browser_use_accepts_omitted_llm_fields() -> None:
    params = {"task": "Inspect the page"}
    assert dump_request(params, StartBrowserUseTaskParams) == params


@pytest.mark.parametrize("field", ["llm", "planner_llm", "page_extraction_llm"])
def test_start_browser_use_rejects_unknown_model(field: str) -> None:
    with pytest.raises(ValidationError) as exc:
        dump_request(
            {"task": "Inspect the page", field: "unknown-model"},
            StartBrowserUseTaskParams,
        )
    assert exc.value.errors()[0]["loc"] == (field,)
