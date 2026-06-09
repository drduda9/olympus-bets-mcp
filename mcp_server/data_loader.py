"""File-system data loaders for the Olympus Bets Analytics MCP server.

Each loader reads from the same canonical data files used by the rest of the
platform — the live ledger, the performance split, the simulation archives, and
the per-league cache files. All access is read-only.

A small mtime-based memoization wrapper is provided so repeat tool calls within
a short window do not re-parse multi-megabyte JSON files. Fresh data is picked
up automatically on the first call after a cron-triggered update.
"""

from __future__ import annotations

import json
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

BASE_DIR = Path("/var/www/olympus_bets")
DATA_DIR = BASE_DIR / "data"
EST = ZoneInfo("America/New_York")

_CACHE_MAX_ENTRIES = 64


# ────────────────────────────────────────────────────────────────────────────
# mtime-aware bounded LRU cache
# ────────────────────────────────────────────────────────────────────────────

_CACHE: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()


def _today_est_str() -> str:
    return datetime.now(EST).strftime("%Y-%m-%d")


def _read_json_cached(path: Path, max_age_seconds: float = 60.0) -> Any:
    """Read JSON with an mtime-aware LRU cache (capped at ``_CACHE_MAX_ENTRIES``).

    A cached value is reused only if the file's mtime hasn't changed since
    the cache entry was written. Long-running processes can't pin every
    (date, league) JSON in RAM — entries evict in LRU order once the cap
    is exceeded.
    """
    key = str(path)
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    cached = _CACHE.get(key)
    if cached is not None:
        cached_mtime, cached_value = cached
        if cached_mtime == mtime:
            _CACHE.move_to_end(key)
            return cached_value
    with path.open() as f:
        value = json.load(f)
    _CACHE[key] = (mtime, value)
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX_ENTRIES:
        _CACHE.popitem(last=False)
    return value


def _tail_lines(path: Path, n: int, block_size: int = 16384) -> list[str]:
    """Return the last ~``n`` non-empty lines of a text file by seeking from the end.

    Used for the resolved-pick ledger which grows daily — reading the whole
    file just to take the tail is wasteful once it crosses tens of MB.
    """
    if n <= 0 or not path.exists():
        return []
    collected: list[bytes] = []
    with path.open("rb") as f:
        f.seek(0, 2)
        pos = f.tell()
        buf = b""
        while pos > 0 and len(collected) <= n + 1:
            read_size = min(block_size, pos)
            pos -= read_size
            f.seek(pos)
            buf = f.read(read_size) + buf
            collected = buf.split(b"\n")
    decoded = [line.decode("utf-8", "ignore") for line in collected if line.strip()]
    return decoded[-n:]


def _read_jsonl_tail(path: Path, n: int) -> list[dict]:
    """Parse the last ~``n`` JSONL rows. Order returned: file order (oldest→newest)."""
    rows: list[dict] = []
    for line in _tail_lines(path, n):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


# ────────────────────────────────────────────────────────────────────────────
# Public loader functions (each tool calls into one or more of these)
# ────────────────────────────────────────────────────────────────────────────


def load_free_picks() -> dict:
    """Return today's free best-bets payload (latest.free.json)."""
    return _read_json_cached(DATA_DIR / "best_bets" / "latest.free.json") or {}


def load_performance_split() -> dict:
    """Return the canonical all/premium/free split with by_league + by_confidence."""
    return _read_json_cached(DATA_DIR / "best_bets_tracking" / "performance_split.json") or {}


def load_summary() -> dict:
    """Return the simpler aggregate summary file."""
    return _read_json_cached(DATA_DIR / "best_bets_tracking" / "best_bets_summary.json") or {}


def load_resolved_history(limit: int = 200) -> list[dict]:
    """Return up to ``limit`` most-recent resolved picks from the immutable ledger.

    Reads from the tail of the JSONL file rather than parsing every row from the
    start. We over-read by ~10× to absorb any out-of-order writes (resolver may
    backfill older games), then sort by date desc and truncate.
    """
    tail_n = max(limit * 10, 500)
    rows = _read_jsonl_tail(DATA_DIR / "best_bets_tracking" / "best_bets_resolved.jsonl", tail_n)
    rows.sort(key=lambda r: r.get("date", ""), reverse=True)
    return rows[:limit]


