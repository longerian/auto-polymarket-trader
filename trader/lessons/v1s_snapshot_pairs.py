"""#457: V1S structured PIT snapshot × settled-outcome training pairs.

The domain distiller's historical feed was V2 research free text
(retired 2026-10-16, structurally starved since). This module builds
the replacement feed: for every V1S shadow sample whose saturated PIT
snapshot built successfully (``saturation_status == "ok"``) AND whose
market has since settled in trader.db, join

    envelope .staging snapshot payload (structured pre-match features)
      × market_resolutions.winning_outcome (settled result)

into one deterministic ``V1sFeatureCase`` — the structured
"snapshot feature differential → outcome" contrast the distiller
LLM layer generalizes from. Alpha provenance: satdata-lab B-arm
(saturated PIT) Brier 0.4935 vs A 0.5259, paired p≈0.003 — the
structured features carry real signal.

Read-only over runs/ + trader.db; failures degrade to "no case"
(fail-closed per sample, never raises through the caller).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from logging import getLogger
from pathlib import Path
from typing import Any

from trader.lessons.forecast_samples import TraderDbReadError

#: Envelope staging file naming (trader.replay.pipeline_hooks):
#: <key>.v2.envelope.<uuid>.attempt-<n>.json — first line is a
#: human preamble, the JSON object starts at the first "{".
_ENVELOPE_NAME = re.compile(
    r"^(?P<key>.+)\.v2\.envelope\.[0-9a-f]+\.attempt-\d+\.json$"
)


_LOGGER = getLogger(__name__)


@dataclass(frozen=True)
class V1sFeatureCase:
    """One structured (pre-match snapshot, settled outcome) pair."""

    market_id: str
    run_id: str
    fixture_id: str
    as_of: str
    snapshot_payload_hash: str
    #: Deterministic structured feature differential block (the
    #: numbers that enter the distiller prompt — never free text).
    features: dict[str, Any] = field(default_factory=dict)
    #: Settled outcome ("home"/"draw"/"away") from market_resolutions.
    outcome: str = ""


def _parse_envelope(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    start = raw.find("{")
    if start < 0:
        return None
    try:
        data = json.loads(raw[start:])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _feature_block(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic differential features from a saturated snapshot.

    Pure arithmetic over the payload; missing lanes degrade to None
    (honest unknown, never fabricated — same contract as the
    snapshot builder itself).
    """

    def _team(side: str) -> dict[str, Any]:
        block = payload.get(side) or {}
        recent = block.get("recent") or []
        wins = sum(1 for m in recent if m.get("result") == "W")
        draws = sum(1 for m in recent if m.get("result") == "D")
        gf = sum(int(m.get("goals_for") or 0) for m in recent)
        ga = sum(int(m.get("goals_against") or 0) for m in recent)
        standing = block.get("standing") or {}
        return {
            "elo": block.get("elo"),
            "recent_n": len(recent),
            "recent_wins": wins,
            "recent_draws": draws,
            "recent_gf": gf,
            "recent_ga": ga,
            "league_rank": standing.get("rank"),
            "league_points": standing.get("Pts"),
        }

    home = _team("home")
    away = _team("away")
    h2h = payload.get("h2h_last5") or []
    h2h_home_wins = sum(
        1
        for m in h2h
        if (m.get("home_team") == (payload.get("home") or {}).get("name")
        and m.get("goals_for", m.get("home_goals", 0)) > m.get("goals_against", m.get("away_goals", 0)))
        or (m.get("away_team") == (payload.get("home") or {}).get("name")
        and m.get("goals_for", m.get("away_goals", 0)) > m.get("goals_against", m.get("home_goals", 0)))
    ) if h2h else None
    return {
        "home": home,
        "away": away,
        "elo_gap": (
            home["elo"] - away["elo"]
            if home["elo"] is not None and away["elo"] is not None
            else None
        ),
        "form_points_gap": (
            (home["recent_wins"] * 3 + home["recent_draws"])
            - (away["recent_wins"] * 3 + away["recent_draws"])
            if home["recent_n"] and away["recent_n"]
            else None
        ),
        "rank_gap": (
            (away["league_rank"] - home["league_rank"])
            if home["league_rank"] is not None
            and away["league_rank"] is not None
            else None
        ),
        "h2h_n": len(h2h),
    }


