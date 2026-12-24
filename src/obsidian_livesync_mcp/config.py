"""Configuration from environment variables with sensible defaults."""

import os
from dataclasses import dataclass, field


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _split_list(raw: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Config:
    couch_url: str = os.environ.get("OBSIDIAN_COUCH_URL", "") or os.environ.get("COUCHDB_URL", "")
    couch_user: str = os.environ.get("OBSIDIAN_COUCH_USER", "") or os.environ.get(
        "COUCHDB_USER", ""
    )
    couch_pass: str = os.environ.get("OBSIDIAN_COUCH_PASS", "") or os.environ.get(
        "COUCHDB_PASSWORD", ""
    )
    db_name: str = (
        os.environ.get("OBSIDIAN_COUCH_DB", "")
        or os.environ.get("COUCHDB_DB", "")
        or os.environ.get("COUCHDB_DATABASE", "obsidian-vault")
    )

    # LiveSync path obfuscation passphrase (optional — set to match your
    # LiveSync client's passphrase when usePathObfuscation is enabled)
    obfuscate_passphrase: str | None = os.environ.get("OBSIDIAN_OBFUSCATE_PASSPHRASE") or None

    # Ephemeral capability URLs for out-of-band transfers.
    link_ttl_seconds: int = field(default_factory=lambda: _env_int("MCP_LINK_TTL_SECONDS", 300))
    max_upload_bytes: int = field(
        default_factory=lambda: _env_int("MCP_MAX_UPLOAD_BYTES", 100 * 1024 * 1024)
    )
    max_concurrent_transfers: int = field(
        default_factory=lambda: _env_int("MCP_MAX_CONCURRENT_TRANSFERS", 2)
    )

    # OAuth/OIDC configuration (optional — OAuth is opt-in, but all fields
    # are required once OAUTH_ISSUER_URL is set)
    oauth_issuer_url: str | None = os.environ.get("OAUTH_ISSUER_URL") or None
    oauth_client_id: str | None = os.environ.get("OAUTH_CLIENT_ID") or None
    oauth_client_secret: str | None = os.environ.get("OAUTH_CLIENT_SECRET") or None
    oauth_authorized_email: str | None = os.environ.get("OAUTH_AUTHORIZED_EMAIL") or None
    oauth_allowed_redirect_uris: tuple[str, ...] = field(
        default_factory=lambda: _split_list(os.environ.get("OAUTH_ALLOWED_REDIRECT_URIS", ""))
    )

    def __post_init__(self):
        if not self.couch_url:
            raise ValueError("CouchDB URL is required. Set OBSIDIAN_COUCH_URL or COUCHDB_URL.")
        if self.oauth_issuer_url:
            if not self.oauth_client_id:
                raise ValueError("OAUTH_CLIENT_ID is required when OAUTH_ISSUER_URL is set.")
            if not self.oauth_client_secret:
                raise ValueError("OAUTH_CLIENT_SECRET is required when OAUTH_ISSUER_URL is set.")
            if not self.oauth_authorized_emails:
                raise ValueError(
                    "OAUTH_AUTHORIZED_EMAIL is required when OAUTH_ISSUER_URL is set. "
                    "Without it, any user who can authenticate with the OIDC provider "
                    "would have full vault access."
                )
            if not self.oauth_allowed_redirect_uris:
                raise ValueError(
                    "OAUTH_ALLOWED_REDIRECT_URIS is required when OAUTH_ISSUER_URL is set. "
                    "Without it, a login link crafted by anyone could deliver an "
                    "authorization code for the vault to their own server."
                )
        if self.link_ttl_seconds <= 0:
            raise ValueError("MCP_LINK_TTL_SECONDS must be positive.")
        if self.max_upload_bytes <= 0:
            raise ValueError("MCP_MAX_UPLOAD_BYTES must be positive.")
        if self.max_concurrent_transfers <= 0:
            raise ValueError("MCP_MAX_CONCURRENT_TRANSFERS must be positive.")

    def __repr__(self) -> str:
        return (
            f"Config(couch_url={self.couch_url!r}, couch_user={self.couch_user!r}, "
            f"couch_pass='***', db_name={self.db_name!r}, "
            f"oauth_issuer_url={self.oauth_issuer_url!r}, "
            f"oauth_client_secret='***')"
        )

    @property
    def db_url(self) -> str:
        return f"{self.couch_url}/{self.db_name}"

    @property
    def oauth_enabled(self) -> bool:
        return self.oauth_issuer_url is not None

    @property
    def oauth_authorized_emails(self) -> tuple[str, ...]:
        return _split_list(self.oauth_authorized_email or "")

    def is_redirect_uri_allowed(self, redirect_uri: str) -> bool:
        if "#" in redirect_uri:
            return False
        return any(
            redirect_uri.startswith(allowed) if allowed.endswith("/") else redirect_uri == allowed
            for allowed in self.oauth_allowed_redirect_uris
        )

    @property
    def oauth_callback_path(self) -> str:
        return "/oauth/callback"