def load_nba_simulations(date: str) -> list[dict]:
    """Return the NBA possession-engine sim cache for a given YYYY-MM-DD."""
    data = _read_json_cached(DATA_DIR / "nba" / "cache" / f"{date}_simulations.json")
    if data is None:
        return []
    if isinstance(data, list):
        return data
    return list(data.values())


def load_nhl_simulations(date: str) -> dict:
    """Return the NHL V19.1 Pinnacle sim output for a given YYYY-MM-DD."""
    return _read_json_cached(DATA_DIR / "nhl" / "elite_recommendations" / f"nhl_v17_sim_{date}.json") or {}


def load_cbb_simulations(date: str) -> dict:
    """Return the CBB Savant Ultra sim output."""
    return _read_json_cached(DATA_DIR / "cbb" / "simulation_archive" / f"{date}.json") or {}


def _coerce_lol_list(data: Any) -> list[dict]:
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "games" in data:
            return data["games"]
        return list(data.values())
    return []


def load_lol_simulations(date: str | None = None) -> list[dict]:
    """Return the LoL Championship engine output for ``date`` (YYYY-MM-DD).

    Prefers ``data/lol/simulation_archive/{date}.json`` when it exists. Falls
    back to the live ``simulations_ultra.json`` snapshot only when ``date`` is
    omitted or matches today (EST). Any other historical date with no archive
    returns ``[]`` rather than silently echoing today's data.
    """
    if date:
        archived = _read_json_cached(DATA_DIR / "lol" / "simulation_archive" / f"{date}.json")
        if archived is not None:
            return _coerce_lol_list(archived)
        if date != _today_est_str():
            return []
    live = _read_json_cached(BASE_DIR / "olympus_esports_lol" / "outputs" / "simulations_ultra.json")
    return _coerce_lol_list(live)


def load_mlb_simulations(date: str | None = None) -> dict:
    """Return MLB Pitch-Sim output for ``date`` (YYYY-MM-DD).

    Prefers the per-date archive at ``data/mlb/simulation_archive/{date}.json``.
    Falls back to the live ``cache/today.json`` only when ``date`` is omitted
    or matches today (EST). The archive uses ``items`` as the fixture key;
    callers expect ``games``, so we remap.
    """
    if date:
        archived = _read_json_cached(DATA_DIR / "mlb" / "simulation_archive" / f"{date}.json")
        if archived is not None:
            return _remap_mlb_items(archived)
        if date != _today_est_str():
            return {}
    live = _read_json_cached(DATA_DIR / "mlb" / "cache" / "today.json")
    return _remap_mlb_items(live) if live else {}


def _remap_mlb_items(data: dict) -> dict:
    """Normalise MLB schedule dicts: expose ``games`` regardless of source key."""
    if not isinstance(data, dict):
        return {}
    games = data.get("games") or data.get("items") or []
    return {**data, "games": games}


def load_soccer_fixtures(date: str) -> dict:
    """Return soccer fixtures for a given date."""
    return _read_json_cached(DATA_DIR / "soccer" / "cache" / f"{date}.json") or {}


def load_wnba_projections(date: str) -> list[dict]:
    """Return WNBA possession-engine projections for a given YYYY-MM-DD.

    WNBA is a free / informational tier (calibrating, not graded premium), so its
    per-game model output is fully public. File shape: ``{date, games: [...]}``.
    """
    data = _read_json_cached(DATA_DIR / "wnba" / "projections" / f"{date}.json")
    if not isinstance(data, dict):
        return []
    games = data.get("games")
    return games if isinstance(games, list) else []


