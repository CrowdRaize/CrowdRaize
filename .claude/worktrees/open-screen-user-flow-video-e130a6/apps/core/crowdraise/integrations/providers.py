"""Workspace OAuth providers (`oauth_atlassian`, `oauth_notion`), DASH-A9. Read-only access only."""

import base64
import hashlib
import itertools
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from django.conf import settings

from crowdraise.integrations import constants as c
from crowdraise.platform import providers
from crowdraise.platform.providers.errors import ProviderError


class NotSupported(Exception):
    """The provider has no such call (Notion has no token refresh)."""


class InvalidGrant(ProviderError):
    """The provider rejected a code or refresh token (400/401, invalid_grant)."""


@dataclass(frozen=True)
class WorkspaceTokens:
    access_token: str
    refresh_token: str | None
    expires_in: int | None
    scopes: list[str]
    account_ref: str
    account_name: str


@dataclass(frozen=True)
class Resource:
    id: str
    name: str
    type: str


class WorkspaceOAuthProvider:
    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        raise NotImplementedError

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> WorkspaceTokens:
        raise NotImplementedError

    def refresh(self, *, refresh_token: str) -> WorkspaceTokens:
        raise NotImplementedError

    def list_resources(self, *, access_token: str, account_ref: str) -> list[Resource]:
        raise NotImplementedError

    def revoke(self, *, access_token: str, refresh_token: str) -> bool:
        raise NotImplementedError


def code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


_counter = itertools.count(1)


class FakeWorkspaceOAuth(WorkspaceOAuthProvider):
    """Deterministic fake. `code="ok"` succeeds, `code="boom"` fails. Calls are recorded with tokens masked."""

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.resources: list[Resource] = [
            Resource("p1", "Project One", "project" if provider == c.JIRA else "database")
        ]
        self._fail: dict[str, int] = {}
        self.expired = False

    def reset(self) -> None:
        self.calls.clear()
        self._fail.clear()

    def set_resources(self, resources: list[Resource]) -> None:
        self.resources = list(resources)

    def fail_next(self, op: str, times: int = 1) -> None:
        self._fail[op] = times

    def expire_now(self) -> None:
        self.expired = True

    def _record(self, op: str, **kw: Any) -> None:
        self.calls.append((op, {k: "***" if "token" in k or k == "code_verifier" else v for k, v in kw.items()}))
        if self._fail.get(op, 0) > 0:
            self._fail[op] -= 1
            raise (InvalidGrant if op == "refresh" else ProviderError)(f"fake {op} failed")

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        self._record("authorize_url", state=state)
        return f"https://fake.example/{self.provider}/authorize?" + urlencode({"state": state, "cc": code_challenge})

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> WorkspaceTokens:
        self._record("exchange_code", code=code, code_verifier=code_verifier)
        if code != "ok":
            raise ProviderError("fake exchange failed")
        n = next(_counter)
        jira = self.provider == c.JIRA
        return WorkspaceTokens(
            f"fake-access-{n}",
            f"fake-refresh-{n}" if jira else None,
            3600 if jira else None,
            list(c.JIRA_SCOPES) if jira else [],
            "cloud-1" if jira else "ws-1",
            "Fake Site" if jira else "Fake Workspace",
        )

    def refresh(self, *, refresh_token: str) -> WorkspaceTokens:
        if self.provider == c.NOTION:
            raise NotSupported
        self._record("refresh", refresh_token=refresh_token)
        n = next(_counter)
        return WorkspaceTokens(
            f"fake-access-{n}", f"fake-refresh-{n}", 3600, list(c.JIRA_SCOPES), "cloud-1", "Fake Site"
        )

    def list_resources(self, *, access_token: str, account_ref: str) -> list[Resource]:
        self._record("list_resources", access_token=access_token)
        return list(self.resources)

    def revoke(self, *, access_token: str, refresh_token: str) -> bool:
        self._record("revoke", access_token=access_token)
        return False


