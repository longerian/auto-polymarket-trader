"""#302 PR-D2: 域内经验提炼器（hindsight attribution → domain_insight）。

Two-layer pipeline over the 21:00 复盘 case 归因产物 (the PRIMARY
input; ``data/hindsight-gaps/attributions/<market_id>.json``, schema
enforced by :func:`trader.delegation.validate_hindsight_attribution`):

1. **LLM distill layer** — one bounded specialist call per settled
   case. The LLM ONLY emits structured ``DomainInsightHypothesis``
   JSON (PR-D1 structure, ``extra=forbid``). It never writes the
   registry, never sees market prices (the prompt is assembled from
   attribution text + match-data corroboration only), and its raw
   output is untrusted.

2. **Deterministic validation layer** (fail-closed per item,
   fail-open for the run):

   - pydantic schema re-parse (``extra=forbid``);
   - ``domain_insight_contract_violation`` wordlists (scene /
     direction / league / source_reliability, statement
     market-blind via the #253 price vocabulary — the distiller
     side MAY see post-match results, but the lesson STATEMENT
     must stay market-blind);
   - evidence_chain integrity: for every market_id the pre/post
     ``claim_ref`` hashes are RECOMPUTED from the source artifacts
     (settled forecast-ledger provenance / attribution evidence)
     and must match verbatim; ``source_reliability`` must equal
     the deterministic strongest-source mapping of the
     attribution's ``post_match_source_type`` items;
   - evidence_chain ``market_id`` UNIQUENESS (P0, review
     5769882915): the same frozen item duplicated N times inflates
     the cohort n — duplicates are dropped
     (``evidence_chain_duplicate_market``), never counted;
   - registry entry is idempotent: same fingerprint + no new
    evidence markets → clean skip; new evidence markets → #269
    supersede chain (new generation lesson + ``lesson_superseded``
    event, evidence_chain merged append-only, cohort support
    recomputed via ``evaluate_scenario_cohort_gate``). Re-chaining
    requires REAL evidence growth (new markets); cohort drift on
    an existing chain is handled by the revalidation hook below,
    not by re-chaining.

Any per-item failure → ``journal_domain_insight_drop`` (append to
``logs/operation-failures.log``, never raises) + counted drop; the
run NEVER blocks the caller (fail-open, same contract as the
settlement-hook hindsight emission).

Inputs are strictly read-only: trader.db settled V1/V1L forecast
samples (``forecast_samples.settled_forecast_samples`` — research_runs
assessments carrying forecast_probabilities joined with
market_resolutions; canonical per-market row: earliest decision
lineage wins. #446 switched this domain from the retired V2
forecast-ledger, which stopped receiving new rows after the
2026-10-16 V2 retirement and structurally starved the distiller),
the attribution zone,
trader.db market league metadata (#374: plus the trader.db
``market_resolutions`` table — read-only, fail-closed — used to
split the settled-miss drop into ``not_settled`` vs
``resolved_but_no_forecast_sample`` so a resolved-but-never-
researched market
is never mislabeled as "waiting for settlement"), and
football-warehouse
``feature_observations`` corroboration (xG / HS / HST / standings /
Elo — quantitative data enters evidence as ``match_data`` side
evidence only; the judgement itself always comes from the
attribution text). No new data ingest, zero changes to the
injection / research-prompt paths (D2 output has no downstream
consumer yet — direct ON, no flag, no shadow).

``--audit`` mode: same pipeline, same reports/counters, ZERO
REGISTRY WRITES (P3-2, review: it is not a fully read-only dry
run — drops still journal to ``logs/operation-failures.log`` by
design, the observability contract of the fail-open path).

Budget/consumption (P2-2, review): the attribution zone is
DRAINED via a consumption watermark persisted next to the
registry (``domain-distill-state.json``). A case that reached a
terminal outcome (lesson created / chain continued / idempotent
skip / LLM ``reject``) is never re-spawned on later runs — it
neither occupies the per-run case budget nor burns a specialist
call. Transient failures (LLM call failed / unparseable /
schema-invalid output) stay unconsumed and retry next run.
Candidates are ordered newest-attribution-first so fresh
attributions are never starved by legacy files.

Revalidation (P2-4, review): SUPPORTED domain lessons are
re-adjudicated here (validate_all skips domain_insight by
design). At the top of every run, every stale/expired
non-superseded SUPPORTED domain lesson gets its scenario_cohort
gate RECOMPUTED from the current settled data: SUPPORTED →
``lesson_revalidated`` (fresh again), REFUTED → refuted;
unmappable/lost-data cohorts stay stale (never a guessed flip).
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from trader.lessons.forecast_samples import (
    LEGACY_RESOLVED_NO_SAMPLE_OUTCOME,
    TraderDbReadError,
    resolved_market_ids,
    settled_forecast_samples,
)
from trader.lessons.gate import evaluate_scenario_cohort_gate
from trader.lessons.spec import (
    DOMAIN_INSIGHT_LEAGUE_EXTENSIONS,
    DOMAIN_INSIGHT_N_MIN,
    WAREHOUSE_LEAGUES,
    DomainInsightHypothesis,
    DomainInsightLesson,
    EvidenceChainItem,
    domain_insight_fingerprint,
)
from trader.lessons.validators import (
    domain_insight_contract_violation,
    journal_domain_insight_drop,
    validate_domain_insight,
)

#: Report schema id (additive versioning; consumers fail-closed on
#: unknown ids — same pattern as retro_segments).
DISTILLER_REPORT_SCHEMA = "domain_insight_distiller/1"

#: Origin marker for lessons produced by this module (matches the
#: PR-D1 ``DomainInsightLesson.origin`` default).
DOMAIN_DISTILL_ORIGIN = "hindsight-attribution"

#: Deterministic lesson-id prefix + fingerprint slice.
_LESSON_ID_PREFIX = "didom"

#: Bounded per-run distill budget (the attribution zone is drained
#: a few cases per 21:40 cron run, mirroring the ≤3 hindsight bound).
DISTILL_MAX_CASES_PER_RUN = 6

#: Default specialist spawn timeout (seconds) for the LLM call.
DEFAULT_DISTILL_TIMEOUT_SECONDS = 240

#: ``post_match_source_type`` (#249 taxonomy) →
#: ``evidence_chain.source_reliability`` (#302 wordlist). Quant
#: providers are ALWAYS ``match_data`` side evidence; the judgement
#: itself comes from the attribution text (D2 设计 §3).
SOURCE_TYPE_TO_RELIABILITY: dict[str, str] = {
    "official_club": "official_match_report",
    "coach_presser": "official_match_report",
    "official_match_report": "official_match_report",
    "player_interview": "professional_media",
    "professional_media": "professional_media",
    "beat_reporter": "professional_media",
    "tactical_analysis": "professional_media",
    "match_data": "match_data",
}

#: Strongest-source ranking: official > professional media > data.
_RELIABILITY_RANK: dict[str, int] = {
    "official_match_report": 2,
    "professional_media": 1,
    "match_data": 0,
}

#: Deterministic per-market "judgement direction matched the actual
#: outcome" mapping for the scenario_cohort gate. Only
#: outcome-determinable directions map; anything else returns None
#: (the cohort gate then reports INCONCLUSIVE with
#: ``direction_not_outcome_mappable`` — never a guessed hit).
def _direction_hit(direction: str, actual_outcome: str) -> bool | None:
    if direction == "draw_risk_underestimated":
        return actual_outcome == "draw"
    if direction == "home_advantage_overrated":
        return actual_outcome != "home"
    if direction == "away_strength_underestimated":
        return actual_outcome == "away"
    return None


#: Directions whose hit is determinable from the settled outcome
#: alone (audit surface only).
OUTCOME_MAPPABLE_DIRECTIONS: frozenset[str] = frozenset(
    {
        "draw_risk_underestimated",
        "home_advantage_overrated",
        "away_strength_underestimated",
    }
)


@dataclass(frozen=True)
class DistillCase:
    """One joined (attribution ∩ settled-sample) input case."""

    market_id: str
    league: str
    attribution: dict[str, Any]
    settled_row: dict[str, Any]
    corroboration: tuple[dict[str, Any], ...] = ()
    pre_match_claim_ref: str = ""
    post_match_claim_ref: str = ""
    source_reliability: str = ""


#: #446: drop-reason taxonomy for the settled check. The distiller's
#: settled 口径 is now "has a settled forecast sample in trader.db
#: (research_runs ∩ market_resolutions, the V1/V1L domain)". V2 was
#: retired 2026-10-16 (#415/#418) — keep the legacy constant as an
#: alias for watermark/report compatibility; the live reason is
#: ``resolved_but_no_forecast_sample``.
NOT_SETTLED = "not_settled"
RESOLVED_NO_FORECAST_SAMPLE = "resolved_but_no_forecast_sample"
#: #374 legacy spelling — new code never emits it, but historical
#: watermark entries and reports may carry it.
RESOLVED_NO_V2_SAMPLE = "resolved_but_no_v2_sample"

#: #373/#374/#446 interface: drop reasons that are PERMANENT for the
#: attribution zone — the market can never become a candidate later,
#: so the #373 consumption-watermark absorption judges terminality
#: by membership in this set (single shared point).
PERMANENT_DROP_REASONS = frozenset(
    {
        RESOLVED_NO_FORECAST_SAMPLE,
        RESOLVED_NO_V2_SAMPLE,
        "league_outside_domain_or_unavailable",
    }
)

#: #374: report 文案 — human-readable explanations so run reports
#: don't mislead readers into thinking a resolved market is waiting
#: for Polymarket to settle.
DROP_REASON_LABELS = {
    NOT_SETTLED: (
        "no settled forecast sample AND no trader.db market_resolution "
        "— the market is genuinely unresolved"
    ),
    RESOLVED_NO_FORECAST_SAMPLE: (
        "market IS resolved in trader.db (market_resolutions) but has "
        "no usable research_runs forecast (no assessment with full "
        "forecast_probabilities) — not waiting on Polymarket"
    ),
    RESOLVED_NO_V2_SAMPLE: (
        "[legacy #374 spelling] market resolved upstream but never "
        "entered the retired V2 pipeline; superseded by "
        "resolved_but_no_forecast_sample"
    ),
}


@dataclass
class DistillReport:
    """Accumulated run report (audit surface; also the --audit output)."""

    schema: str = DISTILLER_REPORT_SCHEMA
    dry_run: bool = False
    attribution_files: int = 0
    candidates: int = 0
    llm_proposals: int = 0
    created: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    superseded: dict[str, str] = field(default_factory=dict)
    drop_reasons: Counter[str] = field(default_factory=Counter)
    drops: list[dict[str, str]] = field(default_factory=list)
    wordlist_hits: int = 0
    market_blind_violations: int = 0
    #: P2-2 (review): attribution market_ids drained by the
    #: consumption watermark this run (terminal outcomes only).
    consumed: list[str] = field(default_factory=list)
    #: P2-4 (review): SUPPORTED domain lessons re-adjudicated
    #: (revalidated or refuted) by the run's revalidation hook.
    revalidated: list[str] = field(default_factory=list)
    reason: str | None = None

    def drop(self, market_id: str, reason: str) -> None:
        self.drop_reasons[reason] += 1
        self.drops.append({"market_id": market_id, "reason": reason})
        journal_domain_insight_drop(
            {"event": "domain_insight_drop", "market_id": market_id,
             "reason": reason}
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "dry_run": self.dry_run,
            "attribution_files": self.attribution_files,
            "candidates": self.candidates,
            "llm_proposals": self.llm_proposals,
            "created": list(self.created),
            "skipped": list(self.skipped),
            "superseded": dict(self.superseded),
            "drop_reasons": dict(self.drop_reasons),
            "drops": list(self.drops),
            "drop_reason_notes": {
                reason: DROP_REASON_LABELS[reason]
                for reason in self.drop_reasons
                if reason in DROP_REASON_LABELS
            },
            "audit": {
                "wordlist_hits": self.wordlist_hits,
                "market_blind_violations": self.market_blind_violations,
            },
            "consumed": list(self.consumed),
            "revalidated": list(self.revalidated),
            "reason": self.reason,
        }


# -- deterministic claim refs -------------------------------------------------


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_pre_match_claim_ref(settled_row: dict[str, Any]) -> str:
    """Deterministic pre-match claim hash reference.

    Hashed over the settled forecast row's research provenance
    (dispatch/prompt/code identity — the canonical pre-match research
    reference) + market/decision identity. Since #446 the settled row
    comes from trader.db (research_runs provenance: research_run_id /
    assessment_sha256), so the hash source is trader.db, not
    ledgers.db; both the registration and the validation side derive
    it from the same ``DistillCase`` payload (``claim_ref 可解斘2``).
    """
    prov = settled_row.get("provenance")
    if not isinstance(prov, dict):
        prov = {}
    payload = {
        "market_id": str(settled_row["market_id"]),
        "decision_ts": str(settled_row["decision_ts"]),
        "research": {
            key: prov.get(key)
            for key in (
                "dispatch_id",
                "prompt_hash",
                "code_revision",
                "research_schema_version",
                # #446: V1/V1L trader.db provenance shape
                "research_run_id",
                "assessment_sha256",
            )
        },
    }
    return "sha256:" + sha256(_canonical(payload).encode()).hexdigest()


def compute_post_match_claim_ref(attribution: dict[str, Any]) -> str:
    """Deterministic post-match claim hash reference.

    Hashed over the attribution's ``post_match_evidence`` claims
    (claim text + source type + url + published_at) — recomputable
    from the promoted attribution artifact alone.
    """
    evidence = attribution.get("post_match_evidence") or []
    payload = {
        "market_id": str(attribution["market_id"]),
        "attribution_class": attribution.get("attribution_class"),
        "evidence": [
            {
                "claim": item.get("post_match_claim"),
                "source_type": item.get("post_match_source_type"),
                "source_url": item.get("post_match_source_url"),
                "published_at": item.get("post_match_published_at"),
            }
            for item in evidence
        ],
    }
    return "sha256:" + sha256(_canonical(payload).encode()).hexdigest()


def expected_source_reliability(attribution: dict[str, Any]) -> str:
    """Strongest deterministic reliability over the evidence items."""
    best = "match_data"
    for item in attribution.get("post_match_evidence") or []:
        mapped = SOURCE_TYPE_TO_RELIABILITY.get(
            str(item.get("post_match_source_type"))
        )
        if mapped and _RELIABILITY_RANK[mapped] > _RELIABILITY_RANK[best]:
            best = mapped
    return best


# -- input loading (read-only) ------------------------------------------------


def _settled_canonical_by_market(
    trader_db: str | Path | None,
) -> dict[str, dict[str, Any]]:
    """Settled forecast samples keyed by market_id, canonical 口径.

    #446: the sample domain switched from the retired V2
    forecast-ledger to the live V1/V1L face in trader.db
    (``forecast_samples.settled_forecast_samples`` — research_runs
    assessments carrying full forecast_probabilities joined with
    market_resolutions). Same canonical rules as before:

    - settled = outcome / selected_outcome / brier_score all present;
    - one row per market: the EARLIEST decision lineage wins (a
      market re-forecast later is a regeneration, not a second
      sample);
    - an unreadable/absent db yields an EMPTY dict (fail-closed:
      never a guessed sample) — transient sqlite errors raise
      ``TraderDbReadError`` so the caller can drop retryable.
    """
    if trader_db is None or not Path(trader_db).exists():
        return {}
    samples = settled_forecast_samples(trader_db)
    by_market: dict[str, dict[str, Any]] = {}
    for row in samples:
        if not (
            row.get("outcome") is not None
            and row.get("selected_outcome") is not None
            and row.get("brier_score") is not None
        ):
            continue
        market_id = str(row["market_id"])
        current = by_market.get(market_id)
        if current is None or str(row["decision_ts"]) < str(
            current["decision_ts"]
        ):
            by_market[market_id] = row
    return by_market


def _market_league(trader_db: str | Path, market_id: str) -> str | None:
    """Read-only market → warehouse-canonical league (or None).

    Raises ``TraderDbReadError`` on transient sqlite failures (busy /
    locked / I/O error) so callers can drop with a RETRYABLE reason
    instead of mistaking a transient outage for a permanent
    league-outside-domain verdict (#376 review R1, P1-1).
    A market row that exists but is genuinely outside the domain (or
    simply missing) still returns ``None`` — that is the deterministic
    permanent case.
    """
    from trader.lessons.league_mapping import canonical_league

    conn = None
    try:
        import sqlite3

        conn = sqlite3.connect(f"file:{Path(trader_db).resolve()}?mode=ro", uri=True)
        row = conn.execute(
            "SELECT league FROM markets WHERE market_id = ?", (market_id,)
        ).fetchone()
    except sqlite3.Error as exc:
        raise TraderDbReadError(str(exc)) from exc
    finally:
        if conn is not None:
            conn.close()
    if row is None or row[0] is None:
        return None
    league = canonical_league(str(row[0]))
    if league not in (WAREHOUSE_LEAGUES | DOMAIN_INSIGHT_LEAGUE_EXTENSIONS):
        return None
    return league


def _match_data_corroboration(
    football_db: str | Path | None, market_id: str
) -> tuple[dict[str, Any], ...]:
    """Best-effort fixture-level quantitative side evidence.

    Quantitative feature observations (Understat xG, football-data
    HS/HST, standings, Elo) are SIDE evidence only: they enter the
    LLM prompt as ``match_data`` corroboration and never found a
    judgement on their own. Any warehouse/lookup failure → empty
    tuple (fail-open; the attribution text remains the primary
    input).
    """
    if football_db is None:
        return ()
    try:
        import sqlite3

        from trader.football.warehouse import FootballWarehouse

        conn = sqlite3.connect(
            f"file:{Path(football_db).resolve()}?mode=ro", uri=True
        )
        conn.execute("PRAGMA query_only=ON")
        warehouse = FootballWarehouse(conn)
    except Exception:  # noqa: BLE001 — side evidence is optional
        return ()
    try:
        fixture_id = warehouse.resolve_fixture("polymarket", market_id)
        if fixture_id is None:
            return ()
        rows = warehouse.conn.execute(
            """
            SELECT feature_key, provider, observed_at, value_json
            FROM feature_observations
            WHERE entity_type = 'fixture' AND entity_id = ?
            ORDER BY observed_at DESC, id DESC
            """,
            (fixture_id,),
        ).fetchall()
        seen: set[str] = set()
        out: list[dict[str, Any]] = []
        for feature_key, provider, observed_at, value_json in rows:
            if feature_key in seen:
                continue  # latest observation per key only
            seen.add(feature_key)
            out.append(
                {
                    "feature_key": feature_key,
                    "provider": provider,
                    "observed_at": observed_at,
                    "value": value_json,
                }
            )
        return tuple(out)
    except Exception:  # noqa: BLE001 — side evidence is optional
        return ()
    finally:
        try:
            warehouse.conn.close()
        except Exception:  # noqa: BLE001
            pass


def default_attributions_dir() -> Path:
    from trader.ledgers import DEFAULT_LEDGERS_PATH

    return (
        DEFAULT_LEDGERS_PATH.parent.parent
        / "hindsight-gaps"
        / "attributions"
    )


def default_trader_db() -> Path:
    """P2-1 (review): the trader.db league-metadata default.

    Resolves through the canonical #119 path machinery
    (``AUTO_POLYMARKET_DB_PATH`` override → ``data/trader.db``) so
    the CLI no longer silently drops every case when ``--trader-db``
    is omitted. If the resolved file does not exist the loader
    drops with the explicit ``trader_db_unavailable`` reason
    instead of the misleading league-domain message.
    """
    from trader.dbpaths import resolve_db_path

    return resolve_db_path()


#: P2-2 (review): consumption watermark file, persisted INSIDE the
#: registry root (registry-adjacent state, never in the read-only
#: attribution zone). Maps market_id → terminal outcome record.
DISTILL_STATE_FILE = "domain-distill-state.json"



#: #373: transient-vs-terminal semantics live on the shared
#: ``PERMANENT_DROP_REASONS`` constant defined above (single shared
#: point; #375 landed it upstream). Transient drops (true
#: ``not_settled`` awaiting resolution, ``trader_db_required`` /
#: ``trader_db_unavailable`` environment gaps, and
#: ``trader_db_read_error`` sqlite busy/IO outages) stay retryable.
_PERMANENT_DROP_PREFIXES: tuple[str, ...] = ("attribution_invalid:",)


def is_permanent_drop_reason(reason: str) -> bool:
    """#373: is this drop reason a deterministic terminal state?

    ``attribution_invalid:*`` failures come from schema validation
    of an immutable on-disk artifact — deterministic by
    construction, hence permanent. Unknown reasons default to
    transient (fail-open: better one redundant nightly retry than
    silently absorbing a recoverable case).
    """
    return (
        reason in PERMANENT_DROP_REASONS
        or reason.startswith(_PERMANENT_DROP_PREFIXES)
    )


def _load_consumed_state(
    registry_root: str | Path,
) -> dict[str, dict[str, Any]]:
    path = Path(registry_root) / DISTILL_STATE_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    consumed = data.get("consumed") if isinstance(data, dict) else None
    return consumed if isinstance(consumed, dict) else {}


def _save_consumed_state(
    registry_root: str | Path, consumed: dict[str, dict[str, Any]]
) -> None:
    path = Path(registry_root) / DISTILL_STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(
            {"version": 1, "consumed": consumed},
            sort_keys=True, ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def load_distill_cases(
    ledgers_db: str | Path,
    *,
    attributions_dir: str | Path | None = None,
    trader_db: str | Path | None = None,
    football_db: str | Path | None = None,
    max_cases: int = DISTILL_MAX_CASES_PER_RUN,
    skip_market_ids: frozenset[str] | None = None,
) -> tuple[list[DistillCase], DistillReport]:
    """Join attribution artifacts with settled samples (read-only).

    Note (#446): ``ledgers_db`` is DEPRECATED and ignored — the
    sample domain moved from the V2 forecast-ledger to trader.db
    (research_runs × market_resolutions). The parameter stays in
    the signature for CLI / cleanup-script compatibility; remove
    it at the next breaking-cleanup pass.

    ``skip_market_ids`` (P2-2): consumption-watermark drainage —
    terminal-outcome markets never re-enter the candidate pool nor
    the per-run budget. Candidates are ordered newest attribution
    file first so legacy files cannot starve fresh ones.
    """
    from trader.delegation import validate_hindsight_attribution

    report = DistillReport()
    adir = Path(attributions_dir) if attributions_dir else default_attributions_dir()
    # #446: sample domain = trader.db research_runs ×
    # market_resolutions (V1/V1L forecast face). trader.db is now a
    # hard prerequisite for the settled check itself — load it once
    # (read-only, fail-closed) instead of the retired V2 ledger.
    settled: dict[str, dict[str, Any]] = {}
    resolved_ids: set[str] = set()
    db_read_failed = False
    if trader_db is not None and Path(trader_db).exists():
        try:
            settled = _settled_canonical_by_market(trader_db)
            resolved_ids = resolved_market_ids(trader_db)
        except TraderDbReadError:
            # transient sqlite outage — every candidate drops with
            # the RETRYABLE reason (never a guessed no-sample)
            db_read_failed = True
    paths = list(adir.glob("*.json")) if adir.exists() else []
    paths.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    skip = skip_market_ids or frozenset()
    report.attribution_files = len(paths)
    cases: list[DistillCase] = []
    for path in paths:
        market_id = path.stem
        if market_id in skip:
            report.consumed.append(market_id)
            continue
        try:
            attribution = validate_hindsight_attribution(path, market_id)
        except Exception as exc:  # noqa: BLE001 — per-file fail-open
            report.drop(market_id, f"attribution_invalid:{type(exc).__name__}")
            continue
        # #446: the settled check now reads trader.db itself, so the
        # explicit env-gap reasons fire before it (per-candidate).
        if trader_db is None:
            report.drop(market_id, "trader_db_required")
            continue
        if not Path(trader_db).exists():
            report.drop(market_id, "trader_db_unavailable")
            continue
        if db_read_failed:
            # transient sqlite outage — retryable, never absorbed
            report.drop(market_id, "trader_db_read_error")
            continue
        row = settled.get(market_id)
        if row is None:
            # #374/#446: split the settled miss by trader.db evidence
            # — resolved upstream (no usable forecast sample) vs
            # genuinely unresolved.
            report.drop(
                market_id,
                RESOLVED_NO_FORECAST_SAMPLE
                if market_id in resolved_ids
                else NOT_SETTLED,
            )
            continue
        try:
            league = (
                _market_league(trader_db, market_id) if trader_db else None
            )
        except TraderDbReadError:
            # P1-1 (#376 review): sqlite busy/IO/locked is TRANSIENT —
            # must stay retryable, never absorbed into the permanent
            # watermark via a league drop.
            report.drop(market_id, "trader_db_read_error")
            continue
        if league is None:
            report.drop(market_id, "league_outside_domain_or_unavailable")
            continue
        cases.append(
            DistillCase(
                market_id=market_id,
                league=league,
                attribution=attribution,
                settled_row=row,
                corroboration=_match_data_corroboration(
                    football_db, market_id
                ),
                pre_match_claim_ref=compute_pre_match_claim_ref(row),
                post_match_claim_ref=compute_post_match_claim_ref(attribution),
                source_reliability=expected_source_reliability(attribution),
            )
        )
        if len(cases) >= max_cases:
            break
    report.candidates = len(cases)
    return cases, report


# -- #457: V1S structured snapshot-differential feed --------------------------


#: #457: origin marker for lessons whose candidate came from the
#: V1S structured snapshot × settled-outcome feed (kept distinct
#: from the attribution origin so lineage auditing can tell the two
#: candidate streams apart; the lesson spec's origin field carries
#: it through).
V1S_SNAPSHOT_ORIGIN = "v1s-snapshot-differential"


def _v1s_case_prompt(case: "DistillCase") -> str:
    """Market-blind prompt for one structured V1S feature pair.

    The prompt carries ONLY the deterministic feature differential
    block (numbers computed by
    :mod:`trader.lessons.v1s_snapshot_pairs`) plus the settled
    outcome — no prices, no quotes, no research free text. The LLM
    generalizes a structured pattern→outcome regularity; everything
    else (wordlists, evidence integrity, market-blind statement)
    follows the same frozen contract as the attribution path.
    """
    feats = case.attribution["features"]  # structured block rides here
    outcome = case.attribution["outcome"]
    lines = [
        "You are distilling ONE settled football match into a "
        "domain-insight lesson hypothesis, from STRUCTURED "
        "point-in-time snapshot features only (no narrative).",
        "",
        "Pre-match structured features (point-in-time, kickoff-24h "
        "snapshot; positive elo_gap/form_gap favours the HOME side):",
        f"{json.dumps(feats, sort_keys=True, ensure_ascii=False)}",
        "",
        "Settled outcome (ground truth): " + outcome,
        "",
        "Task: identify a GENERALIZABLE structured regularity — for "
        "example: a large elo_gap combined with a much worse defence "
        "may mean the favourite is systematically overrated. If the "
        "numbers carry no generalizable pattern, reject.",
        "",
        "Frozen evidence-chain item for this market (copy VERBATIM, "
        "do not invent or modify):",
        f"market_id: {case.market_id}",
        f"pre_match_claim_ref: {case.pre_match_claim_ref}",
        f"post_match_claim_ref: {case.post_match_claim_ref}",
        f"source_reliability: {case.source_reliability}",
        "",
        "Output STRICTLY one JSON object (no prose, no markdown "
        "fences) shaped as:",
        "{",
        '  "scenario": {',
        f'    "league": "{case.league}",',
        '    "scene": "<one of: rotation_heavy_week, unchanged_xi_streak, '
        'derby, european_fixture_congestion, relegation_pressure, '
        'manager_change, squad_injury_crisis>",',
        '    "team_profile": "<optional short profile slug or null>",',
        '    "participants": ["<home>", "<away>"]',
        "  },",
        '  "judgement": {',
        '    "direction": "<one of the 18 frozen directions, e.g. '
        'draw_risk_underestimated, home_advantage_overrated, '
        'away_strength_underestimated>",',
        '    "statement": "<one-sentence market-blind statement: NO '
        'prices, odds, quotes, spreads, bookmakers, implied '
        'probabilities — describe the football/domain regularity '
        'only>",',
        '    "confidence_basis": "<e.g. structured_feature_gap>"',
        "  },",
        '  "evidence_chain": [',
        "    {"
        f'"market_id": "{case.market_id}", '
        f'"pre_match_claim_ref": "{case.pre_match_claim_ref}", '
        f'"post_match_claim_ref": "{case.post_match_claim_ref}", '
        f'"source_reliability": "{case.source_reliability}"'
        "}",
        "  ],",
        '  "validation": {"method": "scenario_cohort", '
        f'"n_min": {DOMAIN_INSIGHT_N_MIN}, '
        '"revalidate_every_days": 180}',
        "}",
        "",
        "Rules:",
        '- If the structured features carry no generalizable domain '
        'pattern, output {"reject": "no_generalizable_pattern"}.',
        "- The statement must describe the football regularity, "
        "never market prices.",
        "- scene/direction MUST come from the wordlists above; "
        "anything else is dropped.",
    ]
    return "\n".join(lines) + "\n"


def _v1s_feature_cases_to_distill(
    cases: list[Any],
    *,
    league_of: Callable[[str], str | None],
    budget: int,
    skip_market_ids: frozenset[str],
) -> list[DistillCase]:
    """V1sFeatureCase → DistillCase (deterministic hashes, fail-open)."""
    out: list[DistillCase] = []
    for fc in cases:
        if budget <= 0:
            break
        market_id = fc.market_id
        if market_id in skip_market_ids:
            continue
        league = league_of(market_id)
        if league is None:
            continue
        pre = {
            "market_id": market_id,
            "source": "v1s_snapshot",
            "fixture_id": fc.fixture_id,
            "as_of": fc.as_of,
            "snapshot_payload_hash": fc.snapshot_payload_hash,
        }
        post = {
            "market_id": market_id,
            "source": "market_resolution",
            "outcome": fc.outcome,
        }
        out.append(
            DistillCase(
                market_id=market_id,
                league=league,
                attribution={
                    "attribution_class": "v1s_structured_contrast",
                    "features": fc.features,
                    "outcome": fc.outcome,
                    "origin": V1S_SNAPSHOT_ORIGIN,
                },
                settled_row={},
                corroboration=(),
                pre_match_claim_ref=(
                    "sha256:"
                    + sha256(_canonical(pre).encode()).hexdigest()
                ),
                post_match_claim_ref=(
                    "sha256:"
                    + sha256(_canonical(post).encode()).hexdigest()
                ),
                source_reliability="match_data",
            )
        )
        budget -= 1
    return out


# -- LLM layer ----------------------------------------------------------------


def build_distill_prompt(case: DistillCase) -> str:
    """Assemble the market-blind distill prompt for one case.

    The prompt carries attribution text + match-data corroboration
    ONLY (no prices, no quotes) and the deterministic evidence
    fields the LLM must copy verbatim into its evidence_chain.
    """
    evidence_lines = "\n".join(
        f"- {item.get('post_match_claim')} "
        f"[{item.get('post_match_source_type')}] "
        f"({item.get('post_match_source_name')}, "
        f"{item.get('post_match_published_at')})"
        for item in case.attribution.get("post_match_evidence") or []
    )
    corroboration = "\n".join(
        f"- {obs['feature_key']} ({obs['provider']}): {obs['value']}"
        for obs in case.corroboration
    ) or "(none)"
    lines = [
        "You are distilling ONE settled football-market case into a "
        "domain-insight lesson hypothesis.",
        "",
        "Match facts (match-data side evidence only, judgement comes "
        "from the attribution text):",
        corroboration,
        "",
        "Post-match attribution (the PRIMARY input — the judgement "
        "must be grounded in these claims):",
        f"attribution_class: {case.attribution.get('attribution_class')}",
        evidence_lines,
        "",
        "Frozen evidence-chain item for this market (copy VERBATIM, "
        "do not invent or modify):",
        f"market_id: {case.market_id}",
        f"pre_match_claim_ref: {case.pre_match_claim_ref}",
        f"post_match_claim_ref: {case.post_match_claim_ref}",
        f"source_reliability: {case.source_reliability}",
        "",
        "Output STRICTLY one JSON object (no prose, no markdown "
        "fences) shaped as:",
        "{",
        '  "scenario": {',
        f'    "league": "{case.league}",',
        '    "scene": "<one of: rotation_heavy_week, unchanged_xi_streak, '
        'derby, european_fixture_congestion, relegation_pressure, '
        'manager_change, squad_injury_crisis>",',
        '    "team_profile": "<optional short profile slug or null>",',
        '    "participants": ["<home>", "<away>"]',
        "  },",
        '  "judgement": {',
        '    "direction": "<one of the 18 frozen directions, e.g. '
        'draw_risk_underestimated, rotation_impact_underestimated, '
        'tactical_mismatch_decisive>",',
        '    "statement": "<one-sentence market-blind statement: NO '
        'prices, odds, quotes, spreads, bookmakers, implied '
        'probabilities — describe the football/domain regularity '
        'only>",',
        '    "confidence_basis": "<e.g. fine_margins>"',
        "  },",
        '  "evidence_chain": [',
        "    {"
        f'"market_id": "{case.market_id}", '
        f'"pre_match_claim_ref": "{case.pre_match_claim_ref}", '
        f'"post_match_claim_ref": "{case.post_match_claim_ref}", '
        f'"source_reliability": "{case.source_reliability}"'
        "}",
        "  ],",
        '  "validation": {"method": "scenario_cohort", '
        f'"n_min": {DOMAIN_INSIGHT_N_MIN}, '
        '"revalidate_every_days": 180 if team_profile is null '
        'else 90}',
        "}",
        "",
        "Rules:",
        '- If the case carries no generalizable domain pattern, '
        'output {"reject": "no_generalizable_pattern"}.',
        "- The statement must describe the football regularity, "
        "never market prices.",
        "- scene/direction MUST come from the wordlists above; "
        "anything else is dropped.",
    ]
    return "\n".join(lines) + "\n"


def _extract_json_block(raw: str) -> str:
    """Best-effort extraction of the first JSON object from raw text."""
    text = (raw or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        return fence.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no_json_object_in_llm_output")
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    raise ValueError("unbalanced_json_in_llm_output")


def default_distill_call(
    prompt: str,
    *,
    timeout_seconds: int = DEFAULT_DISTILL_TIMEOUT_SECONDS,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> str:
    """Default LLM call: one-shot OpenClaw specialist spawn (k3 pattern).

    Mirrors ``k3_dispatch.spawn_specialist`` (deployed CLI contract:
    ``openclaw agent --agent polymarket-specialist --session-key …
    --message-file … --json --timeout …``) in a minimal form. Any
    failure raises — the caller maps every exception to a journaled
    drop (fail-open).
    """
    with tempfile.NamedTemporaryFile(
        "w", suffix=".md", delete=False, encoding="utf-8"
    ) as fh:
        fh.write(prompt)
        message_path = fh.name
    cmd = [
        "openclaw",
        "agent",
        "--agent",
        "polymarket-specialist",
        "--session-key",
        f"agent:polymarket-specialist:domain-distill:{sha256(prompt.encode()).hexdigest()[:12]}",
        "--message-file",
        message_path,
        "--json",
        "--timeout",
        str(timeout_seconds),
    ]
    try:
        completed = runner(
            cmd, capture_output=True, text=True, timeout=timeout_seconds + 60
        )
    finally:
        try:
            Path(message_path).unlink(missing_ok=True)
        except OSError:
            pass
    if completed.returncode != 0:
        raise RuntimeError(f"specialist_spawn_rc:{completed.returncode}")
    stdout = completed.stdout or ""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout  # raw text path — extraction happens next
    if isinstance(payload, dict):
        for key in ("response", "text", "message", "content", "output"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return stdout


# -- lesson assembly + validation layer ---------------------------------------


def _parse_proposal(
    raw: str, case: DistillCase, report: DistillReport
) -> tuple[DomainInsightHypothesis | None, bool]:
    """LLM raw text → (hypothesis, terminal) (fail-closed per case).

    ``terminal`` marks outcomes the consumption watermark may drain
    (P2-2): an explicit LLM ``reject`` (``no_generalizable_pattern``)
    is a permanent verdict for this attribution — re-spawning the
    specialist on later runs would burn budget for a decision the
    model already made. Parse/schema failures stay non-terminal
    (transient LLM misbehavior retries next run).
    """
    try:
        parsed = json.loads(_extract_json_block(raw))
    except (ValueError, json.JSONDecodeError):
        report.drop(case.market_id, "llm_output_unparseable")
        return None, False
    if not isinstance(parsed, dict):
        report.drop(case.market_id, "llm_output_unparseable")
        return None, False
    if parsed.get("reject"):
        report.drop(case.market_id, f"llm_rejected:{parsed['reject']}")
        return None, True
    try:
        hypothesis = DomainInsightHypothesis.model_validate(parsed)
    except Exception as exc:  # noqa: BLE001 — pydantic ValidationError etc.
        report.drop(
            case.market_id, f"llm_schema_invalid:{type(exc).__name__}"
        )
        return None, False
    report.llm_proposals += 1
    return hypothesis, False


def _verify_evidence_integrity(
    hypothesis: DomainInsightHypothesis, case: DistillCase, report: DistillReport
) -> bool:
    """Deterministic evidence-chain integrity for the single case.

    - evidence must reference exactly this case's market (no
      invented markets, no cross-case contamination);
    - evidence_chain market_id UNIQUENESS (P0, review 5769882915):
      the same frozen item duplicated N times would inflate the
      cohort n to n_min without any statistical strength — any
      duplicate market_id is a drop, never a dedup;
    - claim refs must equal the recomputed hashes verbatim;
    - source_reliability must equal the deterministic strongest
      mapping (an LLM-invented reliability is a drop, not a fix).
    """
    expected = {
        "market_id": case.market_id,
        "pre_match_claim_ref": case.pre_match_claim_ref,
        "post_match_claim_ref": case.post_match_claim_ref,
        "source_reliability": case.source_reliability,
    }
    if not hypothesis.evidence_chain:
        report.drop(case.market_id, "evidence_chain_empty")
        return False
    seen_markets: set[str] = set()
    for item in hypothesis.evidence_chain:
        if item.market_id in seen_markets:
            report.drop(
                case.market_id, "evidence_chain_duplicate_market"
            )
            return False
        seen_markets.add(item.market_id)
        actual = {
            "market_id": item.market_id,
            "pre_match_claim_ref": item.pre_match_claim_ref,
            "post_match_claim_ref": item.post_match_claim_ref,
            "source_reliability": item.source_reliability,
        }
        if actual != expected:
            if actual["source_reliability"] != expected["source_reliability"]:
                report.drop(case.market_id, "source_reliability_mismatch")
            elif (
                actual["pre_match_claim_ref"] != expected["pre_match_claim_ref"]
                or actual["post_match_claim_ref"]
                != expected["post_match_claim_ref"]
            ):
                report.drop(case.market_id, "claim_ref_unresolvable")
            else:
                report.drop(case.market_id, "evidence_market_mismatch")
            return False
    return True


def _cohort_hit_rate(
    lesson: DomainInsightLesson,
    settled_by_market: dict[str, dict[str, Any]],
) -> tuple[int, int] | None:
    """(n, hits) over the evidence chain; None when unmappable."""
    hits_list: list[bool] = []
    for item in lesson.hypothesis.evidence_chain:
        row = settled_by_market.get(item.market_id)
        if row is None:
            return None
        hit = _direction_hit(
            lesson.hypothesis.judgement.direction, str(row["outcome"])
        )
        if hit is None:
            return None
        hits_list.append(hit)
    return len(hits_list), sum(hits_list)


def _cohort_gate_and_reasons(
    lesson: DomainInsightLesson,
    settled_by_market: dict[str, dict[str, Any]],
) -> tuple[str | None, list[str], dict[str, Any]]:
    """Recompute cohort support; gate None ⇒ not recorded (PENDING)."""
    outcome = validate_domain_insight(lesson, None)  # type: ignore[arg-type]
    stats = _cohort_hit_rate(lesson, settled_by_market)
    aux = dict(outcome.get("aux") or {})
    if stats is None:
        aux["cohort"] = {
            "n": len(lesson.hypothesis.evidence_chain),
            "hits": None,
            "reason": "direction_not_outcome_mappable",
        }
        return (
            "INCONCLUSIVE",
            ["direction_not_outcome_mappable"],
            {**outcome, "aux": aux},
        )
    n, hits = stats
    gate, reasons = evaluate_scenario_cohort_gate(
        n=n, hits=hits, n_min=lesson.hypothesis.validation.n_min
    )
    aux["cohort"] = {"n": n, "hits": hits}
    if gate.value == "PENDING":
        return None, reasons, {**outcome, "aux": aux}
    return gate.value, reasons, {**outcome, "aux": aux}


def _existing_chain_tail(
    events: list[dict[str, Any]], fingerprint: str
) -> dict[str, Any] | None:
    """Latest non-superseded domain lesson with this fingerprint."""
    superseded = {
        e["lesson_id"] for e in events if e["event_type"] == "lesson_superseded"
    }
    tail: dict[str, Any] | None = None
    for event in events:
        if event["event_type"] != "lesson_created":
            continue
        if event["payload"].get("hypothesis_fingerprint") != fingerprint:
            continue
        lesson = event["payload"]["lesson"]
        if lesson.get("origin") != DOMAIN_DISTILL_ORIGIN:
            continue
        if lesson["lesson_id"] in superseded:
            continue
        tail = lesson
    return tail


def _chain_head_superseded(
    events: list[dict[str, Any]], fingerprint: str
) -> dict[str, Any] | None:
    """Most recent (already superseded) domain lesson of the chain."""
    head: dict[str, Any] | None = None
    for event in events:
        if event["event_type"] != "lesson_created":
            continue
        if event["payload"].get("hypothesis_fingerprint") != fingerprint:
            continue
        lesson = event["payload"]["lesson"]
        if lesson.get("origin") != DOMAIN_DISTILL_ORIGIN:
            continue
        head = lesson
    return head


def _merged_evidence(
    tail: dict[str, Any],
    new_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Append-only merge keyed by market_id (tail first, new last)."""
    merged: list[dict[str, Any]] = list(
        (tail.get("hypothesis") or {}).get("evidence_chain") or []
    )
    known = {item["market_id"] for item in merged}
    for item in new_items:
        if item["market_id"] not in known:
            merged.append(item)
            known.add(item["market_id"])
    return merged


def emit_v2_domain_insight_lessons(
    registry_root: str | Path,
    ledgers_db: str | Path,
    *,
    attributions_dir: str | Path | None = None,
    trader_db: str | Path | None = None,
    football_db: str | Path | None = None,
    distill_call: Callable[[str], str] | None = None,
    as_of: str | None = None,
    audit: bool = False,
    max_cases: int = DISTILL_MAX_CASES_PER_RUN,
    v1s_runs_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Emit domain_insight lessons (idempotent, fail-open, #302 PR-D2).

    Returns the ``DistillReport`` dict — candidate/drop/audit
    counters are identical in ``--audit`` mode; only the registry
    writes differ (audit never writes).
    """
    report = DistillReport(dry_run=audit)
    try:
        return _emit_inner(
            registry_root,
            ledgers_db,
            attributions_dir=attributions_dir,
            trader_db=trader_db,
            football_db=football_db,
            distill_call=distill_call,
            as_of=as_of,
            report=report,
            max_cases=max_cases,
            audit=audit,
            v1s_runs_dir=v1s_runs_dir,
        )
    except Exception as exc:  # noqa: BLE001 — run-level fail-open
        journal_domain_insight_drop(
            {"event": "domain_insight_distiller_run_failed",
             "error": f"{type(exc).__name__}: {exc}"}
        )
        report.reason = f"run_failed:{type(exc).__name__}"
        return report.as_dict()


def _emit_inner(
    registry_root: str | Path,
    ledgers_db: str | Path,
    *,
    attributions_dir: str | Path | None,
    trader_db: str | Path | None,
    football_db: str | Path | None,
    distill_call: Callable[[str], str] | None,
    as_of: str | None,
    report: DistillReport,
    max_cases: int,
    audit: bool,
    v1s_runs_dir: str | Path | None,
) -> dict[str, Any]:
    from trader.lessons.registry import LessonRegistry

    as_of_iso = as_of or datetime.now(tz=UTC).isoformat()
    call = distill_call or default_distill_call
    # P2-2 (review): consumption watermark — terminal-outcome
    # attributions never re-enter the candidate pool or the budget.
    consumed_state = _load_consumed_state(registry_root)
    registry = None if audit else LessonRegistry(Path(registry_root))
    # #446 one-time watermark migration: entries consumed under the
    # retired V2 domain with outcome
    # ``dropped_permanent:resolved_but_no_v2_sample`` are freed —
    # under the new V1/V1L sample domain those very markets are the
    # primary candidate class (resolved + researched). "Drop is
    # terminal, never re-dispatched" still holds for every reason
    # the current code emits; this migration only removes outcomes
    # the new code can never write again (fail-closed: exact string
    # match). Runs BEFORE the candidate load so a freed market
    # re-enters the pool on this very run; non-audit runs persist
    # the cleaned state immediately.
    freed_legacy = [
        mid
        for mid, rec in consumed_state.items()
        if isinstance(rec, dict)
        and rec.get("outcome") == LEGACY_RESOLVED_NO_SAMPLE_OUTCOME
    ]
    if freed_legacy:
        for mid in freed_legacy:
            consumed_state.pop(mid)
        journal_domain_insight_drop(
            {
                "event": "domain_insight_state_migrated",
                "freed_markets": len(freed_legacy),
                "from_outcome": LEGACY_RESOLVED_NO_SAMPLE_OUTCOME,
                "as_of": as_of_iso,
            }
        )
        if not audit:
            if registry is not None:
                with registry.writer_lock():
                    _save_consumed_state(registry_root, consumed_state)
            else:
                _save_consumed_state(registry_root, consumed_state)
    cases, load_report = load_distill_cases(
        ledgers_db,
        attributions_dir=attributions_dir,
        trader_db=trader_db,
        football_db=football_db,
        max_cases=max_cases,
        skip_market_ids=frozenset(consumed_state),
    )
    report.attribution_files = load_report.attribution_files
    report.candidates = load_report.candidates
    report.consumed.extend(load_report.consumed)
    report.drop_reasons.update(load_report.drop_reasons)
    report.drops.extend(load_report.drops)

    # #457: V1S structured snapshot-differential supplementary feed.
    # Fills the remaining per-run budget ONLY from markets with a
    # successfully-built saturated PIT snapshot that have since
    # settled — the replacement for the retired research-free-text
    # supply. Any structural failure degrades to zero cases
    # (fail-open; the attribution stream above is untouched). The
    # feed naturally starts producing once V1S snapshots + outcomes
    # exist — no manual trigger.
    v1s_cases: list[DistillCase] = []
    if v1s_runs_dir is not None and trader_db is not None:
        try:
            from trader.lessons.v1s_snapshot_pairs import (
                load_v1s_feature_cases,
            )

            feature_pairs = load_v1s_feature_cases(
                v1s_runs_dir, trader_db
            )
            v1s_cases = _v1s_feature_cases_to_distill(
                feature_pairs,
                league_of=lambda mid: _market_league(trader_db, mid),
                budget=max(0, max_cases - len(cases)),
                skip_market_ids=frozenset(consumed_state),
            )
        except TraderDbReadError:
            # transient sqlite outage — retry next run, never absorb
            v1s_cases = []
        except Exception:  # noqa: BLE001 — supplementary feed fail-open
            v1s_cases = []
    if v1s_cases:
        report.candidates += len(v1s_cases)
        cases = cases + v1s_cases

    # #373: permanent drops are terminal — absorb them into the
    # consumption watermark so legacy permanently-undistillable
    # files (domain-out leagues, structurally invalid attributions,
    # #374's resolved-but-no-V2-sample class) are processed at most
    # once instead of retried and re-journaled every night.
    # Transient drops (true not_settled, trader_db env gaps) keep
    # their retry semantics.
    newly_consumed: dict[str, dict[str, Any]] = {}
    for drop_entry in load_report.drops:
        if is_permanent_drop_reason(drop_entry["reason"]):
            newly_consumed[drop_entry["market_id"]] = {
                "at": as_of_iso,
                "outcome": f"dropped_permanent:{drop_entry['reason']}",
            }
            report.consumed.append(drop_entry["market_id"])

    try:
        settled_by_market = _settled_canonical_by_market(trader_db)
    except TraderDbReadError:
        settled_by_market = {}

    # P2-4 (review): re-adjudicate stale/expired SUPPORTED domain
    # chains (validate_all skips domain_insight by design). Runs even
    # when there is nothing new to distill; audit only counts.
    reval_registry = registry
    if reval_registry is None:
        from trader.lessons.registry import LessonRegistry as _LR

        reval_registry = _LR(Path(registry_root))
    _revalidate_supported_domain_lessons(
        reval_registry, settled_by_market, as_of_iso, report,
        write=not audit,
    )

    if not cases and not newly_consumed:
        report.reason = (
            "all_consumed" if report.consumed else "no_cases"
        )
        return report.as_dict()

    #: Terminal outcomes recorded this run → persisted to the
    #: consumption watermark at the end (never in audit mode).
    #: #373: this includes permanent drops absorbed above.

    for case in cases:
        is_v1s = (
            case.attribution.get("origin") == V1S_SNAPSHOT_ORIGIN
        )
        try:
            prompt = (
                _v1s_case_prompt(case)
                if is_v1s
                else build_distill_prompt(case)
            )
            raw = call(prompt)
        except Exception as exc:  # noqa: BLE001 — LLM layer fail-open
            report.drop(case.market_id, f"llm_call_failed:{type(exc).__name__}")
            continue
        hypothesis, rejected = _parse_proposal(raw, case, report)
        if rejected:
            newly_consumed[case.market_id] = {
                "at": as_of_iso, "outcome": "llm_rejected"
            }
        if hypothesis is None:
            continue
        if not _verify_evidence_integrity(hypothesis, case, report):
            continue

        lesson = DomainInsightLesson(
            lesson_id="placeholder",
            hypothesis=hypothesis,
            discovery={"source": DOMAIN_DISTILL_ORIGIN, "cutoff": as_of_iso},
            origin=DOMAIN_DISTILL_ORIGIN,
            created_at=as_of_iso,
        )
        violation = domain_insight_contract_violation(lesson)
        if violation is not None:
            report.wordlist_hits += 1
            if violation.endswith("price_vocabulary_in_statement"):
                report.market_blind_violations += 1
            report.drop(case.market_id, violation)
            continue

        fingerprint = domain_insight_fingerprint(lesson)
        lesson_id = f"{_LESSON_ID_PREFIX}-{fingerprint[-12:]}"
        lesson = lesson.model_copy(update={"lesson_id": lesson_id})

        if registry is None:
            # --audit: report-only mirror of the write paths below
            # (reads the real chain so would-* reasons are accurate).
            events = reval_registry._load_events()
            tail = _existing_chain_tail(events, fingerprint)
            head = _chain_head_superseded(events, fingerprint)
            if tail is None and head is None:
                report.skipped.append(lesson_id)
                report.reason = "audit_dry_run_would_create"
            elif tail is None:
                report.skipped.append(lesson_id)
                report.reason = "audit_dry_run_would_chain_continue"
            else:
                report.skipped.append(lesson_id)
                report.reason = "audit_dry_run_would_supersede"
            continue

        # P2-3 (review): one writer_lock section per case — the
        # read-tail → create → supersede → record sequence is atomic
        # against overlapping runs (21:40 cron vs manual CLI).
        with registry.writer_lock():
            # P3-4 (review): load the event log ONCE per section —
            # no repeated chain re-reads inside the id loop.
            events = registry._load_events()
            tail = _existing_chain_tail(events, fingerprint)
            if tail is None:
                # Fresh fingerprint — but a fully-superseded
                # historical chain may still own it: the registry's
                # structural dedup is relaxed ONLY for an explicit
                # supersede continuation.
                head = _chain_head_superseded(events, fingerprint)
                if head is not None:
                    lesson = lesson.model_copy(
                        update={"supersedes": head["lesson_id"]}
                    )
                    registry.create_domain_insight_lesson(lesson)
                    registry.supersede_lesson(
                        head["lesson_id"],
                        superseded_by=lesson.lesson_id,
                        reason="chain_continuation",
                        evidence={"fingerprint": fingerprint},
                        at=as_of_iso,
                    )
                    report.superseded[head["lesson_id"]] = lesson.lesson_id
                    report.created.append(lesson_id)
                    _record_cohort_validation(
                        registry, lesson, settled_by_market, as_of_iso
                    )
                    newly_consumed[case.market_id] = {
                        "at": as_of_iso, "outcome": "chain_continuation"
                    }
                else:
                    registry.create_domain_insight_lesson(lesson)
                    report.created.append(lesson_id)
                    _record_cohort_validation(
                        registry, lesson, settled_by_market, as_of_iso
                    )
                    newly_consumed[case.market_id] = {
                        "at": as_of_iso, "outcome": "created"
                    }
                continue

            # Existing live tail: supersede ONLY on real evidence
            # growth (new markets). The old "cohort hit-rate shift
            # ≥ delta alone re-chains" branch was dead code (P3-1,
            # review): with new_markets == 0 the merged chain equals
            # the tail and both rates are recomputed from the SAME
            # settled rows, so rate_delta is always 0. Cohort drift
            # on a live chain is now owned by the P2-4 revalidation
            # hook above.
            merged = _merged_evidence(
                tail,
                [item.model_dump() for item in hypothesis.evidence_chain],
            )
            new_markets = len(merged) - len(
                (tail.get("hypothesis") or {}).get("evidence_chain") or []
            )
            if new_markets == 0:
                report.skipped.append(lesson_id)
                report.reason = "idempotent_no_new_evidence"
                newly_consumed[case.market_id] = {
                    "at": as_of_iso, "outcome": "idempotent_no_new_evidence"
                }
                continue
            new_lesson = lesson.model_copy(
                update={
                    "hypothesis": lesson.hypothesis.model_copy(
                        update={
                            "evidence_chain": tuple(
                                EvidenceChainItem.model_validate(item)
                                for item in merged
                            )
                        }
                    ),
                    "supersedes": tail["lesson_id"],
                }
            )
            existing_ids = {
                e["payload"]["lesson"]["lesson_id"]
                for e in events
                if e["event_type"] == "lesson_created"
            }
            seq = 2
            candidate = new_lesson
            while candidate.lesson_id in existing_ids:
                candidate = new_lesson.model_copy(
                    update={
                        "lesson_id": (
                            f"{_LESSON_ID_PREFIX}-{fingerprint[-12:]}-{seq}"
                        )
                    }
                )
                seq += 1
            registry.create_domain_insight_lesson(candidate)
            registry.supersede_lesson(
                tail["lesson_id"],
                superseded_by=candidate.lesson_id,
                reason="evidence_growth",
                evidence={
                    "fingerprint": fingerprint,
                    "new_evidence_markets": new_markets,
                },
                at=as_of_iso,
            )
            report.created.append(candidate.lesson_id)
            report.superseded[tail["lesson_id"]] = candidate.lesson_id
            _record_cohort_validation(
                registry, candidate, settled_by_market, as_of_iso
            )
            newly_consumed[case.market_id] = {
                "at": as_of_iso, "outcome": "superseded"
            }

    # P2-2 (review): persist the consumption watermark (audit runs
    # never write — drops journaled to operation-failures.log only,
    # the P3-2 observability contract).
    # P3-B (R2 review 5770445455): the watermark save shares the
    # registry writer_lock — read-merge-write of consumed_state is
    # atomic against overlapping runs (no last-writer-wins loss).
    if newly_consumed and not audit:
        if registry is not None:
            with registry.writer_lock():
                consumed_state.update(newly_consumed)
                _save_consumed_state(registry_root, consumed_state)
        else:
            consumed_state.update(newly_consumed)
            _save_consumed_state(registry_root, consumed_state)
        report.consumed.extend(newly_consumed)
    if report.reason is None and not report.created and not report.skipped:
        report.reason = (
            "all_consumed" if newly_consumed else "all_dropped"
        )
    return report.as_dict()


def _record_cohort_validation(
    registry: Any,
    lesson: DomainInsightLesson,
    settled_by_market: dict[str, dict[str, Any]],
    as_of_iso: str,
) -> None:
    """Support 重算：persist a scenario_cohort validation artifact.

    PENDING cohorts (n < n_min) record nothing — the lesson stays
    raw and the PR-D1 lifecycle/gate path owns it from here.
    """
    gate, reasons, stats = _cohort_gate_and_reasons(lesson, settled_by_market)
    if gate is None:
        return
    artifact = {
        "validation_id": registry.next_validation_id(lesson.lesson_id),
        "lesson_id": lesson.lesson_id,
        "lesson_type": "domain_insight",
        "hypothesis_fingerprint": domain_insight_fingerprint(lesson),
        "statement": lesson.hypothesis.judgement.statement,
        "computed_at": as_of_iso,
        "batch_id": (
            "domain-distill-"
            + sha256(lesson.lesson_id.encode()).hexdigest()[:8]
        ),
        "gate": gate,
        "gate_reasons": reasons,
        "stats": stats,
    }
    registry.record_validation(artifact)


def _revalidate_supported_domain_lessons(
    registry: Any,
    settled_by_market: dict[str, dict[str, Any]],
    as_of_iso: str,
    report: DistillReport,
    *,
    write: bool,
) -> None:
    """P2-4 (review): re-adjudicate stale/expired SUPPORTED chains.

    ``validate_all`` skips domain_insight by design (its validators
    are statistical); without this hook a SUPPORTED domain lesson
    that went stale would stay inert forever. The scenario_cohort
    gate is recomputed deterministically from the CURRENT settled
    data: SUPPORTED → revalidation artifact (the registry emits
    ``lesson_revalidated`` and the chain is fresh again); REFUTED →
    refuted. Unmappable cohorts (lost settled rows / non-outcome
    directions) stay stale — never a guessed flip. ``write=False``
    (``--audit``) only counts.
    """
    for entry in registry.lesson_entries(now=as_of_iso):
        if entry.get("lesson_type") != "domain_insight":
            continue
        if entry.get("superseded_by"):
            continue
        if entry["support_status"] != "supported":
            continue
        if entry["freshness_status"] == "fresh" and not entry.get("expired"):
            continue
        try:
            lesson = DomainInsightLesson.model_validate(
                {
                    k: v
                    for k, v in entry.items()
                    if k in DomainInsightLesson.model_fields
                }
            )
        except Exception:  # noqa: BLE001 — malformed entry: skip
            continue
        gate, _reasons, stats = _cohort_gate_and_reasons(
            lesson, settled_by_market
        )
        if gate not in ("SUPPORTED", "REFUTED"):
            continue
        if write:
            artifact = {
                "validation_id": registry.next_validation_id(
                    lesson.lesson_id
                ),
                "lesson_id": lesson.lesson_id,
                "lesson_type": "domain_insight",
                "hypothesis_fingerprint": domain_insight_fingerprint(lesson),
                "statement": lesson.hypothesis.judgement.statement,
                "computed_at": as_of_iso,
                "batch_id": (
                    "domain-revalidate-"
                    + sha256(lesson.lesson_id.encode()).hexdigest()[:8]
                ),
                "gate": gate,
                "gate_reasons": _reasons,
                "stats": stats,
            }
            registry.record_validation(artifact)
        report.revalidated.append(lesson.lesson_id)


__all__ = [
    "DISTILLER_REPORT_SCHEMA",
    "DISTILL_MAX_CASES_PER_RUN",
    "DOMAIN_DISTILL_ORIGIN",
    "OUTCOME_MAPPABLE_DIRECTIONS",
    "SOURCE_TYPE_TO_RELIABILITY",
    "TraderDbReadError",
    "DistillCase",
    "DistillReport",
    "build_distill_prompt",
    "compute_post_match_claim_ref",
    "compute_pre_match_claim_ref",
    "default_attributions_dir",
    "default_trader_db",
    "default_distill_call",
    "emit_v2_domain_insight_lessons",
    "is_permanent_drop_reason",
    "PERMANENT_DROP_REASONS",
    "expected_source_reliability",
    "load_distill_cases",
]
