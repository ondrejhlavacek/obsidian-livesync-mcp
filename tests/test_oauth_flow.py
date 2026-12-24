"""OAuth surface of the assembled HTTP app: discovery and client registration."""

import importlib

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


def test_unknown_client_id_never_reaches_couchdb(oauth_app):
    client = TestClient(oauth_app, base_url=RESOURCE_URL)
    with respx.mock(assert_all_called=False) as couch:
        route = couch.route(host="couch.test").respond(200, json={})
        response = client.get("/authorize", params={"client_id": "x/../../vault/_all_docs"})
    assert response.status_code == 400
    assert not route.called
