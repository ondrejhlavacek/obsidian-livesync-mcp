# obsidian-livesync-mcp

An MCP server and CLI that gives you direct access to your Obsidian vault through CouchDB — the same database that [Obsidian LiveSync](https://github.com/vrtmrz/obsidian-livesync) uses to sync your notes.

No Obsidian app required. Works on headless servers, in CI pipelines, from AI agents, or anywhere you can run Python.

## Features

- **Full vault CRUD** — read, write, append, delete, and search notes
- **Large note helpers** — inspect size/cost and read text notes by character range
- **Attachments** — add, get, remove, list, find embeds/orphans, and move/rename binary files with link rewriting
- **Frontmatter & tags** — read/update YAML properties, list and search by tag
- **Backlinks & outbound links** — find connections between notes via content scanning
- **Two transports** — stdio (local) and streamable-http (remote/networked)
- **OAuth 2.1** — OIDC-delegating authorization server for remote MCP clients (claude.ai, etc.)
- **API key auth** — simple Bearer token for headless/CI use
- **CLI included** — `obsidian` command with subcommands for terminal use
- **LiveSync-compatible writes** — proper Rabin-Karp V3 chunking, xxhash64 content-addressed IDs
- **Docker-ready** — single-container deployment

## How it works

If you use Obsidian LiveSync, your vault is already stored in CouchDB. This tool talks directly to that CouchDB instance — reading, writing, searching, and managing notes using the same document/chunk format that LiveSync uses. Changes sync back to Obsidian automatically.

## Who this is for

- **Self-hosted LiveSync users** who want programmatic vault access
- **Homelab operators** running headless servers with no GUI
- **AI agent builders** who need to give Claude, GPT, or other agents access to an Obsidian vault via MCP
- **Automation pipelines** that read/write notes (changelogs, daily notes, project docs)

## Relationship to upstream

This is a fork of [suhasvemuri/obsidian-self-mcp](https://github.com/suhasvemuri/obsidian-self-mcp), which provided a basic proof-of-concept. This project has been substantially rewritten with:

- **LiveSync-compatible writes** — the original only read from CouchDB; writes didn't produce valid LiveSync documents. This fork implements proper Rabin-Karp V3 content-defined chunking and xxhash64 content-addressed chunk IDs, so writes sync back to Obsidian correctly.
- **Correct delete behavior** — the original used CouchDB hard-deletes (`_deleted: true`), which orphaned files on synced devices. Now uses LiveSync soft-delete semantics.
- **Shared chunk safety** — deletes and updates no longer destroy chunks that are still referenced by other notes.
- **Attachment operations** — binary files can be managed through MCP or the CLI without opening Obsidian.
- **Soft-delete awareness** — reads and listings filter out LiveSync-deleted notes instead of surfacing tombstones.
- **OAuth 2.1 support** — full OIDC-delegating authorization server for remote MCP clients.
- **Streamable HTTP transport** — run as a networked server, not just stdio.
- **API key authentication** — Bearer token auth for headless deployments.
- **Comprehensive test suite** — coverage across the client, chunking, OAuth, server, and utilities.
- **Path handling fixes** — correct case preservation and `_`-prefix escaping for doc IDs.
- **Docker support** — containerized deployment.

## Requirements

- Python 3.10+
- A CouchDB instance with Obsidian LiveSync data
- The database name, URL, and credentials

## Installation

```bash
pip install obsidian-livesync-mcp            # core (stdio + HTTP transport)
pip install obsidian-livesync-mcp[oauth]     # with OAuth/OIDC support
```

Or install from source:

```bash
git clone https://github.com/dismantl/obsidian-livesync-mcp.git
cd obsidian-livesync-mcp
pip install -e .            # runtime only
pip install -e ".[oauth]"   # with OAuth/OIDC support (pyjwt + cryptography)
pip install -e ".[dev]"     # with dev tools (ruff, pytest, respx) + OAuth deps
```

## Configuration

Set these environment variables:

```bash
export OBSIDIAN_COUCH_URL="http://your-couchdb-host:5984"
export OBSIDIAN_COUCH_USER="your-username"
export OBSIDIAN_COUCH_PASS="your-password"
export OBSIDIAN_COUCH_DB="obsidian-vault"    # optional, defaults to "obsidian-vault"
```

If LiveSync has `usePathObfuscation` enabled, also set the matching LiveSync passphrase:

```bash
export OBSIDIAN_OBFUSCATE_PASSPHRASE="your-livesync-passphrase"
```

## MCP Server Setup

The server supports two transports: **stdio** (default, for local clients) and **streamable-http** (for remote/networked access).

### Task-only MCP

This fork adds a task-only server mode for a single, existing Markdown note in the configured
LiveSync database. Start a separate server instance from this fork and set `MCP_TASK_NOTE` to
the exact vault-relative path, including its case and the `.md` suffix. The server exposes
`get_task_snapshot`, `apply_task_command`, and `undo_completion`. General vault MCP tools
and attachment routes are disabled in this mode.

For native clients, use a TLS reverse proxy in front of the Streamable HTTP endpoint. Keep
the CouchDB credentials and MCP token in server-side configuration. Set `MCP_API_KEY` from
your secret store, or configure OIDC as described below. Clients authenticate to
`https://tasks.example.com/mcp` using their MCP credential.

```bash
export MCP_TASK_NOTE="Lists/Tasks.md"
export MCP_TRANSPORT="streamable-http"
export MCP_HOST="127.0.0.1"
export MCP_RESOURCE_URL="https://tasks.example.com"
python -m obsidian_livesync_mcp.server
```

Configure the CouchDB environment variables above before starting the server. Task mode
requires a plain-text LiveSync note using supported content-addressed chunks. Select Tasks'
Dataview format in Obsidian. If the vault's Tasks global filter requires a tag, include that
tag in new task titles. Existing leading and trailing tags, including those interleaved
with fields, are preserved when a task is renamed. Include existing inline tags in the new
title to specify their placement. The only supported completion recurrence
is `every month on the 23rd` with a compatible due date and no additional scheduling behavior
or nested content. Tasks with indeterminate list boundaries require editing in Obsidian.

#### Commands, replay and conflicts

Read a snapshot and persist the full desired-state command before sending it. Keep its UUID,
base revision, expected state, and original timezone-aware action timestamp unchanged on retry.
Use the snapshot task ID when available. A locator for a task without an ID is valid only at
its exact snapshot revision. The tool's input schema lists the command shapes and snapshot
capabilities indicate which operations a task accepts.

A successful response gives `applied` or `already_applied`, the original accepted revision,
and affected tasks as visible in the latest verified snapshot. The server records replay
receipts in the same CouchDB parent write as the task edit. An ordinary Obsidian LiveSync
write can remove these receipts, and CouchDB can prune old revision ancestry. When replay
cannot prove the outcome, a stale command returns a conflict with `details.outcome` set
to `unknown`. Keep the original command pending for reconciliation or user review. Reusing
its intent with a new UUID or a changed base revision can apply a second edit.

The server checks for siblings before and after publication. A pre-existing sibling blocks the
write. If a sibling reaches CouchDB between the final check and the revision-guarded write,
CouchDB can accept the command on one branch while retaining the sibling. In that case the
tool returns `replication_conflict` with `details.accepted_revision` and `details.outcome`
set to `unknown`. The accepted revision identifies the branch that received the command.
Preserve that information while resolving the conflict in Obsidian, then fetch a fresh
snapshot and reconcile the original command. A transport interruption can also leave the
outcome unknown. MCP errors use `isError` and a structured error code.

Undo requires the original completion receipt and the completed occurrence and successor
guards from its response. Use the current snapshot revision for the inverse. For stable IDs,
intervening task-server edits may coexist with Undo if the revision chain proves that neither
occurrence nor its surrounding task context changed. Undo for tasks without an ID requires
the original completion revision. Missing history or a changed occurrence requires user review.

### Stdio (Claude Desktop / Claude Code)

Add to your Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json`) or Claude Code settings (`.claude/settings.json`):

```json
{
  "mcpServers": {
    "obsidian-livesync-mcp": {
      "command": "python",
      "args": ["-m", "obsidian_livesync_mcp.server"],
      "env": {
        "OBSIDIAN_COUCH_URL": "http://your-couchdb-host:5984",
        "OBSIDIAN_COUCH_USER": "your-username",
        "OBSIDIAN_COUCH_PASS": "your-password",
        "OBSIDIAN_COUCH_DB": "obsidian-vault"
      }
    }
  }
}
```

### Streamable HTTP

Run as an HTTP server for remote MCP clients:

```bash
export OBSIDIAN_COUCH_URL="http://your-couchdb-host:5984"
export OBSIDIAN_COUCH_USER="your-username"
export OBSIDIAN_COUCH_PASS="your-password"
export MCP_TRANSPORT="streamable-http"
export MCP_HOST="0.0.0.0"    # optional, defaults to 0.0.0.0
export MCP_PORT="8080"        # optional, defaults to 8080
export MCP_API_KEY="your-secret-key"  # optional, enables Bearer token auth
export MCP_RESOURCE_URL="https://your-mcp-server.example.com"  # public URL for remote transfer URLs
python -m obsidian_livesync_mcp.server
```

When `MCP_API_KEY` is set and OAuth is not, clients must include `Authorization: Bearer your-secret-key` in requests. Set `MCP_RESOURCE_URL` to the server's public URL for remote transfer URLs. If unset, generated URLs default to `http://localhost:{MCP_PORT}`, which is only useful from the same host.

Large binary download/upload URLs are short-lived capability URLs served from `MCP_RESOURCE_URL`. They do not require the MCP bearer token, so use HTTPS in production. The in-memory link store assumes a single server worker.

### OAuth Authentication (for claude.ai and other remote MCP clients)

For MCP clients that require OAuth (like claude.ai), the server can act as a full OAuth 2.1 authorization server that delegates user authentication to any OIDC provider (Authelia, Keycloak, Auth0, etc.):

```bash
export OBSIDIAN_COUCH_URL="http://your-couchdb-host:5984"
export OBSIDIAN_COUCH_USER="your-username"
export OBSIDIAN_COUCH_PASS="your-password"
export MCP_TRANSPORT="streamable-http"
export MCP_RESOURCE_URL="https://your-mcp-server.example.com"  # public URL

# OIDC provider configuration
export OAUTH_ISSUER_URL="https://your-oidc-provider.example.com"
export OAUTH_CLIENT_ID="your-client-id"         # registered with the OIDC provider
export OAUTH_CLIENT_SECRET="your-client-secret"  # registered with the OIDC provider
export OAUTH_AUTHORIZED_EMAIL="you@example.com"  # required: only these emails (comma-separated) can access
export OAUTH_ALLOWED_REDIRECT_URIS="https://claude.ai/api/mcp/auth_callback"  # required: where login may return

python -m obsidian_livesync_mcp.server
```

**How it works:**

1. The MCP client (e.g., claude.ai) discovers OAuth endpoints via `/.well-known/oauth-authorization-server`
2. It dynamically registers as a client and initiates the authorization code flow with PKCE
3. You authenticate once via your OIDC provider's login page in a browser
4. The MCP client receives tokens and uses them for all subsequent requests

**Setup requirements:**

- Install with OAuth support: `pip install obsidian-livesync-mcp[oauth]`
- Register the MCP server as a client with your OIDC provider
- Set the redirect URI to `{MCP_RESOURCE_URL}/oauth/callback` (e.g., `https://your-mcp-server.example.com/oauth/callback`)
- Make the CouchDB user the only member of the `mcp_oauth` database. Write access to it equals access to the vault. If the user is not a server admin, create the database in advance and make the user its admin
- The OIDC provider must include the `email` and `email_verified` claims in ID tokens or from its UserInfo endpoint

**OAuth and API key can coexist:** If both `OAUTH_ISSUER_URL` and `MCP_API_KEY` are set, both methods are accepted. This lets claude.ai use OAuth while Claude Code continues using the API key.

| Variable | Required | Description |
|----------|----------|-------------|
| `OAUTH_ISSUER_URL` | For OAuth | OIDC provider's issuer URL (triggers OAuth mode) |
| `OAUTH_CLIENT_ID` | For OAuth | Client ID registered with the OIDC provider |
| `OAUTH_CLIENT_SECRET` | For OAuth | Client secret for the OIDC provider |
| `OAUTH_AUTHORIZED_EMAIL` | For OAuth | Comma-separated email addresses authorized to access the vault. Removing one does not end its existing sessions. To end them, stop the server, change the list, delete all access and refresh token documents in `mcp_oauth`, and start the server again. |
| `OAUTH_ALLOWED_REDIRECT_URIS` | For OAuth | Comma-separated redirect URIs that OAuth clients may register. An entry ending with `/` matches as a prefix. |
| `MCP_API_KEY` | No | Static Bearer token (works alongside or instead of OAuth) |
| `MCP_RESOURCE_URL` | For OAuth / transfer URLs | Public URL of the MCP server |
| `MCP_LINK_TTL_SECONDS` | No | Transfer URL lifetime in seconds (default 300) |
| `MCP_MAX_UPLOAD_BYTES` | No | Global upload cap for capability URLs (default 100MB) |
| `MCP_MAX_CONCURRENT_TRANSFERS` | No | Concurrent download/upload route limit (default 2) |

### Docker

```bash
docker build -t obsidian-livesync-mcp .
docker run -p 8080:8080 \
  -e OBSIDIAN_COUCH_URL="http://your-couchdb-host:5984" \
  -e OBSIDIAN_COUCH_USER="your-username" \
  -e OBSIDIAN_COUCH_PASS="your-password" \
  -e MCP_TRANSPORT="streamable-http" \
  -e MCP_API_KEY="your-secret-key" \
  obsidian-livesync-mcp
```

### Available MCP Tools

| Tool | Description |
|------|-------------|
| `list_notes` | List notes with metadata, optionally filtered by folder |
| `get_file_info` | Inspect size, type, content type, chunk count, and inline cost without fetching chunks |
| `read_note` | Read the full content of a note |
| `read_note_range` | Read a character range from a text note, including head/tail slices |
| `write_note` | Create or update a note |
| `search_notes` | Search note content (case-insensitive) |
| `append_note` | Append content to an existing note |
| `delete_note` | Delete a note with LiveSync-compatible soft-delete semantics |
| `list_folders` | List all folders with note counts |
| `read_frontmatter` | Read frontmatter properties from a note |
| `update_frontmatter` | Set/update frontmatter properties (JSON input) |
| `list_tags` | List all tags in the vault with counts |
| `search_by_tag` | Find notes containing a specific tag |
| `get_backlinks` | Find notes that link to a given note |
| `get_outbound_links` | List wikilinks from a note |
| `add_attachment` | Add or replace a binary attachment from base64 bytes |
| `get_attachment` | Download an attachment as base64, with a 10 MB default size guard |
| `get_attachment_range` | Read a small byte range from a binary attachment as base64 |
| `list_attachments` | List binary attachments with metadata |
| `create_download_url` | Create a short-lived HTTP URL for downloading a note or attachment out-of-band |
| `create_upload_url` | Create a short-lived HTTP URL for uploading/replacing a note or attachment out-of-band |
| `remove_attachment` | Remove an attachment, blocking referenced files unless forced |
| `find_attachment_embeds` | Find notes that embed or link to an attachment |
| `find_orphan_attachments` | List attachments that no note references |
| `move_attachment` | Move or rename an attachment and rewrite note references |

### Large Text Notes

Use `get_file_info` before reading unknown-size files. It returns the stored byte size, text/binary classification, content type, chunk count, and estimated inline byte cost. If a note is too large for a full `read_note`, use `read_note_range` to page through it by character offset. Negative offsets read relative to the end, which is useful for tail reads.

Large text writes can already be done incrementally: create the first chunk of content with `write_note`, then add subsequent chunks with `append_note`. Both paths write LiveSync-compatible documents and chunks.

### Attachments

Attachment tools treat binary files as LiveSync `type="newnote"` parent documents. Over MCP, file bytes cross the boundary as base64 strings (`add_attachment`, `get_attachment`). The CLI uses real local files for upload/download. LiveSync plain-text file types (`.md`, `.txt`, `.svg`, `.html`, `.csv`, `.css`, `.js`, `.xml`, `.canvas`) should be managed with the note/text APIs instead of `add_attachment`.

For large binary files over streamable HTTP, prefer `create_download_url` and `create_upload_url`, then use the returned `curl` command. The URL token is bound to one vault path server-side. Downloads are reusable until expiry; uploads are single-use. Use `get_attachment_range` only for small peeks such as file headers.

Reference discovery matches by case-insensitive basename, the same limitation as the existing backlink scan. Link rewriting preserves basename-only references, but explicit path references must match the moved attachment path so duplicates in other folders are not rewritten. If two folders contain attachments with the same filename, embed/orphan results are ambiguous.

## CLI Usage

The `obsidian` command provides the same operations from the terminal:

```bash
# List notes
obsidian list
obsidian list "Dev Projects" -n 10
obsidian ls                              # alias

# Read a note
obsidian read "Notes/todo.md"
obsidian cat "Notes/todo.md"             # alias

# Write a note
obsidian write "Notes/new.md" "# Hello"
obsidian write "Notes/new.md" -f local-file.md
echo "content" | obsidian write "Notes/new.md"

# Search
obsidian search "kubernetes" -d "Dev Projects" -n 5
obsidian grep "kubernetes"               # alias

# Append to a note
obsidian append "Notes/log.md" "New entry"

# Delete a note
obsidian delete "Notes/old.md"
obsidian rm "Notes/old.md" -y            # skip confirmation
obsidian prune-orphans                   # dry-run orphan chunk scan
obsidian prune-orphans --delete          # delete only after all devices are synced

# Frontmatter properties
obsidian props "Notes/todo.md"                      # read properties
obsidian props "Notes/todo.md" --set status=done     # set a property
obsidian props "Notes/todo.md" --set 'tags=["a","b"]' status=active

# Tags
obsidian tags                            # list all tags with counts
obsidian tags "Dev Projects"             # tags in a folder
obsidian tags --find "project"           # find notes with a tag

# Backlinks and links
obsidian backlinks "Notes/todo.md"       # notes linking to this note
obsidian links "Notes/todo.md"           # outbound wikilinks from this note

# Attachments
obsidian attach add "Attachments/photo.png" -f ./photo.png
obsidian attach get "Attachments/photo.png" -o /tmp/photo.png
obsidian attach ls Attachments
obsidian attach embeds "Attachments/photo.png"
obsidian attach orphans Attachments
obsidian attach mv "Attachments/photo.png" "Media/photo.png"
obsidian attach rm "Media/photo.png" -y

# Health and repair
obsidian health "Sample/todo.md"
obsidian repair "Sample/todo.md" --from-file ./todo.md
obsidian repair "Sample/photo.png" --from-file ./photo.png --binary

# List folders
obsidian folders
obsidian tree                            # alias
```

## How LiveSync stores data

LiveSync splits each file into a parent document (metadata + ordered list of chunk IDs) and one or more chunk documents (the actual content). Text files use `type="plain"`; binary attachments use `type="newnote"`. This tool handles the parent/chunk model transparently — reads reassemble chunks in order, writes create chunk documents before the parent, and default deletes use LiveSync-compatible soft-delete semantics.

Binary chunks are independently base64-encoded byte ranges. Correct reassembly decodes each chunk and joins bytes; joining base64 strings corrupts multi-chunk binaries.

Without path obfuscation, document IDs are lowercased vault paths. Paths starting with `_` (like `_Changelog/`) get a `/` prefix since CouchDB reserves `_`-prefixed IDs. With path obfuscation enabled, set `OBSIDIAN_OBFUSCATE_PASSPHRASE` to the same passphrase used by LiveSync so the tool can generate the matching `f:` document IDs.

## LiveSync Compatibility

This tool talks directly to CouchDB and must match LiveSync's document format. The following compatibility constraints apply:

| Setting | Supported Value | Default | Notes |
|---------|---------------|---------|-------|
| `encrypt` | `false` | `true` | E2EE not supported — all data would be unreadable |
| `usePathObfuscation` | `false` or `true` | `true` | When enabled, set `OBSIDIAN_OBFUSCATE_PASSPHRASE` to the LiveSync passphrase |
| `enableCompression` | `false` | `false` | DEFLATE compressed chunks not supported |
| `handleFilenameCaseSensitive` | `false` | `false` | Doc IDs are always lowercased |

> **Important:** LiveSync defaults to E2EE enabled. Disable E2EE when setting up your vault for use with this tool. Path obfuscation may remain enabled when `OBSIDIAN_OBFUSCATE_PASSPHRASE` is configured.

### Compatible Settings

These settings can be any value — reads always work, writes use LiveSync defaults:

| Setting | Our Behavior |
|---------|-------------|
| `hashAlg` | Writes use `xxhash64` (LiveSync default). Reads work with any hash algorithm. |
| `chunkSplitterVersion` | Writes use LiveSync v3 Rabin-Karp chunks. Reads work with any splitter. |
| `customChunkSize` | Reads work with any chunk size. Writes follow LiveSync v3 fixed-unit sizing, so this setting does not change write boundaries. |
| `useEden` | Deprecated. Ignored on read, writes set `eden: {}`. |

### Unsupported Features

| Feature | Impact |
|---------|--------|
| End-to-end encryption (E2EE) | All note content is unreadable |
| Data compression (`enableCompression`) | Chunk data appears garbled |
| Chunk packs (`chunkpack` type) | Packed chunks are not fetched |

## License

MIT
