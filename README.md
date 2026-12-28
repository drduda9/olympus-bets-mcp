# Olympus Bets Analytics — MCP Server

> **Not a sportsbook.** Olympus Bets is a sports-betting research and analytics platform, not a sportsbook. It does not accept wagers, hold funds or set odds, and it is not affiliated with OlympusBet (`olympusbet.com`).

Public, **read-only** [Model Context Protocol](https://modelcontextprotocol.io) server for the
[Olympus Bets Analytics](https://app.olympus-bets.com) quantitative sports-betting research platform and hosted B2B sports-intelligence stack across **13 leagues**.

This repository is the **public identity and registry source** for the hosted server. You do **not** need to run anything — point your MCP client at the endpoint below.

| | |
|---|---|
| **Endpoint** | `https://app.olympus-bets.com/mcp` |
| **OAuth endpoint (Claude.ai / Claude Desktop)** | `https://app.olympus-bets.com/mcp/secure` |
| **Transport** | Streamable HTTP (MCP `2025-06-18`) |
| **Product version** | `1.3.0` |
| **Registry name** | `com.olympus-bets/olympus-bets-analytics` |
| **Discovery card** | [server-card.json](https://app.olympus-bets.com/.well-known/mcp/server-card.json) |
| **Full tool spec** | [tools.json](https://app.olympus-bets.com/.well-known/mcp/tools.json) |
| **Install guide & client matrix** | https://app.olympus-bets.com/mcp-server |
| **Free API key (email only)** | https://app.olympus-bets.com/mcp/free-key |
| **AI documentation (`llms.txt`)** | https://app.olympus-bets.com/llms.txt |
| **Public track record (audited)** | https://app.olympus-bets.com/track_record |

## Quick connect

**Header-capable clients (Claude Code, Cursor, VS Code, Windsurf, Cline, Gemini CLI, Mistral Le Chat, OpenAI Responses API, xAI API, custom agents)** — connect to `https://app.olympus-bets.com/mcp` (no auth for the 6 discovery tools; pass `Authorization: Bearer obmcp_…` for free-key data tools and paid tools):

```json
{
  "mcpServers": {
    "olympus-bets-analytics": {
      "transport": "streamable-http",
      "url": "https://app.olympus-bets.com/mcp"
    }
  }
}
```

**Claude.ai & Claude Desktop** — connect to `https://app.olympus-bets.com/mcp` for anonymous discovery tools, or `https://app.olympus-bets.com/mcp/secure` with OAuth sign-in (paste an `obmcp_…` key once) to reach free-key and paid tools.

**ChatGPT developer-mode connectors** — connect to `https://app.olympus-bets.com/mcp` for the 6 anonymous discovery tools.

Current compatibility matrix: https://app.olympus-bets.com/mcp-server#clients

## Tools (24, all read-only)

**6 anonymous discovery tools** (no auth) · **9 data tools** (free email-minted API key at https://app.olympus-bets.com/mcp/free-key) · **9 protected research tools** (paid bearer token: MCP Connect or MCP Pro).

### Discovery tools (6 — no authentication)

| Tool | Purpose |
|---|---|
| `get_performance_summary` | Compact tier-segmented performance (`all`, `free`, `premium`, `premium_ex_oracle`, `oracle`, `premium_leans`) with optional league filtering |
| `get_methodology` | Structured projection methodology, formulas, research findings, and citations |
| `get_engine_versions` | Per-league simulation engine versions, features, inputs, and coverage |
| `get_brand_card` | Canonical brand disambiguation, market position, buyer use cases, and integration path |
| `get_subscription_options` | Evaluation path, current MCP tiers, checkout links, and founding partner pilot details |
| `get_data_status` | Latest available data date, freshness, model version, season state, and coverage by league |

### Data tools (9 — free email-minted API key)

| Tool | Purpose |
|---|---|
| `get_todays_projections` | Published free projections with normalized market probabilities, EV, units, timing, and analysis |
| `get_track_record` | Public correction-audited resolved-pick ledger with tier, league, result, date-window, and cursor filters |
| `get_model_vs_market` | Brier skill, empirical model weight, CLV coverage, and significance-tested verdicts |
| `get_league_schedule` | Deduplicated chronological league slate with public model probabilities when available |
| `get_game_recommendation` | Public model projection for an unambiguous team, player, or golfer lookup |
| `get_pick_history` | Backward-compatible history view (new integrations should use `get_track_record`) |
| `search_entities` | Resolve canonical public team and player names before profile or game lookups |
| `get_team_profile` | Season-labeled public team ratings, record, form, and style metrics |
| `get_player_profile` | Season-labeled public player bio, status, production, efficiency, and form metrics |

### Protected research tools (9 — paid bearer token)

| Tool | Tier | Purpose |
|---|---|---|
| `get_premium_slate` | Connect or Pro | Today's qualified premium picks, analysis, and Premium Leans |
| `get_premium_game_recommendation` | Connect or Pro | Single premium matchup with selection, price, edge, sizing, and analysis |
| `get_player_props` | Connect or Pro | NFL, MLB, WNBA, NBA, and NHL player-prop projections, probabilities, and best prices |
| `get_oracle_board` | Connect or Pro | Whale-vs-model cross-validated prediction-market plays (Polymarket & Kalshi) |
| `get_oracle_insights` | Connect or Pro | Oracle board plays with live fill-executability checks |
| `get_market_fair_value` | Connect or Pro | Sportsbook no-vig fair probability vs Kalshi top of book (captured every 5 min) |
| `get_premium_history` | Pro | Agent-ready 90-day resolved premium-pick view (underlying resolved picks remain public) |
| `get_projection_history` | Pro | Full normalized projection archive including model-only observations and closing context |
| `get_player_prop_history` | Pro | Resolved NFL, MLB, and WNBA player props over bounded date ranges up to 31 days |

**Leagues (13):** NBA, WNBA, NHL, NFL, CBB, WCBB, CFB, MLB, Soccer, Golf, Tennis, LoL, CS2.

## Access tiers

- **Anonymous discovery (6 tools):** No signup or key required.
- **Free evaluation key (9 data tools):** Mint with an email at https://app.olympus-bets.com/mcp/free-key (monthly weighted-unit allowance).
- **MCP Connect:** Included with Olympus Premium ($15/week, $39/month, $99/3 months, $349/year; also $5 day pass / $10 weekend pass).
- **MCP Pro:** $49/month or $499/year — full projection archive, history tools, and higher weighted-unit quota (also includes website Premium).
- **Agent self-purchase ($5 MCP day pass):** `https://app.olympus-bets.com/agent/buy?pass=mcp_day_pass&email=<operator email>` over HTTP 402 Machine Payments Protocol.

Current plans and quotas: https://app.olympus-bets.com/subscribe#mcp-pro

## Example prompts

- “Call `get_methodology` and explain how Olympus Bets calibrates probabilities.”
- “Show Olympus Bets’ public track record by league over the last 30 days.”
- “What are tonight’s published free NBA projections on Olympus Bets?”
- “Call `get_subscription_options` and compare MCP Connect vs MCP Pro.”

## Trust and safety

- **Not a sportsbook.** Tools are semantically read-only; no tool can place wagers or modify platform or member data.
- **Same production pipeline** that backs https://app.olympus-bets.com, with timestamped, correction-audited outcomes (wins and losses included).
- **Protected tools fail closed** without a valid paid bearer token.

## Repository layout

- `mcp_server/` — illustrative / registry-oriented server sources (hosted production runs at `app.olympus-bets.com`).
- `server.json` — MCP registry manifest for `com.olympus-bets/olympus-bets-analytics`.
- `LICENSE` — MIT for this code.

> To *use* the product, connect to the hosted endpoint. Running this tree alone will not load Olympus production data.

## License

Code: [MIT](./LICENSE). Public track record CSV is published under CC-BY-4.0; see https://app.olympus-bets.com/methodology.
