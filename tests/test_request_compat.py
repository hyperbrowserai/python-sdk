from copy import deepcopy

import pytest
from pydantic import BaseModel, ValidationError

from hyperbrowser.client._request import (
    dump_request,
    normalize_pydantic_schema,
)
from hyperbrowser.models import (
    ClaudeComputerUseApiKeys,
    CuaBaseUrls,
    CreateSandboxParams,
    CreateSessionParams,
    FetchBrowserOptions,
    FetchParams,
    GeminiComputerUseApiKeys,
    JevComputerUseApiKeys,
    MetaComputerUseApiKeys,
    SessionLaunchState,
    StartBatchFetchJobParams,
    StartBrowserUseTaskParams,
    StartClaudeComputerUseTaskParams,
    StartCuaTaskParams,
    StartGeminiComputerUseTaskParams,
    StartJevComputerUseTaskParams,
    StartMetaComputerUseTaskParams,
    StartWebCrawlJobParams,
)
from hyperbrowser.tools import _normalize_extract_tool_params


def test_mapping_and_legacy_model_produce_identical_session_payloads():
    mapping = {
        "use_stealth": True,
        "region": "us",
        "screen": {"width": 1920, "height": 1080},
        "start_from_snapshot": {"snapshot_id": "snapshot-123"},
    }
    legacy = CreateSessionParams(**mapping)

    assert dump_request(mapping, CreateSessionParams) == dump_request(
        legacy,
        CreateSessionParams,
    )
    assert dump_request(mapping, CreateSessionParams) == {
        "useUltraStealth": False,
        "useStealth": True,
        "useProxy": False,
        "locales": ["en"],
        "screen": {"width": 1920, "height": 1080},
        "solveCaptchas": False,
        "adblock": False,
        "trackers": False,
        "annoyances": False,
        "region": "us",
        "startFromSnapshot": {"snapshotId": "snapshot-123"},
    }


def test_deprecated_session_fingerprint_options_keep_their_wire_format():
    mapping = {
        "device": ["desktop", "mobile"],
        "platform": ["chrome", "firefox", "safari", "edge"],
        "operating_systems": ["macos"],
        "screen": {"width": 1440, "height": 900},
    }
    legacy = CreateSessionParams(**mapping)
    payload = dump_request(mapping, CreateSessionParams)

    assert payload == dump_request(legacy, CreateSessionParams)
    assert payload["device"] == mapping["device"]
    assert payload["platform"] == mapping["platform"]
    assert payload["operatingSystems"] == mapping["operating_systems"]
    assert payload["screen"] == mapping["screen"]


def test_mapping_normalization_does_not_mutate_nested_open_mappings():
    mapping = {
        "task": "log in",
        "initial_actions": [
            {
                "custom_action": {
                    "snake_case_key": None,
                    "camelCaseKey": "unchanged",
                }
            }
        ],
        "sensitive_data": {
            "x_user": "person@example.com",
            "API_TOKEN": "secret",
        },
    }
    original = deepcopy(mapping)

    payload = dump_request(mapping, StartBrowserUseTaskParams)

    assert mapping == original
    assert payload["initialActions"] == original["initial_actions"]
    assert payload["sensitiveData"] == original["sensitive_data"]


def test_mapping_uses_existing_cross_field_validation():
    with pytest.raises(ValidationError, match="exactly one start source"):
        dump_request(
            {"image_name": "node", "snapshot_name": "snapshot"},
            CreateSandboxParams,
        )


def test_cua_custom_base_url_serializes_for_mapping_and_legacy_model():
    mapping = {
        "task": "Complete the task",
        "llm": "gpt-5.6-terra",
        "reasoning_effort": "high",
        "use_custom_api_keys": True,
        "api_keys": {"openai": "openai-key"},
        "base_urls": {
            "openai": "https://example.openai.azure.com/openai/v1/",
        },
    }
    legacy = StartCuaTaskParams(
        task="Complete the task",
        llm="gpt-5.6-terra",
        reasoning_effort="high",
        use_custom_api_keys=True,
        api_keys={"openai": "openai-key"},
        base_urls=CuaBaseUrls(openai="https://example.openai.azure.com/openai/v1/"),
    )

    assert dump_request(mapping, StartCuaTaskParams) == dump_request(
        legacy,
        StartCuaTaskParams,
    )
    assert dump_request(mapping, StartCuaTaskParams) == {
        "task": "Complete the task",
        "llm": "gpt-5.6-terra",
        "reasoningEffort": "high",
        "useCustomApiKeys": True,
        "apiKeys": {"openai": "openai-key"},
        "baseUrls": {
            "openai": "https://example.openai.azure.com/openai/v1/",
        },
    }