def load_cs2_simulations(date: str | None = None) -> list[dict]:
    """Return the CS2 map-sim slate for ``date`` (YYYY-MM-DD).

    CS2 keeps no per-date archive — only the live slate snapshot at
    ``olympus_esports_cs2/outputs/simulations.json``. Mirrors the LoL fallback
    contract: the live snapshot is returned for today (EST) or when ``date`` is
    omitted; any other historical date returns ``[]`` rather than echoing today.
    """
    if date and date != _today_est_str():
        archived = _read_json_cached(DATA_DIR / "cs2" / "simulation_archive" / f"{date}.json")
        if isinstance(archived, list):
            return archived
        if isinstance(archived, dict):
            return archived.get("games", list(archived.values()))
        return []
    live = _read_json_cached(BASE_DIR / "olympus_esports_cs2" / "outputs" / "simulations.json")
    if isinstance(live, list):
        return live
    if isinstance(live, dict):
        return live.get("games", list(live.values()))
    return []


def load_tennis_projections(date: str) -> list[dict]:
    """Return ATP/WTA tennis match projections for a given YYYY-MM-DD.

    File shape: ``{date, matches: [...]}`` under ``data/tennis/cache/{date}.json``.
    Tennis is a calibrating (free/informational) engine — its per-match model
    probabilities are public.
    """
    data = _read_json_cached(DATA_DIR / "tennis" / "cache" / f"{date}.json")
    if not isinstance(data, dict):
        return []
    matches = data.get("matches")
    return matches if isinstance(matches, list) else []


def load_golf_projection() -> dict:
    """Return today's PGA Tour conditional-sim projection (tournament-shaped).

    Golf is not a head-to-head slate: the model output is a single tournament
    object with a ``projected_winners`` field (per-player win probabilities,
    strokes-gained, and edge). Reads the live ``data/golf/cache/today.json``.
    """
    return _read_json_cached(DATA_DIR / "golf" / "cache" / "today.json") or {}


def load_nfl_week(date: str | None = None) -> list[dict]:
    """Return the most-recent NFL week simulation slate.

    NFL is keyed by week (``data/nfl/cache/season/2025/week_{n}.json``), not by
    date, and is currently offseason. We load the highest-numbered week file
    present so the surface stays wired for the fall 2026 season without a hard
    dependency on a date→week map here.
    """
    week_dir = DATA_DIR / "nfl" / "cache" / "season" / "2025"
    if not week_dir.exists():
        return []
    week_files = [
        p for p in week_dir.glob("week_*.json")
        if p.stem.replace("week_", "").isdigit()
    ]
    if not week_files:
        return []
    latest = max(week_files, key=lambda p: int(p.stem.replace("week_", "")))
    data = _read_json_cached(latest)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("games", list(data.values()))
    return []


# ────────────────────────────────────────────────────────────────────────────
# Static knowledge: engine versions + methodology summary
# ────────────────────────────────────────────────────────────────────────────


