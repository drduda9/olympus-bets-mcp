# Olympus Bets Analytics — MCP Server

Standalone Model Context Protocol server exposing the platform's public read-only surface to AI agents inside Claude Desktop, Cursor, Windsurf, ChatGPT desktop, and any other MCP client.

## Endpoints

- **Public**: `https://app.olympus-bets.com/mcp` (Streamable HTTP transport)
- **Discovery card**: `https://app.olympus-bets.com/.well-known/mcp/server-card.json`
- **Bind**: `127.0.0.1:9011` (loopback only — nginx is the public-facing proxy)

## Tools (19 read-only)

Full machine-readable spec (params/output schema, tier, weighted unit cost, auth) for all 19 tools: **https://app.olympus-bets.com/.well-known/mcp/tools.json** (generated from `mcp_server/catalog.py` by `tools/generate_well_known_json.py`). `public/.well-known/mcp/server-card.json`'s `links.toolsSpec` points there — it is a separate document from `/openapi.json`, which is the unrelated WebMCP REST API and has zero overlap with these tool names.

| Tool | Access | Weighted Units | Purpose |
|---|---|---|---|
| `get_todays_projections` | Public | 0 | Today's free projections with edge, units, tier |
| `get_performance_summary` | Public | 0 | Live track-record split by tier and league |
| `get_track_record` | Public | 0 | Filtered resolved-pick history |
| `get_methodology` | Public | 0 | Pipeline summary, formulas, research findings |
| `get_engine_versions` | Public | 0 | Per-league engine version table |
| `get_model_vs_market` | Public | 0 | Honest model-vs-market skill assessment |
| `get_league_schedule` | Public | 0 | Schedule for a league and date |
| `get_game_recommendation` | Public | 0 | Model projection for a specific game |
| `get_pick_history` | Public | 0 | Legacy filtered resolved-pick view |
| `get_brand_card` | Public | 0 | Canonical brand metadata for citation |
| `get_subscription_options` | Public | 0 | Plans, MCP access, trial terms, checkout links |
| `get_data_status` | Public | 0 | Per-league data freshness and coverage |
| `search_entities` | Public | 0 | Resolve canonical team/player names |
| `get_team_profile` | Public | 0 | Season-labelled public team analytics |
| `get_player_profile` | Public | 0 | Season-labelled public player analytics |
| `get_premium_slate` | Connect or Pro | 5 | Current protected premium projections |
| `get_premium_game_recommendation` | Connect or Pro | 2 | Protected premium matchup detail |
| `get_premium_history` | Pro | 10 | Agent-ready 90-day resolved-pick convenience view |
| `get_projection_history` | Pro | 15 | Full available queryable normalized projection archive, including model-only observations and supported player props where coverage exists |

Protected calls require `Authorization: Bearer obmcp_<token>`. Resolved published picks remain public; MCP Pro's historical value is the broader queryable projection universe, outcome/market context, and agent research workflow. Archive start dates and model-only completeness vary by league and era.

**Monthly weighted-unit quota**: MCP Connect 1,000 units/month · MCP Pro 10,000 units/month (`mcp_server/catalog.py::PLAN_MONTHLY_UNITS` — single source of truth, also returned by the `get_subscription_options` tool). Worked examples (quota // per-call unit cost, single-tool-only, not additive across tools in the same month — verified in `tests/test_mcp_tools_spec_parity.py::test_readme_worked_examples_match_catalog_math`): at Connect's quota (1,000 units), that buys ~200 `get_premium_slate` calls (1,000 / 5) or ~500 `get_premium_game_recommendation` calls (1,000 / 2) per month; at Pro's quota (10,000 units, which can also call the two Connect-tier tools), ~666 `get_projection_history` calls (10,000 / 15) or ~1,000 `get_premium_history` calls (10,000 / 10), mixed with any of the above. Weighted-unit costs and quotas both live in `mcp_server/catalog.py` (`TOOL_ACCESS`, `PLAN_MONTHLY_UNITS`) — imported by `server.py`'s auth gate so the published numbers and the enforced numbers cannot drift apart.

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
3. Add the tool entry to `mcp_server/catalog.py`, then run `tools/generate_well_known_json.py`; the server card and discovery aliases are generated from that catalog.
4. Restart with `sudo systemctl restart olympus-mcp.service`.

## Why standalone (not WebMCP only)

WebMCP runs in the browser via the MCP-B polyfill — it requires a user to load the Olympus Bets page first. The standalone MCP server is **discoverable from registries** (Smithery, mcp.so, Cursor Directory, Anthropic MCP Registry) and reachable from native MCP clients without anyone loading the website. That's the difference between "a website AI knows about" and "a tool AI users invoke directly."