def test_claude_computer_use_serializes_reasoning_effort_for_mapping_and_legacy_model():
    mapping = {
        "task": "Complete the task",
        "llm": "claude-opus-5-5",
        "reasoning_effort": "xhigh",
        "use_custom_api_keys": True,
        "api_keys": {"anthropic": "anthropic-key"},
    }
    legacy = StartClaudeComputerUseTaskParams(
        task="Complete the task",
        llm="claude-opus-5-5",
        reasoning_effort="xhigh",
        use_custom_api_keys=True,
        api_keys=ClaudeComputerUseApiKeys(anthropic="anthropic-key"),
    )

    assert dump_request(mapping, StartClaudeComputerUseTaskParams) == dump_request(
        legacy,
        StartClaudeComputerUseTaskParams,
    )
    assert dump_request(mapping, StartClaudeComputerUseTaskParams) == {
        "task": "Complete the task",
        "llm": "claude-opus-5-5",
        "reasoningEffort": "xhigh",
        "useCustomApiKeys": True,
        "apiKeys": {"anthropic": "anthropic-key"},
    }


@pytest.mark.parametrize(
    ("llm", "reasoning_effort"),
    [
        ("gemini-4-neon", "xhigh"),
        ("gemini-4-hydrogen", "xhigh"),
        ("gemini-4-carbon", "high"),
        ("gemini-4-argon", "high"),
    ],
)
def test_gemini_computer_use_serializes_gemini_4_reasoning_effort_for_mapping_and_legacy_model(
    llm,
    reasoning_effort,
):
    mapping = {
        "task": "Complete the task",
        "llm": llm,
        "reasoning_effort": reasoning_effort,
        "use_custom_api_keys": True,
        "api_keys": {"google": "google-key"},
    }
    legacy = StartGeminiComputerUseTaskParams(
        task="Complete the task",
        llm=llm,
        reasoning_effort=reasoning_effort,
        use_custom_api_keys=True,
        api_keys=GeminiComputerUseApiKeys(google="google-key"),
    )

    assert dump_request(mapping, StartGeminiComputerUseTaskParams) == dump_request(
        legacy,
        StartGeminiComputerUseTaskParams,
    )
    assert dump_request(mapping, StartGeminiComputerUseTaskParams) == {
        "task": "Complete the task",
        "llm": llm,
        "reasoningEffort": reasoning_effort,
        "useCustomApiKeys": True,
        "apiKeys": {"google": "google-key"},
    }


def test_gemini_computer_use_omits_reasoning_effort_when_unset():
    assert dump_request(
        {"task": "Complete the task", "llm": "gemini-4-argon"},
        StartGeminiComputerUseTaskParams,
    ) == {"task": "Complete the task", "llm": "gemini-4-argon"}


@pytest.mark.parametrize("llm", ["muse-spark-1.3", "muse-wonder-1.0"])
def test_meta_computer_use_serializes_for_mapping_and_legacy_model(llm):
    mapping = {
        "task": "Complete the task",
        "llm": llm,
        "reasoning_effort": "max",
        "use_custom_api_keys": True,
        "api_keys": {"meta": "meta-key"},
        "use_computer_action": True,
    }
    legacy = StartMetaComputerUseTaskParams(
        task="Complete the task",
        llm=llm,
        reasoning_effort="max",
        use_custom_api_keys=True,
        api_keys=MetaComputerUseApiKeys(meta="meta-key"),
        use_computer_action=True,
    )

    assert dump_request(mapping, StartMetaComputerUseTaskParams) == dump_request(
        legacy,
        StartMetaComputerUseTaskParams,
    )
    assert dump_request(mapping, StartMetaComputerUseTaskParams) == {
        "task": "Complete the task",
        "llm": llm,
        "reasoningEffort": "max",
        "useCustomApiKeys": True,
        "apiKeys": {"meta": "meta-key"},
        "useComputerAction": True,
    }