class AtlassianOAuth(WorkspaceOAuthProvider):
    USE_PKCE = True  # not verified live for this app type; flip here if Atlassian rejects it

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        params = {
            "audience": "api.atlassian.com",
            "client_id": settings.ATLASSIAN_CLIENT_ID,
            "scope": " ".join(c.JIRA_SCOPES),
            "redirect_uri": redirect_uri,
            "state": state,
            "response_type": "code",
            "prompt": "consent",
        }
        if self.USE_PKCE:
            params.update(code_challenge=code_challenge, code_challenge_method="S256")
        return "https://auth.atlassian.com/authorize?" + urlencode(params)

    def _token(self, body: dict[str, str]) -> dict[str, Any]:
        with providers.http_client("oauth_atlassian") as http:
            res = http.post("https://auth.atlassian.com/oauth/token", json=body)
        if res.status_code in (400, 401, 403):
            raise InvalidGrant("atlassian rejected the grant")
        if res.status_code >= 400:
            raise ProviderError(f"atlassian token error {res.status_code}")
        return dict(res.json())

    def _tokens(self, data: dict[str, Any], account: tuple[str, str]) -> WorkspaceTokens:
        return WorkspaceTokens(
            data["access_token"],
            data.get("refresh_token"),
            data.get("expires_in"),
            str(data.get("scope", "")).split(),
            *account,
        )

    def _site(self, access_token: str) -> tuple[str, str]:
        with providers.http_client("oauth_atlassian") as http:
            res = http.get(
                "https://api.atlassian.com/oauth/token/accessible-resources",
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if res.status_code >= 400 or not res.json():
            raise ProviderError("no accessible Jira site")
        site = res.json()[0]
        return str(site["id"]), str(site["name"])

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> WorkspaceTokens:
        body = {
            "grant_type": "authorization_code",
            "client_id": settings.ATLASSIAN_CLIENT_ID,
            "client_secret": settings.ATLASSIAN_CLIENT_SECRET,
            "code": code,
            "redirect_uri": redirect_uri,
        }
        if self.USE_PKCE:
            body["code_verifier"] = code_verifier
        data = self._token(body)
        return self._tokens(data, self._site(data["access_token"]))

    def refresh(self, *, refresh_token: str) -> WorkspaceTokens:
        data = self._token(
            {
                "grant_type": "refresh_token",
                "client_id": settings.ATLASSIAN_CLIENT_ID,
                "client_secret": settings.ATLASSIAN_CLIENT_SECRET,
                "refresh_token": refresh_token,
            }
        )
        return self._tokens(data, ("", ""))

    def list_resources(self, *, access_token: str, account_ref: str) -> list[Resource]:
        url = f"https://api.atlassian.com/ex/jira/{account_ref}/rest/api/3/project/search"
        with providers.http_client("oauth_atlassian") as http:
            res = http.get(url, headers={"Authorization": f"Bearer {access_token}"}, params={"maxResults": 200})
        if res.status_code in (401, 403):
            raise InvalidGrant("jira rejected the token")
        if res.status_code >= 400:
            raise ProviderError(f"jira error {res.status_code}")
        return [Resource(str(p["id"]), str(p["name"]), "project") for p in res.json().get("values", [])]

    def revoke(self, *, access_token: str, refresh_token: str) -> bool:
        return False  # Atlassian offers no revoke call for 3LO tokens


class NotionOAuth(WorkspaceOAuthProvider):
    USE_PKCE = True  # not verified live for Notion public integrations

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        params = {
            "client_id": settings.NOTION_CLIENT_ID,
            "response_type": "code",
            "owner": "user",
            "redirect_uri": redirect_uri,
            "state": state,
        }
        if self.USE_PKCE:
            params.update(code_challenge=code_challenge, code_challenge_method="S256")
        return "https://api.notion.com/v1/oauth/authorize?" + urlencode(params)

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> WorkspaceTokens:
        body = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri}
        if self.USE_PKCE:
            body["code_verifier"] = code_verifier
        with providers.http_client("oauth_notion") as http:
            res = http.post(
                "https://api.notion.com/v1/oauth/token",
                json=body,
                auth=(settings.NOTION_CLIENT_ID, settings.NOTION_CLIENT_SECRET),
            )
        if res.status_code in (400, 401):
            raise InvalidGrant("notion rejected the grant")
        if res.status_code >= 400:
            raise ProviderError(f"notion token error {res.status_code}")
        data = res.json()
        return WorkspaceTokens(
            data["access_token"], None, None, [], str(data.get("workspace_id", "")), str(data.get("workspace_name", ""))
        )

    def refresh(self, *, refresh_token: str) -> WorkspaceTokens:
        raise NotSupported

    def list_resources(self, *, access_token: str, account_ref: str) -> list[Resource]:
        headers = {"Authorization": f"Bearer {access_token}", "Notion-Version": "2022-06-28"}
        with providers.http_client("oauth_notion") as http:
            res = http.post("https://api.notion.com/v1/search", headers=headers, json={"page_size": 100})
        if res.status_code == 401:
            raise InvalidGrant("notion rejected the token")
        if res.status_code >= 400:
            raise ProviderError(f"notion error {res.status_code}")
        out: list[Resource] = []
        for item in res.json().get("results", [])[:200]:
            kind = "database" if item.get("object") == "database" else "page"
            out.append(Resource(str(item["id"]), _notion_title(item), kind))
        return out

    def revoke(self, *, access_token: str, refresh_token: str) -> bool:
        return False


def _notion_title(item: dict[str, Any]) -> str:
    if item.get("object") == "database":
        parts = item.get("title") or []
    else:
        props = item.get("properties") or {}
        parts = next((p.get("title", []) for p in props.values() if p.get("type") == "title"), [])
    text = "".join(p.get("plain_text", "") for p in parts).strip()
    return text[:200] or "Untitled"


def register_providers() -> None:
    providers.register(
        "oauth_atlassian",
        interface=WorkspaceOAuthProvider,
        real=AtlassianOAuth,
        fake=lambda: FakeWorkspaceOAuth(c.JIRA),
    )
    providers.register(
        "oauth_notion", interface=WorkspaceOAuthProvider, real=NotionOAuth, fake=lambda: FakeWorkspaceOAuth(c.NOTION)
    )
