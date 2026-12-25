import os
import time
from pathlib import Path
from typing import Callable, Generator, Optional

import httpx

from .exceptions import HyperbrowserError
from .sandbox_common import RETRYABLE_STATUS_CODES

# The `aud` that identity tokens must be issued for.
AUDIENCE = "https://api.hyperbrowser.ai"
REFRESH_MARGIN_SECONDS = 60


class WorkloadIdentityAuth(httpx.Auth):
    """Exchanges identity tokens for access tokens, and reuses each until it
    nears expiry. Works with both httpx clients."""

    # Lets auth_flow read the responses it asks for.
    requires_response_body = True

    def __init__(
        self,
        rule_id: str,
        base_url: str,
        get_identity_token: Optional[Callable[[], str]] = None,
    ):
        self._rule_id = rule_id
        self._token_url = f"{base_url}/api/workload-identity/token"
        self._get_identity_token = get_identity_token
        self._access_token = ""
        self._refresh_at = 0.0

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        if time.time() >= self._refresh_at:
            # Carries the timeout of the request that needed the token.
            extensions = request.extensions
            if self._get_identity_token is not None:
                identity_token = self._get_identity_token()
            elif os.environ.get("HYPERBROWSER_IDENTITY_TOKEN_FILE"):
                path = os.environ["HYPERBROWSER_IDENTITY_TOKEN_FILE"]
                identity_token = Path(path).read_text().strip()
            else:
                response = yield _github_request(extensions)
                if response.status_code != 200:
                    raise HyperbrowserError(
                        "GitHub Actions did not return an identity token",
                        status_code=response.status_code,
                        retryable=response.status_code in RETRYABLE_STATUS_CODES,
                    )
                identity_token = response.json()["value"]

            response = yield httpx.Request(
                "POST",
                self._token_url,
                json={"ruleId": self._rule_id, "identityToken": identity_token},
                extensions=extensions,
            )
            self._store(response)

        request.headers["x-api-key"] = self._access_token
        response = yield request
        if response.status_code == 401:
            # The next request signs in again.
            self._refresh_at = 0.0

    def _store(self, response: httpx.Response) -> None:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or "accessToken" not in body:
            raise HyperbrowserError(
                body.get("message")
                or f"Workload identity sign-in failed with status {response.status_code}",
                status_code=response.status_code,
                code=body.get("error"),
                retryable=response.status_code in RETRYABLE_STATUS_CODES,
                service="control",
            )
        self._access_token = body["accessToken"]
        self._refresh_at = time.time() + body["expiresIn"] - REFRESH_MARGIN_SECONDS


def _github_request(extensions: dict) -> httpx.Request:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not token:
        raise HyperbrowserError(
            "No identity token found. Pass get_identity_token, set "
            "HYPERBROWSER_IDENTITY_TOKEN_FILE, or give the GitHub Actions job the "
            "id-token: write permission."
        )
    return httpx.Request(
        "GET",
        httpx.URL(url).copy_merge_params({"audience": AUDIENCE}),
        headers={"Authorization": f"Bearer {token}"},
        extensions=extensions,
    )