def test_jev_computer_use_serializes_for_mapping_and_legacy_model():
    mapping = {
        "task": "Find the order",
        "llm": "jev-1.13.0",
        "text_llm": "gemini-3.5-flash-lite",
        "use_custom_api_keys": True,
        "api_keys": {"jev": "jev-key", "google": "google-key"},
    }
    legacy = StartJevComputerUseTaskParams(
        task="Find the order",
        llm="jev-1.13.0",
        text_llm="gemini-3.5-flash-lite",
        use_custom_api_keys=True,
        api_keys=JevComputerUseApiKeys(jev="jev-key", google="google-key"),
    )

    assert dump_request(mapping, StartJevComputerUseTaskParams) == dump_request(
        legacy,
        StartJevComputerUseTaskParams,
    )
    assert dump_request(mapping, StartJevComputerUseTaskParams) == {
        "task": "Find the order",
        "llm": "jev-1.13.0",
        "textLlm": "gemini-3.5-flash-lite",
        "useCustomApiKeys": True,
        "apiKeys": {"jev": "jev-key", "google": "google-key"},
    }


def test_raw_json_schema_is_copied_without_rewriting_or_dereferencing():
    schema = {
        "$defs": {
            "snake_case_name": {
                "type": "object",
                "properties": {
                    "keep_this_name": {"type": ["string", "null"], "default": None}
                },
            }
        },
        "$ref": "#/$defs/snake_case_name",
        "x-custom-keyword": {"camelCase": None},
    }
    original = deepcopy(schema)

    normalized = normalize_pydantic_schema(schema)

    assert normalized == original
    assert normalized is not schema
    assert schema == original


def test_pydantic_schema_provider_is_dereferenced_without_mutating_class():
    class Address(BaseModel):
        postal_code: str

    class Person(BaseModel):
        address: Address

    normalized = normalize_pydantic_schema(Person)

    assert "$ref" not in normalized["properties"]["address"]
    assert normalized["properties"]["address"]["properties"]["postal_code"] == {
        "title": "Postal Code",
        "type": "string",
    }


def test_extract_tool_schema_string_is_parsed_without_mutating_input():
    params = {
        "urls": ["https://example.com"],
        "schema": '{"type":"object","properties":{"snake_case":{"type":"string"}}}',
    }
    original = deepcopy(params)

    normalized = _normalize_extract_tool_params(params)

    assert params == original
    assert normalized["schema"] == {
        "type": "object",
        "properties": {"snake_case": {"type": "string"}},
    }


def test_session_disable_software_webgl_serializes_for_mapping_and_legacy_model():
    mapping = {"disable_software_webgl": True}
    legacy = CreateSessionParams(**mapping)

    assert dump_request(mapping, CreateSessionParams) == dump_request(
        legacy, CreateSessionParams
    )
    assert dump_request(mapping, CreateSessionParams)["disableSoftwareWebGL"] is True
    assert (
        dump_request({"disable_software_webgl": False}, CreateSessionParams)[
            "disableSoftwareWebGL"
        ]
        is False
    )
    assert "disableSoftwareWebGL" not in dump_request({}, CreateSessionParams)


@pytest.mark.parametrize(
    ("model", "base"),
    [
        (FetchParams, {"url": "https://example.com"}),
        (StartBatchFetchJobParams, {"urls": ["https://example.com"]}),
        (StartWebCrawlJobParams, {"url": "https://example.com"}),
    ],
)
def test_fetch_browser_operating_system_and_webgl_serialize_for_mapping_and_legacy_model(
    model, base
):
    browser = {"operating_system": "macos", "disable_software_webgl": True}
    mapping = {**base, "browser": browser}
    legacy = model(**base, browser=FetchBrowserOptions(**browser))

    expected = {"operatingSystem": "macos", "disableSoftwareWebGL": True}
    assert dump_request(mapping, model)["browser"] == expected
    assert dump_request(legacy, model)["browser"] == expected
    assert "browser" not in dump_request(base, model)
    assert dump_request({**base, "browser": {"operating_system": "ios"}}, model)[
        "browser"
    ] == {"operatingSystem": "ios"}


def test_fetch_browser_operating_system_rejects_unknown_values():
    with pytest.raises(ValidationError):
        FetchBrowserOptions(operating_system="beos")


def test_session_launch_state_parses_disable_software_webgl():
    assert (
        SessionLaunchState(**{"disableSoftwareWebGL": True}).disable_software_webgl
        is True
    )
    assert SessionLaunchState().disable_software_webgl is None
