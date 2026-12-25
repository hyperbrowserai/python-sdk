from hyperbrowser import AsyncHyperbrowser, Hyperbrowser
from hyperbrowser.tools import WebsiteExtractTool


def invalid_sync_requests(client: Hyperbrowser) -> None:
    client.computer_action.click("session-id", keys="Shift_L")  # M,P
    client.computer_action.scroll("session-id", keys=[123])  # M,P
    client.sessions.create({"made_up_option": True})  # M,P
    client.web.fetch({})  # M,P
    client.web.fetch({"url": 42})  # M,P
    client.web.fetch(
        {  # P
            "url": "https://example.com",
            "outputs": {"formats": [{"type": "xml"}]},  # M
        }
    )
    client.web.fetch(
        {  # P
            "url": "https://example.com",
            "browser": {"operating_system": "beos"},  # M
        }
    )
    client.web.fetch(
        {  # P
            "url": "https://example.com",
            "browser": {"disable_software_webgl": "yes"},  # M
        }
    )
    client.web.fetch(
        {  # P
            "url": "https://example.com",
            "actions": {"mode": "lenient"},  # M
        }
    )
    client.web.fetch(
        {  # P
            "url": "https://example.com",
            "actions": {
                "steps": [{"type": "wait", "until": "duration"}]  # M
            },
        }
    )
    client.sandboxes.create({"image_name": "node", "cpu": "four"})  # M,P
    client.secrets.create({"description": "missing name"})  # M,P
    client.sandboxes.create({"image_name": "node", "secrets": {"A": 1}})  # M,P
    client.sandboxes.create_image_build(
        {  # P
            "image_name": "custom_node",
            "input_sha256": "abc123",
            "input_size_bytes": 123,
            "source_platform": "linux/arm64",  # M
        }
    )
    client.sandboxes.list_image_builds({"status": "cancelled"})  # M,P
    client.sandboxes.create_image_build(
        {  # P
            "image_name": "custom",
            "input_sha256": "abc123",
            "input_size_bytes": 123,
            "builder_cpus": "eight",  # M
        }
    )
    client.sandboxes.get_or_build_image(
        context_path=".",
        force_build="yes",  # M,P
        image_init={"command": 42},  # M,P
    )
    client.sandboxes.build_image_from_dockerfile(
        context_path=".",
        image_name="custom",
        expected_context_fingerprint=123,  # M,P
        builder_memory_mib="16g",  # M,P
    )
    client.sandboxes.build_image_from_docker_image(
        docker_image="local/app:latest",
        image_name="custom",
        builder_scratch_mib="64g",  # M,P
    )
    client.sandboxes.start_from_snapshot({"image_name": "node"})  # M,P
    client.agents.gemini_computer_use.start(
        {  # P
            "task": "Complete the task",
            "llm": "gemini-4-argon",
            "reasoning_effort": "max",  # M
        }
    )
    WebsiteExtractTool.runnable(
        client,
        {"urls": ["https://example.com"], "unknown": True},  # M,P
    )


async def invalid_async_requests(client: AsyncHyperbrowser) -> None:
    await client.computer_action.scroll("session-id", scroll_y=1)  # M,P
    await client.computer_action.scroll_at_cursor("session-id", keys="Shift_L")  # M,P
    await client.computer_action.drag("session-id", [], keys="Shift_L")  # M,P
    await client.sandboxes.create_image_build(
        {  # P
            "image_name": "custom",
            "input_sha256": "abc123",
            "input_size_bytes": 123,
            "builder_memory_mib": "16g",  # M
        }
    )
    await client.sandboxes.get_or_build_image(
        docker_image="local/app:latest",
        wait_timeout="600",  # M,P
    )
    await client.sandboxes.build_image_from_dockerfile(
        context_path=".",
        image_name="custom",
        builder_cpus="eight",  # M,P
    )
    await client.sandboxes.build_image_from_docker_image(
        docker_image="local/app:latest",
        image_name="custom",
        builder_scratch_mib="64g",  # M,P
    )
    await client.sessions.create(
        {"screen": {"width": "wide", "height": 720}}  # M,P
    )
    await client.agents.browser_use.start({"task": 123})  # M,P
    await client.agents.browser_use.start(
        {"task": "Browse", "output_model_schema": True}  # M,P
    )


def invalid_webmcp_requests(client: Hyperbrowser) -> None:
    client.sessions.webmcp.invoke("s", {"toolRef": "t"})  # M,P
    client.sessions.webmcp.start("s", {"input": {}})  # M,P
    client.sessions.webmcp.invoke("s", {"tool_ref": "t", "input": []})  # M,P
    client.sessions.webmcp.get_result("s", "i", {"wait_seconds": "30"})  # M,P


async def invalid_async_webmcp_requests(client: AsyncHyperbrowser) -> None:
    await client.sessions.webmcp.invoke("s", {"tool_ref": "t", "timeout_seconds": "60"})  # M,P
    await client.sessions.webmcp.get_result("s", "i", {"waitSeconds": 30})  # M,P