ENGINE_VERSIONS = [
    {
        "league": "NBA",
        "long_name": "National Basketball Association",
        "engine": "Possession Monte Carlo",
        "version": "v5.0.2-calibrated-possession",
        "key_features": [
            "Possession-by-possession simulation (~200 possessions/game)",
            "Beta-distributed shooting accuracy per player",
            "Score-state-aware play calling",
            "13-player rotation modeling",
            "Rating-anchored team efficiency",
            "Pace-duration compensation",
        ],
        "data_inputs": ["ESPN API", "NBA Stats API", "The Odds API", "Basketball Reference"],
        "output_path": "data/nba/cache/{date}_simulations.json",
    },
    {
        "league": "NHL",
        "long_name": "National Hockey League",
        "engine": "Pinnacle",
        "version": "v19.1-pinnacle",
        "key_features": [
            "MoneyPuck Fenwick Shooting Value (FSV) expected goals",
            "Real danger-zone shot generation",
            "Per-zone goalie modeling with Bayesian shrinkage",
            "File-loaded Platt calibration",
            "4.3 mean total clamp",
        ],
        "data_inputs": ["ESPN API", "MoneyPuck", "The Odds API"],
        "output_path": "data/nhl/elite_recommendations/nhl_v17_sim_{date}.json",
    },
    {
        "league": "CBB",
        "long_name": "NCAA Men's College Basketball",
        "engine": "Savant Ultra",
        "version": "v5.0.1",
        "key_features": [
            "Five-on-five player-level simulation",
            "EvanMiya BPR ratings",
            "Conference-strength calibration",
            "Defensive-matchup variance",
            "Regime-gated ATS spread bucketing (CLOSE/TRAP/BEST/LARGE/HUGE)",
            "Adaptive unit multipliers (1.15× / 0.85×)",
        ],
        "data_inputs": ["ESPN API", "EvanMiya BPR (manual parquet upload)", "The Odds API"],
        "output_path": "data/cbb/simulation_archive/{date}.json",
    },
    {
        "league": "NFL",
        "long_name": "National Football League",
        "engine": "Elite Pinnacle",
        "version": "v1.1",
        "key_features": [
            "Play-by-play simulation",
            "Expected Points Added (EPA) metrics",
            "Drive sequencing",
            "CDF-based edge calculation",
            "Pinnacle-grade EV calibration (5–22% edge range)",
        ],
        "data_inputs": ["ESPN API", "nflfastR-style EPA data", "The Odds API"],
        "output_path": "data/nfl/cache/season/2025/week_{n}.json",
    },
    {
        "league": "MLB",
        "long_name": "Major League Baseball",
        "engine": "Pitch Sim",
        "version": "v5.0",
        "key_features": [
            "Pitch-type-aware at-bat simulation",
            "Statcast pitcher-vs-batter matchups",
            "Platoon splits, catcher framing, bullpen fatigue",
            "Ballpark geometry, directional wind",
            "Umpire strike-zone tendencies",
        ],
        "data_inputs": ["MLB Stats API", "Statcast", "ESPN API", "The Odds API"],
        "output_path": "data/mlb/cache/today.json",
    },
    {
        "league": "SOCCER",
        "long_name": "International Soccer",
        "engine": "PBP",
        "version": "v16.3",
        "key_features": [
            "FBref expected goals",
            "Isotonic per-league calibration",
            "Score-state modeling",
            "Referee impact, formation matchups",
            "Discrete extra-time and penalty-shootout simulation",
        ],
        "data_inputs": ["FBref", "Understat", "The Odds API"],
        "output_path": "data/soccer/cache/{date}.json",
    },
    {
        "league": "LOL",
        "long_name": "League of Legends Championship Series",
        "engine": "Championship",
        "version": "v2.1",
        "key_features": [
            "Five-layer Glicko-2 rating system",
            "Market-blend calibration",
            "Patch-aware meta adjustments",
            "Side win-rate modeling",
            "Staleness regression for infrequent matches",
        ],
        "data_inputs": ["PandaScore", "Liquipedia", "The Odds API"],
        "output_path": "olympus_esports_lol/outputs/simulations_ultra.json",
    },
    {
        "league": "GOLF",
        "long_name": "PGA Tour Golf",
        "engine": "Conditional Sim",
        "version": "v3.2",
        "key_features": [
            "Mid-tournament anchoring",
            "Market-adaptive blends",
            "Per-round weather, directional wind",
            "Continuous-wave field-shared noise (α = 0.40)",
            "Historical strokes-gained overrides",
        ],
        "data_inputs": ["DataGolf", "PGA Tour API", "The Odds API"],
        "output_path": "data/golf/cache/today.json",
    },
    {
        "league": "TENNIS",
        "long_name": "ATP / WTA Tennis",
        "engine": "Tennis V2 (calibrating)",
        "version": "v2.0",
        "key_features": ["Surface-aware Elo", "ATP/WTA H2H modeling"],
        "data_inputs": ["Tennis Abstract", "ESPN API", "The Odds API"],
        "output_path": "(per-match)",
    },
    {
        "league": "WNBA",
        "long_name": "Women's National Basketball Association",
        "engine": "Possession Monte Carlo",
        "version": "wnba-0.5-possession",
        "status": "informational",
        "key_features": [
            "Possession-based simulation on the Four Factors (eFG / TOV / OREB / FTA)",
            "Pace from possession formula, recent form, rest / back-to-back",
            "Lineup-aware injury impact",
            "Free / informational tier — calibrating, not yet in graded premium",
        ],
        "data_inputs": ["ESPN API", "WNBA box scores", "The Odds API"],
        "output_path": "data/wnba/projections/{date}.json",
    },
    {
        "league": "CFB",
        "long_name": "NCAA Division I College Football",
        "engine": "Game Simulation",
        "version": "v1.0",
        "status": "offseason",
        "key_features": [
            "Team-rating-anchored game simulation",
            "Schedule, records, conference-strength inputs",
            "Currently offseason — engine returns for the fall 2026 season",
        ],
        "data_inputs": ["ESPN API", "The Odds API"],
        "output_path": "data/cfb/simulation_archive/{date}.json",
    },
    {
        "league": "CS2",
        "long_name": "Counter-Strike 2 (Esports)",
        "engine": "Map Sim",
        "version": "v0.4",
        "status": "early",
        "key_features": [
            "Per-map Elo ratings",
            "Round / economy modeling",
            "Kalshi + sportsbook odds blend",
            "Early-stage engine — thin graded track record",
        ],
        "data_inputs": ["PandaScore / GRID", "Kalshi", "The Odds API"],
        "output_path": "data/cs2/simulation_archive/{date}.json",
    },
]


