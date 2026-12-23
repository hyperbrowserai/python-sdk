import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from hyperbrowser.exceptions import HyperbrowserError
from hyperbrowser.models import StartClaudeComputerUseTaskParams, StartCuaTaskParams
from hyperbrowser.tools import ClaudeComputerUseTool, OpenAICuaTool


@pytest.fixture(
    params=[
        (
            ClaudeComputerUseTool,
            "claude_computer_use",
            "claude_computer_use",
            StartClaudeComputerUseTaskParams,
        ),
        (OpenAICuaTool, "openai_cua", "cua", StartCuaTaskParams),
    ]
)
def tool_case(request):
    return request.param


def test_computer_use_definitions(tool_case):
    tool, name, _, _ = tool_case
    openai = tool.openai_tool_definition
    anthropic = tool.anthropic_tool_definition
    assert openai["type"] == "function"
    assert openai["function"]["strict"] is True
    assert openai["function"]["name"] == anthropic["name"] == name
    assert openai["function"]["description"] == anthropic["description"]
    schema = openai["function"]["parameters"]
    assert schema == anthropic["input_schema"]
    assert schema["required"] == ["task", "session_options"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["task"]["type"] == "string"
    options = schema["properties"]["session_options"]
    assert options["required"] == ["use_proxy"]
    assert options["additionalProperties"] is False
    assert options["properties"]["use_proxy"]["type"] == "boolean"


@pytest.mark.parametrize("is_async", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(
    "has_data,final_result,error,expected",
    [
        (True, "answer", "ignored", "answer"),
        (True, "", "failed", "failed"),
        (False, None, "failed", "failed"),
        (True, None, None, ""),
        (False, None, None, ""),
    ],
)
def test_computer_use_runner(
    tool_case, is_async, legacy, has_data, final_result, error, expected
):
    tool, _, agent_name, model = tool_case
    params = {"task": "Read a page", "session_options": {"use_proxy": False}}
    params = model(**params) if legacy else params
    reply = SimpleNamespace(
        data=SimpleNamespace(final_result=final_result) if has_data else None,
        error=error,
    )
    runner = (AsyncMock if is_async else Mock)(return_value=reply)
    client = SimpleNamespace(
        agents=SimpleNamespace(**{agent_name: SimpleNamespace(start_and_wait=runner)})
    )
    if is_async:
        assert asyncio.run(tool.async_runnable(client, params)) == expected
        runner.assert_awaited_once_with(params=params)
    else:
        assert tool.runnable(client, params) == expected
        runner.assert_called_once_with(params=params)


@pytest.mark.parametrize("is_async", [False, True])
def test_computer_use_runner_propagates_sdk_errors(tool_case, is_async):
    tool, _, agent_name, _ = tool_case
    runner = (AsyncMock if is_async else Mock)(side_effect=HyperbrowserError("offline"))
    client = SimpleNamespace(
        agents=SimpleNamespace(**{agent_name: SimpleNamespace(start_and_wait=runner)})
    )
    with pytest.raises(HyperbrowserError, match="offline"):
        if is_async:
            asyncio.run(tool.async_runnable(client, {"task": "Read a page"}))
        else:
            tool.runnable(client, {"task": "Read a page"})
