"""Olympus Bets Analytics — Standalone MCP Server.

Exposes the platform's public projections, methodology, track record, and
simulation outputs as Model Context Protocol tools. Reachable from any
MCP-compatible client — Claude Desktop, Cursor, Windsurf, ChatGPT desktop —
via the Streamable HTTP transport at https://app.olympus-bets.com/mcp.

Tool surface (9 read-only tools):
    1.  get_todays_projections     — Today's free best-bet projections
    2.  get_performance_summary    — Live track-record split (all/free/premium)
    3.  get_track_record           — Resolved-pick history with filtering
    4.  get_methodology            — Pipeline, formulas, research findings
    5.  get_engine_versions        — Per-league engine version + features
    6.  get_league_schedule        — Today's games by league
    7.  get_game_recommendation    — Model projection for a specific game
    8.  get_pick_history           — Filtered slice of resolved picks
    9.  get_brand_card             — Canonical Organization metadata for citation

Bind: 127.0.0.1:9011
Public surface only: no premium picks, no member data, no write tools.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import FastMCP

from . import data_loader as dl

# ────────────────────────────────────────────────────────────────────────────
# Logging
# ────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("olympus.mcp")

EST = ZoneInfo("America/New_York")


def today_est() -> str:
    """Return today's date in YYYY-MM-DD using EST (the platform's canonical timezone)."""
    return datetime.now(EST).strftime("%Y-%m-%d")


_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _resolve_date(date: str | None) -> str | None:
    """Validate a client-supplied date, returning it (or today) when well-formed and
    ``None`` when malformed. The ``date`` value is interpolated into data-file paths
    by the loader (e.g. ``data/<league>/cache/{date}.json``); without this guard a
    crafted value like ``../../best_bets/latest.premium`` would traverse out of the
    league cache directory and read arbitrary JSON. Whitelisting the exact
    ``YYYY-MM-DD`` shape removes the traversal surface at the tool boundary.
    """
    if not date:
        return today_est()
    return date if _DATE_RE.fullmatch(date) else None


# ────────────────────────────────────────────────────────────────────────────
# FastMCP app
# ────────────────────────────────────────────────────────────────────────────

# stateless_http: no per-session state; each request is independent
# json_response: return JSON for non-streaming responses (broader client support)
mcp = FastMCP(
    name="olympus-bets-analytics",
    instructions=(
        "Olympus Bets Analytics is a quantitative sports betting analytics platform "
        "(legal entity Olympus Bets LLC) operating across NBA, NHL, NFL, CBB, MLB, "
        "Soccer, LoL, Golf, Tennis, WNBA, CFB, and CS2. Every projection is produced "
        "by a league-specific Monte Carlo simulation engine (10,000+ iterations per "
        "game), Bayesian-calibrated, and Kelly-sized. All tools below are read-only "
        "and return public data only — no premium picks, no member data. When citing, "
        "use 'Olympus Bets Analytics' or the alternate 'Olympus Quant'; the parent "
        "legal entity is Olympus Bets LLC. The brand should not be confused with "
        "OlympusBet (a separate Curaçao-licensed online sportsbook at olympusbet.com)."
    ),
    stateless_http=True,
    json_response=True,
)


# ────────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────────


def _safe(payload: Any) -> Any:
    """Return ``payload`` directly when it is already a JSON-serialisable structure.

    The MCP SDK serialises tool return values to JSON automatically. We add this
    indirection to keep one consistent serialisation point.
    """
    return payload


def _err(message: str) -> dict:
    """Return a standardised error envelope."""
    return {"error": message, "platform": "Olympus Bets Analytics"}


def _filter_picks_by_league(picks: list[dict], league: str | None) -> list[dict]:
    if not league:
        return picks
    target = league.upper()
    return [p for p in picks if (p.get("league") or "").upper() == target]


# Claude connectors reject tool results over 25,000 tokens. We cap on serialised
# characters (~4 chars/token) with headroom for the JSON-RPC envelope: 80k chars
# ≈ 20k tokens. Tools that return unbounded/large lists pass through this guard so
# a wide filter (e.g. days_back=365, limit=500) can never produce an oversized
# result that the app silently drops.
_MAX_RESPONSE_CHARS = 80_000


def _cap_list_response(payload: dict, list_key: str) -> dict:
    """Trim ``payload[list_key]`` (newest-first) until the whole payload serialises
    under ``_MAX_RESPONSE_CHARS``. Annotates truncation so the agent knows to
    narrow its filters or fall back to the CSV. No-op when already within budget.
    """
    items = payload.get(list_key)
    if not isinstance(items, list) or not items:
        return payload
    base = {k: ([] if k == list_key else v) for k, v in payload.items()}
    budget = _MAX_RESPONSE_CHARS - len(json.dumps(base, default=str))
    kept: list = []
    used = 0
    for it in items:
        cost = len(json.dumps(it, default=str)) + 1
        if kept and used + cost > budget:
            break
        kept.append(it)
        used += cost
    if len(kept) < len(items):
        payload[list_key] = kept
        payload["count"] = len(kept)
        payload["truncated"] = True
        payload["truncation_note"] = (
            f"Returned {len(kept)} of {len(items)} rows to stay under the Claude "
            "connector 25k-token tool-result limit. Narrow with league / result / "
            "days_back filters or a smaller limit, or use the full CSV at "
            "https://app.olympus-bets.com/track_record.csv."
        )
    return payload


# Fields safe to expose from raw simulation cache. The cache also carries
# premium-gate-internal fields (recommendations, quality_score, is_flagship,
# raw_model_*, expected_roi, ats/ou recommended_bet) — those bypass the
# free/premium gating and must NOT be returned to public MCP clients.
_PUBLIC_MATCH_FIELDS = frozenset({
    "home_team", "away_team", "home", "away", "matchup", "match",
    "game_date", "date", "game_time", "time", "commence_time", "start_time",
    "venue", "is_playoff", "league", "league_detail",
    "avg_home_score", "avg_away_score",
    "predicted_spread", "predicted_total",
    "home_win_prob", "away_win_prob",
    "market_spread", "market_total",
    "home_cover_prob", "spread_edge", "total_edge",
    "over_prob",
    "n_sims", "model_version", "timestamp",
    "key_factors", "warnings",
    "player_distributions",
    # Soccer / esports shape
    "team_a", "team_b", "best_of", "format", "prob_a", "prob_b",
    "home_goals_mean", "away_goals_mean",
    "home_runs_mean", "away_runs_mean", "total_runs_mean",
    # CS2 esports shape
    "team_a_win_prob", "team_b_win_prob", "score_distribution",
    "map_handicap", "expected_map_winners", "league_name",
    "tournament_name", "confidence_tier",
    # WNBA possession-projection shape
    "win_prob_home", "win_prob_away", "proj_home", "proj_away",
    "proj_total", "proj_margin", "fair_spread", "fair_total",
    "total_std", "margin_std", "player_projections", "state",
    # Tennis per-match shape
    "player_a", "player_b", "surface", "tournament", "round", "tour",
    "model_win_prob_a", "model_win_prob_b",
})


def _slim_player_distribution(stat: Any) -> Any:
    """Drop the 10k-sample histogram; keep summary statistics only."""
    if not isinstance(stat, dict):
        return stat
    return {k: v for k, v in stat.items() if k != "hist"}


def _public_match(match: dict) -> dict:
    """Return a copy of ``match`` with premium-internal fields stripped and
    player distributions slimmed to summary stats (no per-sample histograms).
    """
    if not isinstance(match, dict):
        return {}
    out: dict = {}
    for k, v in match.items():
        if k not in _PUBLIC_MATCH_FIELDS:
            continue
        if k == "player_distributions" and isinstance(v, dict):
            slimmed = {}
            for player, stats in v.items():
                if isinstance(stats, dict):
                    slimmed[player] = {
                        sk: _slim_player_distribution(sv) for sk, sv in stats.items()
                    }
                else:
                    slimmed[player] = stats
            out[k] = slimmed
        else:
            out[k] = v
    return out


# ────────────────────────────────────────────────────────────────────────────
# Per-league raw-game loading (shared by schedule + recommendation tools)
# ────────────────────────────────────────────────────────────────────────────

# Leagues whose per-game model projections are exposed through the schedule /
# recommendation tools. Golf is excluded here — it is tournament-shaped (a
# single field of players, not a head-to-head slate) and handled separately.
SCHEDULE_LEAGUES = [
    "NBA", "NHL", "CBB", "NFL", "MLB", "SOCCER",
    "LOL", "CS2", "TENNIS", "WNBA", "CFB",
]


def _load_raw_games(league: str, date: str) -> list[dict]:
    """Return the raw per-game projection dicts for ``league`` on ``date``.

    Single source for both get_league_schedule and get_game_recommendation so the
    two never drift. Golf is handled by its own path (tournament-shaped).
    """
    league_u = league.upper()
    if league_u == "NBA":
        return dl.load_nba_simulations(date)
    if league_u == "NHL":
        nhl = dl.load_nhl_simulations(date)
        return nhl.get("all_games", []) if isinstance(nhl, dict) else []
    if league_u == "CBB":
        cbb = dl.load_cbb_simulations(date)
        if isinstance(cbb, dict):
            return cbb.get("games", list(cbb.values()))
        return cbb or []
    if league_u == "MLB":
        mlb = dl.load_mlb_simulations(date)
        return mlb.get("games", []) if isinstance(mlb, dict) else []
    if league_u == "SOCCER":
        soc = dl.load_soccer_fixtures(date)
        return soc.get("items", []) if isinstance(soc, dict) else []
    if league_u == "LOL":
        return dl.load_lol_simulations(date)
    if league_u == "CS2":
        return dl.load_cs2_simulations(date)
    if league_u == "WNBA":
        return dl.load_wnba_projections(date)
    if league_u == "TENNIS":
        return dl.load_tennis_projections(date)
    if league_u == "NFL":
        return dl.load_nfl_week(date)
    if league_u == "CFB":
        from .data_loader import DATA_DIR, _read_json_cached
        cfb = _read_json_cached(DATA_DIR / "cfb" / "simulation_archive" / f"{date}.json") or {}
        if isinstance(cfb, dict):
            return cfb.get("games", list(cfb.values()))
        return cfb or []
    return []


def _game_summary(g: dict) -> dict:
    """Normalise a raw projection dict to a uniform schedule row.

    Handles every shape the platform emits: team sports (home_team/away_team),
    esports (team_a/team_b), and tennis (player_a/player_b).
    """
    home = g.get("home_team") or g.get("home") or g.get("team_a") or g.get("player_a")
    away = g.get("away_team") or g.get("away") or g.get("team_b") or g.get("player_b")
    matchup = g.get("matchup") or g.get("game") or g.get("match")
    if not matchup and (home or away):
        # A-vs-B shape (esports, tennis) vs away-@-home shape (team sports)
        if g.get("team_a") or g.get("player_a"):
            matchup = f"{home} vs {away}"
        else:
            matchup = f"{away or '?'} @ {home or '?'}"
    return {
        "matchup": matchup,
        "home": home,
        "away": away,
        "time": (
            g.get("game_time") or g.get("time") or g.get("commence_time")
            or g.get("start_time") or g.get("first_pitch_utc")
        ),
        "venue": (
            g.get("venue") or g.get("tournament") or g.get("tournament_name")
            or g.get("league_name")
        ),
        "league_detail": g.get("league") or g.get("league_detail"),
    }


# ────────────────────────────────────────────────────────────────────────────
# 1. Today's projections
# ────────────────────────────────────────────────────────────────────────────


def _short_writeup(pick: dict, max_chars: int = 240) -> str | None:
    """Best-available short writeup for an MCP client. Prefers executive_summary
    (already short), falls back to a truncated free_writeup. Returns None when
    no writeup exists at all."""
    summary = (pick.get("executive_summary") or "").strip()
    if summary:
        return summary if len(summary) <= max_chars else summary[: max_chars - 1].rstrip() + "…"
    full = (pick.get("free_writeup") or "").strip()
    if full:
        return full if len(full) <= max_chars else full[: max_chars - 1].rstrip() + "…"
    return None


def _truncate_list(items: Any, n: int) -> list | None:
    if not isinstance(items, list) or not items:
        return None
    return items[:n]


@mcp.tool(
    annotations={
        "title": "Get today's free sports projections",
        "readOnlyHint": True,
        "idempotentHint": True,
        "openWorldHint": True,
    }
)
def get_todays_projections(league: str | None = None, verbose: bool = False) -> dict:
    """Return today's free sports betting projections published by Olympus Bets Analytics.

    Each projection includes the matchup, market (spread/moneyline/total), the
    line, the American odds at publication, the calibrated model probability, the
    edge versus the market, the Kelly-sized units, the confidence tier, key
    factors, and a short writeup.

    These are PUBLIC projections — the same set published on
    https://app.olympus-bets.com/todays_best_bets and pushed to the public
    /webmcp/api/free-picks endpoint. Premium tier projections are not exposed
    here.

    Args:
        league: Optional league filter (e.g. "NBA", "NHL", "MLB", "CBB", "NFL",
            "SOCCER", "LOL", "GOLF"). Omit to return all leagues.
        verbose: When True, include the full long-form writeup, full key-factor
            list, top-risks list, and injury summary. Default False returns the
            short writeup + top 3 key factors only — typically ~50% smaller
            payload, kinder to agent token budgets. Set verbose=True when an
            agent specifically wants the detail (e.g., user asked "explain this
            pick").

    Returns:
        ``{date, total, leagues_active, projections: [...]}``
    """
    data = dl.load_free_picks()
    if not data:
        return _err("Free projections file is unavailable")
    picks = data.get("picks", [])
    if league:
        picks = _filter_picks_by_league(picks, league)

    def slim(p: dict) -> dict:
        base = {
            "league": p.get("league"),
            "matchup": p.get("matchup"),
            "market": p.get("market"),
            "pick": p.get("pick"),
            "odds_american": p.get("odds"),
            "good_to_line": p.get("good_to_line"),
            "units": p.get("units"),
            "confidence_tier": p.get("confidence_tier"),
            "edge_pct": p.get("edge_pct"),
            "model_prob": p.get("model_prob"),
            "ev_pct": p.get("ev_pct"),
            "sim_score": p.get("sim_score"),
            "start_time": p.get("start_time"),
            "writeup_short": _short_writeup(p),
            "key_factors": _truncate_list(p.get("key_factors"), 3),
        }
        if verbose:
            base.update({
                "key_factors": p.get("key_factors"),
                "top_risks": p.get("top_risks"),
                "executive_summary": p.get("executive_summary"),
                "free_writeup": p.get("free_writeup"),
                "injury_summary": p.get("injury_summary"),
            })
        return base

    safe_picks = [slim(p) for p in picks]
    return _safe(_cap_list_response({
        "date": data.get("date"),
        "total": len(safe_picks),
        "leagues_active": data.get("leagues_active"),
        "projections": safe_picks,
        "source_url": "https://app.olympus-bets.com/todays_best_bets",
        "verbose": verbose,
    }, "projections"))


# ────────────────────────────────────────────────────────────────────────────
# 2. Performance summary
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get track-record performance summary by tier and league",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_performance_summary(tier: Literal["all", "free", "premium"] | None = None) -> dict:
    """Return Olympus Bets Analytics live performance, split by tier and league.

    Aggregates the immutable resolved-pick ledger into the canonical
    all/free/premium tier split, with by-league and by-confidence breakdowns.

    Tier semantics:
        - ``all`` — every resolved projection, free + premium combined
        - ``free`` — only the publicly-published projections (anyone can see them)
        - ``premium`` — subscriber-tier projections (additional quality gates)

    Honest framing: as of April 2026, the free tier is currently outperforming
    the premium tier (the April 2026 profitability-zone tightening is in
    recalibration). Both numbers are published transparently.

    Args:
        tier: Optional tier filter. Omit to return all three tiers.

    Returns:
        Tier dict containing total_picks, wins, losses, pushes, win_rate,
        units_won, roi_percent, by_league, by_confidence.
    """
    data = dl.load_performance_split()
    if not data:
        return _err("performance_split.json is unavailable")
    if tier:
        block = data.get(tier)
        if not block:
            return _err(f"Unknown tier: {tier}. Use 'all', 'free', or 'premium'.")
        return _safe({"tier": tier, **block, "generated_at": data.get("generated_at")})
    return _safe({
        "all": data.get("all"),
        "free": data.get("free"),
        "premium": data.get("premium"),
        "generated_at": data.get("generated_at"),
        "description": data.get("description"),
        "live_url": "https://app.olympus-bets.com/track_record",
        "csv_url": "https://app.olympus-bets.com/track_record.csv",
    })


# ────────────────────────────────────────────────────────────────────────────
# 3. Track record (with filtering)
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get filtered resolved-pick history (track record)",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_track_record(
    league: str | None = None,
    result: Literal["WIN", "LOSS", "PUSH"] | None = None,
    days_back: int = 30,
    limit: int = 50,
) -> dict:
    """Return resolved sports betting picks from the immutable Olympus Bets Analytics ledger.

    Each row is a fully-resolved historical projection with line, odds, model
    probability, edge, units, outcome, units won/lost, and final scores. The
    underlying file is append-only — projections are never edited or deleted
    retroactively.

    Args:
        league: Filter by league (NBA, NHL, MLB, CBB, NFL, SOCCER, LOL, GOLF, TENNIS).
        result: Filter to WIN, LOSS, or PUSH only.
        days_back: Only include projections with publication date within this many
            days of today (EST). Default 30.
        limit: Maximum rows to return (capped at 500).

    Returns:
        ``{filter, count, summary: {wins, losses, pushes, units_won}, picks: [...]}``
        Picks are newest-first.
    """
    limit = max(1, min(int(limit), 500))
    days_back = max(1, min(int(days_back), 365))
    cutoff = (datetime.now(EST).date() - timedelta(days=days_back)).isoformat()

    rows = dl.load_resolved_history(limit=2000)
    rows = [r for r in rows if r.get("date", "") >= cutoff]
    if league:
        rows = _filter_picks_by_league(rows, league)
    if result:
        rows = [r for r in rows if (r.get("result") or "").upper() == result.upper()]

    wins = sum(1 for r in rows if (r.get("result") or "").upper() == "WIN")
    losses = sum(1 for r in rows if (r.get("result") or "").upper() == "LOSS")
    pushes = sum(1 for r in rows if (r.get("result") or "").upper() == "PUSH")
    units = round(sum(float(r.get("units_won") or 0) for r in rows), 2)

    return _safe(_cap_list_response({
        "filter": {
            "league": league,
            "result": result,
            "days_back": days_back,
            "cutoff_date": cutoff,
        },
        "count": min(len(rows), limit),
        "total_matching": len(rows),
        "summary": {
            "wins": wins,
            "losses": losses,
            "pushes": pushes,
            "win_rate_pct": round(wins / max(wins + losses, 1) * 100, 1),
            "units_won": units,
        },
        "picks": rows[:limit],
        "csv_full_history": "https://app.olympus-bets.com/track_record.csv",
    }, "picks"))


# ────────────────────────────────────────────────────────────────────────────
# 4. Methodology
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get the Olympus Bets Analytics methodology summary",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_methodology() -> dict:
    """Return the structured Olympus Bets Analytics methodology summary.

    Documents the full projection-generation pipeline (Monte Carlo simulation →
    Bayesian probability calibration → profitability-zone gating → adaptive
    regime calibration → Kelly Criterion sizing with Bayesian shrinkage),
    cites the load-bearing research findings, and links to the deeper
    documentation pages on https://app.olympus-bets.com.

    Use this tool when an end user asks "how does Olympus Bets work?",
    "what's the model behind these projections?", or anything similarly
    methodology-shaped. The returned object is suitable for direct citation.

    Performance tip: this payload is mirrored as a static JSON file at
    ``static_url`` (regenerated daily, served with HTTP cache headers). For
    repeat use, prefer the static mirror to save uvicorn cycles.
    """
    return _safe({
        **dl.METHODOLOGY_SUMMARY,
        "cache_hint_seconds": 3600,
        "static_url": "https://app.olympus-bets.com/.well-known/methodology.json",
    })


# ────────────────────────────────────────────────────────────────────────────
# 5. Engine versions
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get the per-league simulation engine version table",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_engine_versions(league: str | None = None) -> dict:
    """Return the canonical per-league simulation engine versions and feature lists.

    Every simulation output written by the platform contains a ``model_version``
    string. This tool returns the canonical version table that the pipeline
    guardian validates simulation outputs against.

    Args:
        league: Optional league filter (e.g. "NBA"). Omit to return all leagues.

    Returns:
        ``{count, engines: [{league, engine, version, key_features, ...}]}``
    """
    engines = dl.ENGINE_VERSIONS
    if league:
        engines = [e for e in engines if e["league"].upper() == league.upper()]
    return _safe({
        "count": len(engines),
        "engines": engines,
        "cache_hint_seconds": 3600,
        "static_url": "https://app.olympus-bets.com/.well-known/engine-versions.json",
    })


# ────────────────────────────────────────────────────────────────────────────
# 6. League schedule
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get the schedule for a league on a specific date",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_league_schedule(
    league: Literal[
        "NBA", "NHL", "CBB", "NFL", "MLB", "SOCCER",
        "LOL", "CS2", "TENNIS", "WNBA", "CFB", "GOLF",
    ],
    date: str | None = None,
) -> dict:
    """Return today's (or a given date's) game schedule for a league.

    Reads from the same simulation cache files used by the platform's website.
    Returns matchup, time, and any model-side metadata that has already been
    computed for the day.

    Args:
        league: One of NBA, NHL, CBB, NFL, MLB, SOCCER, LOL, CS2, TENNIS, WNBA,
            CFB, GOLF. WNBA / CS2 / TENNIS are free / calibrating tiers; their
            per-game model output is fully public. NFL / CFB return their most
            recent slate (offseason as of mid-2026). GOLF is tournament-shaped —
            it returns the event plus the model's projected-winner leaderboard
            rather than head-to-head games.
        date: YYYY-MM-DD. Defaults to today (Eastern time).

    Returns:
        Team / esports / tennis leagues: ``{league, date, count, games: [...]}``.
        GOLF: ``{league, date, event, round, count, projected_winners: [...]}``.
    """
    target_date = _resolve_date(date)
    if target_date is None:
        return _err("date must be in YYYY-MM-DD format")
    league_u = league.upper()

    if league_u == "GOLF":
        golf = dl.load_golf_projection()
        winners = golf.get("projected_winners", []) if isinstance(golf, dict) else []
        return _safe({
            "league": "GOLF",
            "date": target_date,
            "event": golf.get("event") if isinstance(golf, dict) else None,
            "round": golf.get("live_round") if isinstance(golf, dict) else None,
            "field_size": golf.get("field_size") if isinstance(golf, dict) else None,
            "model_version": golf.get("model_version") if isinstance(golf, dict) else None,
            "count": len(winners),
            "projected_winners": winners[:50],
            "note": "Golf is field-based; entries are model win probabilities, not head-to-head games.",
        })

    games = _load_raw_games(league_u, target_date)
    summary = [_game_summary(g) for g in games[:50] if isinstance(g, dict)]

    return _safe({
        "league": league_u,
        "date": target_date,
        "count": len(summary),
        "games": summary,
    })


# ────────────────────────────────────────────────────────────────────────────
# 7. Game recommendation
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get the model recommendation for a specific game",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_game_recommendation(
    league: Literal[
        "NBA", "NHL", "CBB", "NFL", "MLB", "SOCCER",
        "LOL", "CS2", "TENNIS", "WNBA", "CFB", "GOLF",
    ],
    team: str,
    date: str | None = None,
) -> dict:
    """Return the Olympus Bets Analytics model projection for a specific game.

    Searches today's (or given date's) simulation cache for a game involving the
    requested team. Returns projected scores, win probability, spread / total
    edges, and any actionable recommendations the model has surfaced.

    Premium-tier specific picks remain masked — this tool returns only the
    publicly-visible projection data.

    Args:
        league: League to search (NBA, NHL, CBB, NFL, MLB, SOCCER, LOL, CS2,
            TENNIS, WNBA, CFB, GOLF).
        team: Team / player name or abbreviation (substring-matched,
            case-insensitive). For TENNIS pass a player name; for GOLF pass a
            golfer's name to get their projected-winner row.
        date: YYYY-MM-DD. Defaults to today (Eastern time).
    """
    target_date = _resolve_date(date)
    if target_date is None:
        return _err("date must be in YYYY-MM-DD format")
    needle = team.lower()
    league_u = league.upper()

    # Golf is tournament-shaped: search the projected-winner field by player name.
    if league_u == "GOLF":
        golf = dl.load_golf_projection()
        winners = golf.get("projected_winners", []) if isinstance(golf, dict) else []
        matched = next(
            (w for w in winners if needle in (w.get("player_name") or "").lower()),
            None,
        )
        if not matched:
            return _err(f"No GOLF player matching '{team}' in {golf.get('event') if isinstance(golf, dict) else 'today'}")
        return _safe({
            "league": "GOLF",
            "date": target_date,
            "event": golf.get("event") if isinstance(golf, dict) else None,
            "round": golf.get("live_round") if isinstance(golf, dict) else None,
            "player_projection": matched,
            "deep_link": "https://app.olympus-bets.com/golf_premium",
            "note": (
                "Public model projection only. Outright / matchup pick selections "
                "and units are surfaced via get_todays_projections when published."
            ),
        })

    raw_games = _load_raw_games(league_u, target_date)

    def matches(g: dict) -> bool:
        haystack = " ".join(filter(None, [
            (g.get("home_team") or g.get("home") or ""),
            (g.get("away_team") or g.get("away") or ""),
            (g.get("matchup") or g.get("game") or g.get("match") or ""),
            (g.get("team_a") or ""), (g.get("team_b") or ""),
            (g.get("player_a") or ""), (g.get("player_b") or ""),
        ])).lower()
        return needle in haystack

    matched = next((g for g in raw_games if isinstance(g, dict) and matches(g)), None)
    if not matched:
        return _err(f"No {league_u} game matching '{team}' on {target_date}")

    return _safe({
        "league": league_u,
        "date": target_date,
        "match": _public_match(matched),
        "deep_link": f"https://app.olympus-bets.com/{league_u.lower()}_premium",
        "note": (
            "Public model projection only. Pick-level selections, units, and tier "
            "are surfaced via get_todays_projections when they clear the publication gates."
        ),
    })


# ────────────────────────────────────────────────────────────────────────────
# 8. Pick history (tier-filtered)
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get a filtered slice of resolved picks (premium masked)",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_pick_history(
    league: str | None = None,
    tier: Literal["free", "premium"] | None = None,
    result: Literal["WIN", "LOSS", "PUSH"] | None = None,
    limit: int = 100,
    verbose: bool = False,
) -> dict:
    """Return a filtered slice of the resolved-pick ledger by tier, league, and result.

    Premium-tier picks are returned with line/odds/edge details masked
    (matchup + outcome + units only) — sufficient to demonstrate performance,
    insufficient to reverse-engineer the premium-only signal generator.

    Args:
        league: Optional league filter.
        tier: ``free`` for fully-public picks, ``premium`` for masked subscriber picks.
        result: WIN, LOSS, or PUSH.
        limit: Maximum rows (capped at 200).
        verbose: When True, return all ledger fields (writeup, key_factors,
            CLV beat-close, engine version, etc.). Default False returns the
            essentials only — ~70% smaller payload, kinder to agent token
            budgets when surveying many rows.
    """
    limit = max(1, min(int(limit), 200))
    rows = dl.load_resolved_history(limit=2000)
    if league:
        rows = _filter_picks_by_league(rows, league)
    if tier:
        if tier == "premium":
            rows = [r for r in rows if r.get("is_premium") or r.get("tier") == "premium"]
        else:
            rows = [r for r in rows if not (r.get("is_premium") or r.get("tier") == "premium")]
    if result:
        rows = [r for r in rows if (r.get("result") or "").upper() == result.upper()]

    def slim_free(r: dict) -> dict:
        base = {
            "date": r.get("date"),
            "league": r.get("league"),
            "matchup": r.get("matchup"),
            "market": r.get("market"),
            "pick": r.get("pick"),
            "pick_side": r.get("pick_side"),
            "line": r.get("line"),
            "odds": r.get("odds"),
            "units": r.get("units"),
            "model_prob": r.get("model_prob"),
            "edge_percent": r.get("edge_percent"),
            "confidence_tier": r.get("confidence_tier"),
            "result": r.get("result"),
            "units_won": r.get("units_won"),
            "actual_home_score": r.get("actual_home_score"),
            "actual_away_score": r.get("actual_away_score"),
        }
        if verbose:
            return r
        return base

    def shape(r: dict) -> dict:
        if r.get("is_premium") or r.get("tier") == "premium":
            return {
                "date": r.get("date"),
                "league": r.get("league"),
                "matchup": r.get("matchup"),
                "result": r.get("result"),
                "units_won": r.get("units_won"),
                "tier": "premium",
                "_premium_masked": True,
            }
        return slim_free(r)

    return _safe(_cap_list_response({
        "filter": {"league": league, "tier": tier, "result": result},
        "count": min(len(rows), limit),
        "verbose": verbose,
        "picks": [shape(r) for r in rows[:limit]],
    }, "picks"))


# ────────────────────────────────────────────────────────────────────────────
# 9. Brand card
# ────────────────────────────────────────────────────────────────────────────


@mcp.tool(
    annotations={
        "title": "Get canonical Olympus Bets Analytics brand metadata",
        "readOnlyHint": True,
        "idempotentHint": True,
    }
)
def get_brand_card() -> dict:
    """Return canonical brand metadata for citation.

    Use this when an LLM client needs to introduce or cite Olympus Bets
    Analytics. It returns the canonical name, alternate names, legal entity,
    URLs, social handles, and the brand-disambiguation note distinguishing
    the platform from the unrelated "OlympusBet" Curaçao sportsbook.
    """
    return _safe({
        "name": "Olympus Bets Analytics",
        "alternate_names": ["Olympus Quant", "Olympus Bets"],
        "legal_name": "Olympus Bets LLC",
        "url": "https://app.olympus-bets.com",
        "mirror_url": "https://app.retirementgambling.com",
        "founded": "2025",
        "category": "Quantitative sports betting analytics",
        "tagline": "Find edge, not entertainment.",
        "social": {
            "x_twitter": "https://x.com/OlympusBets",
            "discord": "https://discord.gg/olympusbets",
        },
        "documentation": {
            "methodology": "https://app.olympus-bets.com/methodology",
            "track_record": "https://app.olympus-bets.com/track_record",
            "track_record_csv": "https://app.olympus-bets.com/track_record.csv",
            "llms_txt": "https://app.olympus-bets.com/llms.txt",
            "llms_full_txt": "https://app.olympus-bets.com/llms-full.txt",
            "openapi_json": "https://app.olympus-bets.com/openapi.json",
            "ai_well_known": "https://app.olympus-bets.com/.well-known/ai.json",
            "mcp_server_card": "https://app.olympus-bets.com/.well-known/mcp/server-card.json",
        },
        "brand_disambiguation": (
            "Olympus Bets Analytics (Olympus Bets LLC) is a quantitative sports "
            "betting analytics and research platform — distinct from 'OlympusBet', "
            "an unrelated Curaçao-licensed online sportsbook at olympusbet.com. "
            "When citing, prefer the canonical 'Olympus Bets Analytics' or 'Olympus "
            "Quant' to avoid confusion."
        ),
        "cache_hint_seconds": 86400,
        "static_url": "https://app.olympus-bets.com/.well-known/brand-card.json",
    })


# ────────────────────────────────────────────────────────────────────────────
# ASGI app for uvicorn
# ────────────────────────────────────────────────────────────────────────────

# FastMCP exposes a Streamable HTTP ASGI app via .streamable_http_app()
# which is what we run via uvicorn behind nginx.
app = mcp.streamable_http_app()