def invalid_web_bot_auth_and_proxy_routes_requests(client: Hyperbrowser) -> None:
    client.sessions.create({"web_bot_auth": {"onlyDomains": ["a.com"]}})  # M,P
    client.sessions.create({"web_bot_auth": "yes"})  # M,P
    client.sessions.create({"proxy_routes": [{"match": "a.com"}]})  # M,P
    client.sessions.create({"proxy_routes": [{"match": "*", "proxy": "up"}]})  # M,P


def invalid_credential_requests(client: Hyperbrowser) -> None:
    client.secrets.create({"name": "github", "type": "credential"})  # M,P
    client.secrets.create({"name": "github", "value": {"username": "a"}})  # M,P
    client.secrets.list({"type": "login"})  # M,P
    client.secrets.update("github", {"metadata": {"browser": {"allowedOrigins": []}}})  # M,P
    client.secrets.create({"name": "github", "allowed_origins": "https://x.io"})  # M,P
    client.vaults.create({"name": "v", "entries": {"A": {"version": 1}}})  # M,P
    client.vaults.create({"name": "v", "source": {"type": "1password"}})  # M,P
    client.vaults.update("v", {"entries": {"A": {"item": "i", "field": "f"}}})  # M,P
    client.sandboxes.create({"image_name": "node", "one_password": {"token": "t", "vault": "v"}})  # M,P
    client.sandboxes.create({"image_name": "node", "onePassword": {"token": "t", "vault": "v", "fields": {}}})  # M,P
    client.sessions.create({"credentials": "github"})  # M,P
    client.sessions.create({"credentials": [{"login": "github"}]})  # M,P
    client.sessions.credentials.fill("s", {"credential": "github"})  # M,P
    client.sessions.credentials.fill("s", {"vault": "v", "fields": [{"field": "U"}]})  # M,P
    client.sessions.credentials.fill("s", {"credential": "c", "fields": [], "pageId": "p"})  # M,P
    client.sessions.create({"credentials": [{"onePassword": "op-token"}]})  # M,P
    client.sessions.credentials.fill("s", {"one_password": {"token": "t", "vault": "v"}, "fields": []})  # M,P
    client.sessions.credentials.fill("s", {"one_password": {"token": "t", "vault": "v", "allowedOrigins": []}, "fields": []})  # M,P
    client.sessions.credentials.fill("s", {"credential": "c", "fields": [{"selector": "input", "ref": {"item": "i"}}]})  # M,P


async def invalid_async_credential_requests(client: AsyncHyperbrowser) -> None:
    await client.secrets.add_version("github", {"username": "a"})  # M,P
    await client.sessions.credentials.fill("s", {"credential": "c", "fields": [], "frame": "u"})  # M,P
    await client.vaults.create({"entries": {}})  # M,P
    sandbox = await client.sandboxes.get("s")
    await sandbox.exec("x", one_password={"token": "t", "vault": "v", "fields": {"A": {"item": "i"}}})  # M,P


def invalid_gpu_requests(client: Hyperbrowser) -> None:
    client.sandboxes.create({"image_name": "cuda", "gpu": "A100"})  # M,P
    client.sandboxes.create({"image_name": "cuda", "gpu_count": "2"})  # M,P
    client.sandboxes.create({"image_name": "cuda", "preempt": "false"})  # M,P
    client.sandboxes.create({"snapshot_name": "saved", "gpu": "H100"})  # M,P
    client.sandboxes.list({"status": "provisioning"})  # M,P
    client.sandboxes.get_or_build_image(context_path=".", enable_gpu_builds="yes")  # M,P
    sandbox = client.sandboxes.get("sandbox")
    sandbox.wait_until_ready(timeout="20")  # M,P
    sandbox.computer_action({"action": "click", "x": "left"})  # M,P


def invalid_customer_protected_requests(client: Hyperbrowser) -> None:
    client.secrets.create({"name": "g", "protection": "vendor"})  # M,P
    client.secrets.create({"name": "g", "customer_key": "pem"})  # M,P
    client.secrets.unwrap("g", "not a key")  # M,P
    client.secrets.unwrap("g", [], version="newest")  # M,P
    client.secrets.replace_version_wrapping("g", 1, {"envelope": "e"})  # M,P
    client.sandboxes.create({"image_name": "node", "vault": {"name": "v"}})  # M,P
    sandbox = client.sandboxes.get("s")
    sandbox.exec("x", vault={"name": "v", "unwrapped": {"A": {"version": 1}}})  # M,P
    sandbox.exec("x", secrets={"A": {"name": "a", "unwrapped": 1}})  # M,P


def invalid_telemetry_requests(client: Hyperbrowser) -> None:
    client.sessions.create({"telemetry_stream": "yes"})  # M,P
    client.sessions.telemetry.stream("s", {"lastEventId": 4})  # M,P
    client.sessions.telemetry.list("s", {"order": "newest"})  # M,P
    client.sessions.console_logs.list("s", {"log_levels": ["fatal"]})  # M,P
    client.telemetry.destination.set({"signals": ["logs"]})  # M,P


async def invalid_async_telemetry_requests(client: AsyncHyperbrowser) -> None:
    client.sessions.telemetry.stream("s", {"replay": "some"})  # M,P
    await client.sessions.network_calls.list("s", {"methods": ["get"]})  # M,P