def _resolved_outcomes(trader_db: str | Path) -> dict[str, str]:
    """market_id -> winning_outcome (read-only; raises on transient).

    V1S forecasts live in runs/<run>/v1s-samples.jsonl, NOT in
    trader.db research_runs — so the outcome join reads
    market_resolutions directly (the resolutions table is the
    single source of settled truth) instead of the V1/V1L
    settled-sample join.
    """
    import sqlite3

    conn = sqlite3.connect(
        f"file:{Path(trader_db).resolve()}?mode=ro", uri=True
    )
    try:
        rows = conn.execute(
            "SELECT market_id, winning_outcome FROM market_resolutions"
        ).fetchall()
    except sqlite3.Error as exc:
        raise TraderDbReadError(str(exc)) from exc
    finally:
        conn.close()
    return {
        str(mid): str(out)
        for mid, out in rows
        if out in ("home", "draw", "away")
    }


def load_v1s_feature_cases(
    runs_dir: str | Path,
    trader_db: str | Path,
    *,
    settled_by_market: dict[str, dict[str, Any]] | None = None,
    max_cases: int = 200,
) -> list[V1sFeatureCase]:
    """Join V1S ok-samples with settled outcomes (read-only, best effort).

    Any structural failure (missing dirs, corrupt jsonl) yields a
    short/empty list — the distiller feed is supplementary, never a
    hard dependency. ``TraderDbReadError`` from the settled lookup
    propagates so the caller can drop retryable (same contract as
    ``load_distill_cases``).
    """
    root = Path(runs_dir)
    if not root.is_dir():
        return []
    if settled_by_market is None:
        settled_by_market = _resolved_outcomes(trader_db)  # may raise

    cases: list[V1sFeatureCase] = []
    seen_markets: set[str] = set()
    jsonl_paths = sorted(root.glob("*/v1s-samples.jsonl"), reverse=True)
    for jsonl in jsonl_paths:
        run_id = jsonl.parent.name
        staging = jsonl.parent / "research-v1s-shadow" / ".staging"
        if not staging.is_dir():
            continue
        # candidate_key → newest envelope attempt (last attempt wins)
        envelopes: dict[str, Path] = {}
        for path in sorted(staging.iterdir()):
            m = _ENVELOPE_NAME.match(path.name)
            if m:
                envelopes[m.group("key")] = path
        try:
            lines = jsonl.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                sample = json.loads(line)
            except json.JSONDecodeError:
                continue
            if sample.get("schema") != "v1s_sample/1":
                continue
            if sample.get("saturation_status") != "ok":
                continue
            market_id = str(sample.get("market_id"))
            if not market_id or market_id in seen_markets:
                continue
            outcome = settled_by_market.get(market_id)
            if outcome is None:
                continue  # not settled yet — natural recovery later
            env_path = envelopes.get(str(sample.get("candidate_key")))
            if env_path is None:
                continue
            envelope = _parse_envelope(env_path)
            if envelope is None:
                continue
            # Issue #580 ②: pointer-mode envelopes carry
            # feature_snapshot_pointer instead of the inline payload.
            # Resolve it FAIL-CLOSED (missing/corrupt/size/sha mismatch
            # → skip the sample, never fabricate features); legacy
            # inline envelopes keep working unchanged.
            if envelope.get("feature_snapshot_pointer"):
                try:
                    from trader.snapshot_pointer import (
                        read_snapshot_file,
                    )

                    # PR #582 review P2-3: pointer paths must stay
                    # inside the run's own staging tree (fail-closed on
                    # out-of-bounds / symlinked targets).
                    payload = read_snapshot_file(
                        envelope["feature_snapshot_pointer"],
                        allowed_root=staging,
                    )
                except Exception as exc:  # noqa: BLE001 — fail-open skip
                    # PR #582 review P3-4: never silently drop — log
                    # why the sample was skipped.
                    _LOGGER.warning(
                        "v1s pointer resolution failed (fail-open skip) "
                        "market_id=%s envelope=%s: %s",
                        market_id,
                        env_path.name,
                        exc,
                    )
                    continue
            else:
                payload = envelope.get("feature_snapshot")
            refs = envelope.get("input_refs") or []
            ref = refs[0] if refs else {}
            if not isinstance(payload, dict) or not payload.get("fixture"):
                continue
            # review P2-a (#491): a missing payload_hash must skip the
            # sample (treat as snapshot-less) — never fall back to the
            # feature_snapshot_status string ("ok") as a pseudo-hash.
            payload_hash = ref.get("payload_hash")
            if not payload_hash:
                continue
            seen_markets.add(market_id)
            cases.append(
                V1sFeatureCase(
                    market_id=market_id,
                    run_id=run_id,
                    fixture_id=str(payload.get("fixture")),
                    as_of=str(payload.get("as_of") or ref.get("as_of") or ""),
                    snapshot_payload_hash=str(payload_hash),
                    features=_feature_block(payload),
                    outcome=outcome,
                )
            )
            if len(cases) >= max_cases:
                return cases
    return cases


__all__ = ["V1sFeatureCase", "load_v1s_feature_cases"]
