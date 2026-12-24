"""OAuth surface of the assembled HTTP app: discovery and client registration."""

import importlib

import httpx
import pytest
import respx
from starlette.testclient import TestClient

import obsidian_livesync_mcp.config as config_module
import obsidian_livesync_mcp.server as server_module

COUCH_URL = "http://couch.test:5984"
RESOURCE_URL = "https://mcp.example.com"


@pytest.fixture
def oauth_app(monkeypatch):
    env = {
        "MCP_TRANSPORT": "streamable-http",
        "MCP_API_KEY": "static-key",
        "MCP_RESOURCE_URL": RESOURCE_URL,
        "OBSIDIAN_COUCH_URL": COUCH_URL,
        "OAUTH_ISSUER_URL": "https://accounts.example.com",
        "OAUTH_CLIENT_ID": "client-id",
        "OAUTH_CLIENT_SECRET": "client-secret",
        "OAUTH_AUTHORIZED_EMAIL": "user@example.com",
        "OAUTH_ALLOWED_REDIRECT_URIS": (
            "https://claude.ai/api/mcp/auth_callback, https://chatgpt.com/connector/oauth/"
        ),
    }
    with monkeypatch.context() as patched:
        for name, value in env.items():
            patched.setenv(name, value)
        importlib.reload(config_module)
        yield importlib.reload(server_module).mcp.streamable_http_app()
    importlib.reload(config_module)
    importlib.reload(server_module)


def test_resource_metadata_matches_mcp_url(oauth_app):
    client = TestClient(oauth_app, base_url=RESOURCE_URL)
    metadata_url = f"{RESOURCE_URL}/.well-known/oauth-protected-resource/mcp"

    with respx.mock:
        response = client.post("/mcp", json={})

    assert response.status_code == 401
    assert f'resource_metadata="{metadata_url}"' in response.headers["www-authenticate"]
    assert client.get(metadata_url).json()["resource"] == f"{RESOURCE_URL}/mcp"


@pytest.mark.parametrize(
    ("redirect_uri", "status"),
    [
        ("https://claude.ai/api/mcp/auth_callback", 201),
        ("https://chatgpt.com/connector/oauth/abc123", 201),
        ("https://claude.ai/api/mcp/auth_callback/other", 400),
        ("https://chatgpt.com/connector/oauth/../../other", 400),
        ("https://chatgpt.com.evil.example/connector/oauth/abc", 400),
        ("https://chatgpt.com/connector/oauth/abc123#fragment", 400),
        ("https://evil.example/callback", 400),
    ],
)
def test_registration_only_accepts_allowed_redirect_uris(oauth_app, redirect_uri, status):
    client = TestClient(oauth_app, base_url=RESOURCE_URL)
    with respx.mock(assert_all_called=False) as couch:
        couch.get(url__startswith=f"{COUCH_URL}/mcp_oauth/client:").respond(404)
        couch.put(url__startswith=f"{COUCH_URL}/mcp_oauth/client:").respond(201, json={"ok": True})
        response = client.post(
            "/register",
            json={"redirect_uris": [redirect_uri], "token_endpoint_auth_method": "none"},
        )
    assert response.status_code == status


def test_malformed_client_id_never_reaches_couchdb(oauth_app):
    client = TestClient(oauth_app, base_url=RESOURCE_URL)
    with respx.mock(assert_all_called=False) as couch:
        route = couch.route(host="couch.test").respond(200, json={})
        response = client.get("/authorize", params={"client_id": "x/../../vault/_all_docs"})
    assert response.status_code == 400
    assert not route.called


@pytest.mark.parametrize(
    ("resource", "expected_host"),
    [
        (f"{RESOURCE_URL}/mcp", "accounts.example.com"),
        ("https://evil.example/mcp", "claude.ai"),
        (f"{RESOURCE_URL}.evil.example/mcp", "claude.ai"),
    ],
)
def test_login_starts_only_for_own_resource(oauth_app, monkeypatch, resource, expected_host):
    client_id = "0b6f0c5e-3f0a-4c55-9d7e-6a1c2f6d8b11"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"
    provider = server_module._oauth_provider
    monkeypatch.setattr(
        provider, "_authorization_endpoint", "https://accounts.example.com/authorize"
    )
    client = TestClient(oauth_app, base_url=RESOURCE_URL, follow_redirects=False)
    with respx.mock as couch:
        couch.get(f"{COUCH_URL}/mcp_oauth/client:{client_id}").respond(
            200, json={"client_id": client_id, "redirect_uris": [redirect_uri]}
        )
        response = client.get(
            "/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "code_challenge": "challenge",
                "code_challenge_method": "S256",
                "resource": resource,
            },
        )
    assert response.status_code == 302
    assert httpx.URL(response.headers["location"]).host == expected_host
