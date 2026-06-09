# Olympus Bets Analytics — MCP Server

Standalone Model Context Protocol server exposing the platform's public read-only surface to AI agents inside Claude Desktop, Cursor, Windsurf, ChatGPT desktop, and any other MCP client.

## Endpoints

- **Public**: `https://app.olympus-bets.com/mcp` (Streamable HTTP transport)
- **Discovery card**: `https://app.olympus-bets.com/.well-known/mcp/server-card.json`
- **Bind**: `127.0.0.1:9011` (loopback only — nginx is the public-facing proxy)

## Tools (9 read-only)

| Tool | Purpose |
|---|---|
| `get_todays_projections` | Today's free projections with edge, units, tier |
| `get_performance_summary` | Live track-record split by tier and league |
| `get_track_record` | Filtered resolved-pick history |
| `get_methodology` | Pipeline summary, formulas, research findings |
| `get_engine_versions` | Per-league engine version table |
| `get_league_schedule` | Schedule for a league + date |
| `get_game_recommendation` | Model projection for a specific game |
| `get_pick_history` | Filtered ledger slice (premium masked) |
| `get_brand_card` | Canonical brand metadata for citation |

## Architecture

- `server.py` — `FastMCP` app with all tool definitions; exports `app` (ASGI) for uvicorn
- `data_loader.py` — file-system readers + mtime-aware cache + static knowledge tables (engine versions, methodology summary)
- All tools read directly from canonical platform data files (`data/best_bets/*`, `data/<league>/*`, `data/best_bets_tracking/*`). Same data the website reads — no separate datastore.

## Run locally (dev)

```bash
/var/www/olympus_bets/venv/bin/python -m uvicorn mcp_server.server:app \
    --host 127.0.0.1 --port 9011 --reload
```

Test with curl:

```bash
# Initialize
curl -X POST http://127.0.0.1:9011/mcp \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1.0.0"}}}'
```

## Production

Runs as systemd unit `olympus-mcp.service` (User=www-data, MemoryMax=256M, restart=always). Behind nginx at the public path `/mcp`.

Logs: `journalctl -u olympus-mcp.service -n 200`

## Adding a tool

1. Add a `@mcp.tool(...)` decorated function in `server.py` with a thorough docstring (clients use the docstring to decide when to call it).
2. Add the canonical data loader to `data_loader.py` if needed.
3. Add the tool entry to `public/.well-known/mcp/server-card.json` so registries pick it up.
4. Restart with `sudo systemctl restart olympus-mcp.service`.

## Why standalone (not WebMCP only)

WebMCP runs in the browser via the MCP-B polyfill — it requires a user to load the Olympus Bets page first. The standalone MCP server is **discoverable from registries** (Smithery, mcp.so, Cursor Directory, Anthropic MCP Registry) and reachable from native MCP clients without anyone loading the website. That's the difference between "a website AI knows about" and "a tool AI users invoke directly."