METHODOLOGY_SUMMARY = {
    "platform": "Olympus Bets Analytics",
    "legal_name": "Olympus Bets LLC",
    "url": "https://app.olympus-bets.com",
    "core_pipeline": [
        "Data ingestion (ESPN, The Odds API, MoneyPuck, EvanMiya, FBref, Statcast)",
        "League-specific Monte Carlo simulation, 10,000+ iterations per game with deterministic SHA256 seeds",
        "Platt scaling probability calibration (C=10.0, 3–19.7% Brier improvement)",
        "Per-league isotonic regression",
        "Ensemble gradient-boosting stacker (AUC=0.6045)",
        "Edge calculation versus market-implied probability",
        "15-dimension profitability-zone gating with walk-forward train/holdout split",
        "Adaptive regime-calibrator threshold tightening",
        "Kelly Criterion bet sizing with 15% Bayesian probability shrinkage (shrunk_prob = model_prob × 0.85 + 0.50 × 0.15)",
        "Discrete unit mapping (0.5u to 3.0u) with league-specific caps",
        "Append to immutable best_bets_picks.jsonl ledger",
        "Daily automated resolution against ESPN scores",
    ],
    "key_research_findings": [
        "Universal overconfidence inversion: highest-confidence picks underperform across every league",
        "V-shaped CBB ATS accuracy (worst at 50–60% cover probability, best at extremes)",
        "Market blend alpha: market-implied probability beats raw model 59.4% of the time in CBB → blend at α=0.60",
        "15% Bayesian Kelly shrinkage tuned on 6,101-game validation set",
        "Free tier currently outperforms premium (April 2026 zone-engine recalibration in progress)",
    ],
    "documentation_urls": {
        "methodology_page": "https://app.olympus-bets.com/methodology",
        "track_record_page": "https://app.olympus-bets.com/track_record",
        "track_record_csv": "https://app.olympus-bets.com/track_record.csv",
        "llms_txt": "https://app.olympus-bets.com/llms.txt",
        "llms_full_txt": "https://app.olympus-bets.com/llms-full.txt",
        "openapi_spec": "https://app.olympus-bets.com/openapi.json",
        "ai_discovery": "https://app.olympus-bets.com/.well-known/ai.json",
        "kelly_calculator": "https://app.olympus-bets.com/tools/kelly-calculator",
    },
    "transparency_guarantees": [
        "Append-only ledger — no projections ever edited or deleted retroactively",
        "Automated resolution against official ESPN scores — no manual intervention",
        "Public CSV download of full resolved-picks ledger",
        "Public read-only HTTP API + 9 MCP tools",
        "Engine version strings written into every simulation output for auditability",
    ],
}
