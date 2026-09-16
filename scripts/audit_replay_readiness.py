#!/usr/bin/env python3
"""Issue #236 PR-A §四: historical read-only replay-readiness audit.

Walks every decision lineage recorded in the strategy-v2 forecast
ledger and classifies each one (FULL_STRATEGY_REPLAY /
FULL_RESEARCH_REPLAY / PARTIAL / NON_REPLAYABLE + reason codes)
using the SSOT classifier in :mod:`trader.replay.readiness`.

Strictly read-only:

- SQLite stores are opened with ``mode=ro`` URIs (trader.db,
  ledgers.db, football warehouse are never written);
- the only output is stdout or ``--out`` (report must go to an
  isolated/non-authoritative path, never into ``data/``);
- no fetching, no backfill, no "probably-was" reconstruction.

Evidence binding (PR #237 review P1-3 — fail-closed):

- counterfactual evidence is joined on the **exact lineage key**
  (``<lineage>:<outcome>``) and only counts when all three H/D/A
  directions are present exactly once, on the same market, decision
  timestamp and snapshot id, with complete fields — never a
  market-wide counterfactual count;
- the frozen market snapshot must belong to the same market, carry
  the same captured timestamp and reproduce the forecast row's
  frozen quotes (q_mid/bid/ask) — a globally existing snapshot id
  proves nothing;
- the delegation attempt must bind to the same dispatch id, its
  ``message_sha256`` must be a well-formed digest that matches the
  actual envelope bytes, and the envelope's candidate market must
  equal the forecast market;
- the ledger's ``prompt_hash`` is recomputed from the actual
  prompt-template bytes at the recorded ``code_revision`` (via
  read-only ``git cat-file``); missing/invalid hashes or mismatches
  are fail-closed;
- feature snapshots are parsed from the producer envelope
  (``feature_snapshot_status`` + inline payload/hash, PR #237
  review P1-4), cross-checked against the football warehouse
  ``football_feature_snapshots`` table.

Retrieval content (frozen webpage/search bytes) is not persisted
anywhere today; the audit reports it missing rather than guessing.
Per-decision sizing/risk/account snapshots are likewise not
persisted, which honestly caps historical lineages at PARTIAL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from trader.replay.inventory import scan_data_assets  # noqa: E402
from trader.replay.readiness import (  # noqa: E402
    LineageFacts,
    ReadinessLevel,
    classify_lineage,
)

UNAVAILABLE_PREFIX = "unavailable:"
PROMPT_TEMPLATE_ID = "openclaw/prompts/specialist-delegation.md"
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_REQUIRED_CF_FIELDS = (
    "q_mid",
    "best_bid",
    "best_ask",
    "entry_cost",
    "p_raw",
    "p_trade",
    "forecast_edge",
    "net_edge",
    "counterfactual_size",
    "counterfactual_stake",
)
_CF_OUTCOMES = ("home", "draw", "away")


def _connect_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _display(path: Path | None, repo_root: Path) -> str | None:
    """Repo-relative display path (PR #237 review P2: no host paths)."""
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(repo_root.resolve()))
    except ValueError:
        return str(path)


def _scan_run_evidence(runs_dir: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """Index dispatch_id → (envelope file, attempt record) read-only.

    Filenames embed the dispatch id:
    ``<market>.v2.envelope.<dispatch_id>.attempt-N.json`` and
    ``...-mNN.<dispatch_id>.attemptN.json``.
    """
    envelopes: dict[str, Path] = {}
    attempts: dict[str, Path] = {}
    if not runs_dir.is_dir():
        return envelopes, attempts
    for run_dir in sorted(runs_dir.iterdir()):
        if not run_dir.is_dir():
            continue
        staging = run_dir / "research" / ".staging"
        if staging.is_dir():
            for f in staging.glob("*.envelope.*.json"):
                parts = f.name.split(".")
                for part in parts:
                    if len(part) == 32 and all(c in "0123456789abcdef" for c in part):
                        envelopes.setdefault(part, f)
                        break
        att_dir = run_dir / "delegation-attempts"
        if att_dir.is_dir():
            for f in att_dir.glob("*.json"):
                parts = f.name.split(".")
                for part in parts:
                    if len(part) == 32 and all(c in "0123456789abcdef" for c in part):
                        attempts.setdefault(part, f)
                        break
    return envelopes, attempts


def _parse_envelope_body(path: Path) -> dict | None:
    """Parse the JSON body of an envelope (header line + JSON)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    brace = text.find("{")
    if brace < 0:
        return None
    try:
        body = json.loads(text[brace:])
    except json.JSONDecodeError:
        return None
    return body if isinstance(body, dict) else None


class PromptHashOracle:
    """Recompute ``prompt_hash`` from the exact template bytes at the
    recorded code revision (read-only ``git cat-file``)."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self._cache: dict[str, str | None] = {}

    def template_sha(self, code_revision: str | None) -> str | None:
        if not code_revision or not _HEX40_RE.match(code_revision):
            return None
        if code_revision in self._cache:
            return self._cache[code_revision]
        result: str | None = None
        if (self.repo_root / ".git").exists():
            try:
                proc = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(self.repo_root),
                        "show",
                        f"{code_revision}:{PROMPT_TEMPLATE_ID}",
                    ],
                    capture_output=True,
                    check=False,
                )
                if proc.returncode == 0:
                    result = hashlib.sha256(proc.stdout).hexdigest()
            except OSError:
                result = None
        self._cache[code_revision] = result
        return result


def _load_feature_snapshot_oracle(warehouse: Path) -> dict[tuple[str, str], str]:
    """(fixture_id, decision_at) → payload_hash from football warehouse."""
    index: dict[tuple[str, str], str] = {}
    if not warehouse.is_file():
        return index
    try:
        conn = _connect_ro(warehouse)
    except sqlite3.Error:
        return index
    try:
        rows = conn.execute(
            "SELECT fixture_id, decision_at, payload_hash "
            "FROM football_feature_snapshots"
        ).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    for fixture_id, decision_at, payload_hash in rows:
        index[(str(fixture_id), str(decision_at))] = str(payload_hash)
    return index


def _feature_snapshot_hash(payload: dict) -> str | None:
    """sha256 over canonical JSON with payload_hash nulled (matches
    ``trader.football.features.feature_snapshot_hash``)."""
    try:
        from trader.football.snapshot import canonical_json
    except Exception:  # pragma: no cover - import guard for hermetic runs
        canonical_json = lambda d: json.dumps(  # noqa: E731
            d, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    data = dict(payload)
    data["payload_hash"] = None
    return hashlib.sha256(
        canonical_json(data).encode("utf-8")
    ).hexdigest()


def _dec(value: object) -> Decimal | None:
    """Finite-only Decimal parse: NaN/Infinity are problems, never
    values that flow into comparisons (fourth-round review P2)."""
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _same_instant(a: str, b: str) -> bool:
    """Compare two ISO-8601 timestamps as instants (Z == +00:00)."""
    def parse(v: str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    pa, pb = parse(a), parse(b)
    if pa is None or pb is None:
        return a == b
    if pa.tzinfo is None or pb.tzinfo is None:
        return pa.replace(tzinfo=UTC) == pb.replace(tzinfo=UTC)
    return pa == pb


def _validate_forecast_row(
    p_raw: object,
    p_calibrated: object,
    q_mid: object,
    best_bid: object,
    best_ask: object,
    spread: object,
) -> list[str]:
    """Existence / JSON shape / H/D-A uniqueness / numeric range
    checks for every frozen forecast field the report claims is
    replayable (PR #237 re-review P1/P2)."""
    problems: list[str] = []

    def hda(label: str, raw: object) -> dict[str, Decimal] | None:
        try:
            m = json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError):
            problems.append(f"{label}_unparseable")
            return None
        if not isinstance(m, dict) or set(m) != set(_CF_OUTCOMES):
            problems.append(f"{label}_not_full_hda_map")
            return None
        vals: dict[str, Decimal] = {}
        for outcome in _CF_OUTCOMES:
            d = _dec(m[outcome])
            if d is None:
                problems.append(f"{label}_{outcome}_not_finite")
                continue
            vals[outcome] = d
        return vals or None

    prob_maps = {
        "p_raw": hda("p_raw", p_raw),
        "p_calibrated": hda("p_calibrated", p_calibrated),
        "q_mid": hda("q_mid", q_mid),
    }
    bid = hda("best_bid", best_bid)
    ask = hda("best_ask", best_ask)
    spread_map = hda("spread", spread)
    for name, m in prob_maps.items():
        if m and any(v < 0 or v > 1 for v in m.values()):
            problems.append(f"{name}_out_of_range")
    for name in ("best_bid", "best_ask"):
        m = bid if name == "best_bid" else ask
        if m and any(v < 0 or v > 1 for v in m.values()):
            problems.append(f"{name}_out_of_range")
    if spread_map and any(v < 0 for v in spread_map.values()):
        problems.append("spread_negative")
    for name in ("p_raw", "p_calibrated"):
        m = prob_maps[name]
        if m and abs(sum(m.values()) - Decimal(1)) > Decimal("0.02"):
            problems.append(f"{name}_sum_not_one")
    for outcome in _CF_OUTCOMES:
        if bid and ask and bid[outcome] > ask[outcome]:
            problems.append(f"bid_gt_ask_{outcome}")
        if (
            spread_map
            and bid
            and ask
            and abs(spread_map[outcome] - (ask[outcome] - bid[outcome]))
            > Decimal("0.001")
        ):
            problems.append(f"spread_mismatch_{outcome}")
    return problems


def _validate_market_snapshot(
    snapshot_row,
    market_id: str,
    snapshot_ts: str,
    q_mid: str,
    best_bid: str,
    best_ask: str,
) -> list[str]:
    """Same-market, same-decision-time frozen-quote checks.

    PR #237 re-review P1/P2: the frozen bid/ask maps must cover
    H/D/A completely and reproduce the snapshot quotes; q_mid is
    compared whenever the snapshot itself records one (the frozen
    q_mid is decision-time evidence — its derivation convention is
    not asserted and the report says so explicitly).
    """
    problems: list[str] = []
    _, snap_market, captured_at, payload_json = snapshot_row
    if str(snap_market) != str(market_id):
        problems.append(f"snapshot_market_mismatch:{snap_market}!={market_id}")
        return problems
    if snapshot_ts and captured_at and not _same_instant(
        str(captured_at), str(snapshot_ts)
    ):
        problems.append("snapshot_captured_at_mismatch")
    try:
        payload = json.loads(payload_json)
    except (json.JSONDecodeError, TypeError):
        problems.append("snapshot_payload_unparseable")
        return problems
    quotes_list = payload.get("quotes")
    if not isinstance(quotes_list, list):
        problems.append("snapshot_quotes_not_a_list")
        return problems
    quotes: dict[str, dict] = {}
    seen_outcomes: set[str] = set()
    for q in quotes_list:
        if not isinstance(q, dict):
            continue
        outcome = q.get("outcome")
        if outcome in seen_outcomes:
            # duplicate outcomes must fail closed, never silently
            # collapse in the dict index (fourth-round review P2)
            problems.append(f"snapshot_duplicate_outcome:{outcome}")
            continue
        seen_outcomes.add(outcome)
        quotes[str(outcome)] = q

    def parse_map(raw: object, label: str) -> dict | None:
        try:
            m = json.loads(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError:
            problems.append(f"frozen_{label}_unparseable")
            return None
        if not isinstance(m, dict) or set(m) != set(_CF_OUTCOMES):
            problems.append(f"frozen_{label}_not_full_hda_map")
            return None
        return m

    bid_map = parse_map(best_bid, "best_bid")
    ask_map = parse_map(best_ask, "best_ask")
    for label, frozen_map in (("best_bid", bid_map), ("best_ask", ask_map)):
        if frozen_map is None:
            continue
        for outcome in _CF_OUTCOMES:
            snap_quote = quotes.get(outcome)
            if snap_quote is None:
                problems.append(f"snapshot_missing_outcome:{outcome}")
                continue
            snap_value = _dec(snap_quote.get(label))
            frozen_value = _dec(frozen_map[outcome])
            if snap_value is None or frozen_value is None or snap_value != frozen_value:
                problems.append(f"snapshot_{label}_mismatch:{outcome}")
    qm = parse_map(q_mid, "q_mid")
    if qm is not None:
        for outcome in _CF_OUTCOMES:
            snap_quote = quotes.get(outcome)
            raw_q = snap_quote.get("q_mid") if snap_quote else None
            if raw_q is None:
                continue  # snapshot has no own q_mid; frozen value stands
            snap_q = _dec(raw_q)
            frozen_q = _dec(qm[outcome])
            if snap_q is not None and frozen_q is not None and snap_q != frozen_q:
                problems.append(f"snapshot_q_mid_mismatch:{outcome}")
    return problems


def audit(
    repo_root: Path,
    *,
    quick_check: bool = False,
) -> dict:
    repo_root = Path(repo_root)
    data_dir = repo_root / "data"
    ledgers_db = data_dir / "strategy-v2" / "ledgers.db"
    trader_db = data_dir / "trader.db"
    # PIT feature snapshots (``football_feature_snapshots``) live in
    # the football database (issue #126), not a separate warehouse file.
    warehouse_db = data_dir / "football" / "football.db"
    runs_dir = repo_root / "runs"

    envelopes, attempts = _scan_run_evidence(runs_dir)
    prompt_oracle = PromptHashOracle(repo_root)
    feature_warehouse = _load_feature_snapshot_oracle(warehouse_db)

    ledgers = _connect_ro(ledgers_db)
    trader = _connect_ro(trader_db)
    try:
        snapshots = {
            row[0]: tuple(row)
            for row in trader.execute(
                "SELECT id, market_id, captured_at, payload_json "
                "FROM market_snapshots"
            ).fetchall()
        }
        rows = ledgers.execute(
            "SELECT lineage_key, market_id, decision_ts, snapshot_ts, snapshot_id,"
            " q_mid, best_bid, best_ask, p_raw, p_calibrated, spread, "
            " calibration_version, provenance "
            "FROM forecast_ledger ORDER BY id"
        ).fetchall()
        cf_by_prefix: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for row in ledgers.execute(
            "SELECT lineage_key, market_id, decision_ts, snapshot_id, outcome,"
            " q_mid, best_bid, best_ask, entry_cost, p_raw, p_trade,"
            " forecast_edge, net_edge, counterfactual_size,"
            " counterfactual_stake FROM counterfactual_ledger"
        ).fetchall():
            key = row["lineage_key"]
            prefix, sep, outcome = key.rpartition(":")
            if sep and outcome in _CF_OUTCOMES:
                cf_by_prefix[prefix].append(row)
            # rows not shaped <lineage>:<H|D|A> cannot bind to any
            # exact lineage and are deliberately ignored (fail-closed).
    finally:
        ledgers.close()
        trader.close()

    records: list[dict] = []
    level_counts: Counter = Counter()
    reason_counts: Counter = Counter()

    for row in rows:
        (
            lineage_key,
            market_id,
            decision_ts,
            snapshot_ts,
            snapshot_id,
            q_mid,
            best_bid,
            best_ask,
            p_raw,
            p_calibrated,
            spread,
            calibration_version,
            prov_json,
        ) = row
        prov: dict = {}
        prov_error = None
        try:
            prov = json.loads(prov_json) if prov_json else {}
        except json.JSONDecodeError as exc:
            prov_error = str(exc)

        has_model_provenance = prov_error is None and bool(
            prov.get("code_revision")
            and prov.get("model")
            and prov.get("dispatch_id")
            and prov.get("prompt_hash")
        )
        pre_gap = (
            prov_error is not None
            or not prov
            or any(
                isinstance(v, str) and v.startswith(UNAVAILABLE_PREFIX)
                for v in prov.values()
            )
        )

        # ---- frozen forecast field validation (re-review P1/P2) -----
        forecast_problems = _validate_forecast_row(
            p_raw, p_calibrated, q_mid, best_bid, best_ask, spread
        )
        has_forecast_row = not forecast_problems

        # ---- exact-lineage counterfactual completeness (P1-3) --------
        cf_rows = cf_by_prefix.get(lineage_key, [])
        cf_outcomes = sorted(r["outcome"] for r in cf_rows)
        cf_complete = (
            len(cf_rows) == 3
            and cf_outcomes == sorted(_CF_OUTCOMES)
            and all(
                r["market_id"] == market_id
                and r["decision_ts"] == decision_ts
                and r["snapshot_id"] == snapshot_id
                and all(r[f] is not None for f in _REQUIRED_CF_FIELDS)
                for r in cf_rows
            )
        )

        # ---- market snapshot existence + binding (P1-3) ---------------
        snapshot_row = snapshots.get(snapshot_id) if snapshot_id is not None else None
        snapshot_problems: list[str] = []
        if snapshot_row is not None:
            snapshot_problems = _validate_market_snapshot(
                snapshot_row, market_id, snapshot_ts, q_mid, best_bid, best_ask
            )

        # ---- strategy identity (P1-3) ---------------------------------
        code_revision = prov.get("code_revision")
        config_revision = prov.get("config_revision")
        has_strategy_identity = bool(
            isinstance(code_revision, str)
            and _HEX40_RE.match(code_revision)
            and isinstance(config_revision, str)
            and (
                _HEX64_RE.match(config_revision)
                or (
                    config_revision.startswith("sha256:")
                    and _HEX64_RE.match(config_revision[7:])
                )
            )
            and isinstance(calibration_version, str)
            and calibration_version
        )

        # ---- prompt hash recompute (P1-3) ------------------------------
        hash_mismatch = False
        prompt_hash_verified: bool | None = None
        raw_prompt_hash = prov.get("prompt_hash")
        if has_model_provenance:
            if not isinstance(raw_prompt_hash, str) or not _HEX64_RE.match(
                raw_prompt_hash
            ):
                # malformed/missing digest: fail closed
                hash_mismatch = True
                prompt_hash_verified = False
            else:
                template_sha = prompt_oracle.template_sha(code_revision)
                if template_sha is None:
                    prompt_hash_verified = None  # unverifiable
                elif template_sha == raw_prompt_hash:
                    prompt_hash_verified = True
                else:
                    hash_mismatch = True
                    prompt_hash_verified = False

        # ---- producer evidence binding (P1-3) --------------------------
        raw_dispatch = prov.get("dispatch_id")
        dispatch_id = raw_dispatch if isinstance(raw_dispatch, str) else None
        envelope_path = envelopes.get(dispatch_id) if dispatch_id else None
        attempt_path = attempts.get(dispatch_id) if dispatch_id else None

        evidence_binding_ok = True
        recorded_msg_sha: str | None = None
        envelope_body: dict | None = None
        if attempt_path is not None:
            try:
                attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                attempt = None
            if not isinstance(attempt, dict):
                evidence_binding_ok = False
            else:
                if attempt.get("dispatch_id") != dispatch_id:
                    evidence_binding_ok = False
                recorded_msg_sha = attempt.get("message_sha256")
                if (
                    not isinstance(recorded_msg_sha, str)
                    or not _HEX64_RE.match(recorded_msg_sha)
                ):
                    # missing/invalid digest: fail closed (P1-3)
                    hash_mismatch = True
                    recorded_msg_sha = None
                if envelope_path is not None:
                    if _sha256_file(envelope_path) != recorded_msg_sha:
                        hash_mismatch = True
        if envelope_path is not None:
            envelope_body = _parse_envelope_body(envelope_path)
            if envelope_body is None:
                evidence_binding_ok = False
            else:
                candidate = envelope_body.get("candidate") or {}
                if not isinstance(candidate, dict) or str(
                    candidate.get("market_id")
                ) != str(market_id):
                    evidence_binding_ok = False

        # ---- feature snapshot from the envelope (P1-4) ------------------
        feature_status: str | None = None
        feature_detail: dict | None = None
        has_feature_snapshot = False
        feature_build_failed = False
        feature_snapshot_unverifiable = False
        if envelope_body is not None:
            feature_status = envelope_body.get("feature_snapshot_status")
            if isinstance(feature_status, str) and feature_status.startswith("ok"):
                payload = envelope_body.get("feature_snapshot")
                if isinstance(payload, dict):
                    recomputed = _feature_snapshot_hash(payload)
                    declared = payload.get("payload_hash", "")
                    declared_hex = (
                        declared[7:] if declared.startswith("sha256:") else declared
                    )
                    if recomputed == declared_hex:
                        has_feature_snapshot = True
                        fixture_id = str(payload.get("fixture_id", ""))
                        decision_at = str(payload.get("decision_at", ""))
                        warehouse_hash = feature_warehouse.get(
                            (fixture_id, decision_at)
                        )
                        warehouse_matched: bool | None
                        if warehouse_hash is None:
                            # re-review P1/P2: without the warehouse
                            # row the snapshot is *unverifiable* — an
                            # explicit state, never "bound"
                            warehouse_matched = None
                            has_feature_snapshot = False
                            feature_snapshot_unverifiable = True
                        else:
                            warehouse_matched = (
                                warehouse_hash == declared
                                or f"sha256:{warehouse_hash}" == declared
                                or warehouse_hash == declared_hex
                            )
                            if not warehouse_matched:
                                hash_mismatch = True
                        feature_detail = {
                            "fixture_id": fixture_id,
                            "decision_at": decision_at,
                            "payload_hash": declared,
                            "warehouse_matched": warehouse_matched,
                        }
                    else:
                        hash_mismatch = True
                        feature_detail = {"error": "inline_payload_hash_mismatch"}
                else:
                    feature_build_failed = True
                    feature_detail = {"error": "ok_status_without_payload"}
            elif isinstance(feature_status, str) and feature_status:
                feature_build_failed = True
                feature_detail = {"status": feature_status}
            # absent status → Regime A / truly missing (MISSING_FEATURE_...)

        facts = LineageFacts(
            has_forecast_row=has_forecast_row,
            has_counterfactual_rows=cf_complete,
            has_market_snapshot=snapshot_row is not None,
            market_snapshot_valid=not snapshot_problems,
            has_prompt_bytes=envelope_path is not None,
            has_envelope=attempt_path is not None,
            has_feature_snapshot=has_feature_snapshot,
            feature_snapshot_build_failed=feature_build_failed,
            feature_snapshot_unverifiable=feature_snapshot_unverifiable,
            has_retrieval_content=False,  # frozen web bytes not persisted today
            has_model_provenance=has_model_provenance,
            prompt_hash_verified=prompt_hash_verified if has_model_provenance else None,
            has_strategy_identity=has_strategy_identity,
            # per-decision sizing/risk/account snapshot is not persisted
            # in the historical path — honest cap at PARTIAL (P1-3)
            has_sizing_risk_identity=False,
            evidence_binding_ok=evidence_binding_ok,
            pre_issue104_lineage_gap=pre_gap,
            hash_mismatch=hash_mismatch,
        )
        result = classify_lineage(facts)
        level_counts[result.level.value] += 1
        for r in result.reasons:
            reason_counts[r] += 1

        evidence = {
            "dispatch_id": dispatch_id,
            "envelope_path": _display(envelope_path, repo_root),
            "attempt_path": _display(attempt_path, repo_root),
            "message_sha256": recorded_msg_sha,
            "forecast_problems": forecast_problems,
            "counterfactual_rows": len(cf_rows),
            "counterfactual_bound": cf_complete,
            "snapshot_id": snapshot_id,
            "snapshot_problems": snapshot_problems,
            "prompt_hash_verified": prompt_hash_verified,
            "feature_snapshot_status": feature_status,
            "feature_snapshot": feature_detail,
        }
        records.append(
            {
                "lineage_key": lineage_key,
                "market_id": market_id,
                "decision_ts": decision_ts,
                "readiness": result.level.value,
                "reasons": list(result.reasons),
                "evidence": evidence,
            }
        )

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "command": "scripts/audit_replay_readiness.py",
        # stable, host-independent metadata (PR #237 review P2)
        "repo_root": ".",
        "repo_head": _git_head(repo_root),
        "read_only": True,
        "schema": "replay-readiness-audit/2",
        "notes": {
            "sizing_risk_identity": (
                "per-decision sizing/risk/account snapshots are not "
                "persisted in the historical path; all lineages are "
                "honestly capped at PARTIAL until PR-C captures them"
            ),
            "retrieval_content": (
                "frozen webpage/search bytes are not persisted; "
                "reported missing, never reconstructed"
            ),
            "forecast_fields_validated": (
                "p_raw/p_calibrated/q_mid/best_bid/best_ask/spread are "
                "validated for existence, JSON shape, full H/D/A "
                "coverage, numeric finiteness and [0,1] range "
                "(spread non-negative); probabilities must sum to ~1; "
                "spread must equal ask-bid; snapshot quotes must be a "
                "list with exactly unique H/D/A outcomes; frozen "
                "bid/ask must reproduce the same-market snapshot "
                "quotes. q_mid is frozen decision-time evidence — its "
                "derivation from snapshot quotes is NOT asserted "
                "(historical q_mid is not the arithmetic mid)"
            ),
        },
        "totals": {
            "lineages": len(records),
            "by_level": {
                level.value: level_counts.get(level.value, 0)
                for level in ReadinessLevel
            },
            "by_reason": dict(sorted(reason_counts.items())),
        },
        "records": records,
    }


def _git_head(repo_root: Path) -> str | None:
    if not (repo_root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="repository root holding data/ and runs/ (read-only)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit the report as JSON"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the JSON report to this isolated path instead of stdout",
    )
    parser.add_argument(
        "--include-inventory",
        action="store_true",
        help="append the read-only data-asset inventory report",
    )
    parser.add_argument(
        "--no-quick-check",
        action="store_true",
        help="skip SQLite quick_check in the inventory scan",
    )
    args = parser.parse_args(argv)

    report = audit(args.repo_root)
    if args.include_inventory:
        report["inventory"] = scan_data_assets(
            args.repo_root / "data",
            repo_root=args.repo_root,
            quick_check=not args.no_quick_check,
        )

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out is not None:
        out = args.out
        if out.resolve().is_relative_to((args.repo_root / "data").resolve()):
            parser.error(
                "refusing to write the audit report inside the "
                "authoritative data/ tree (issue #236 §四)"
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"report written to {out}", file=sys.stderr)
    elif args.json:
        print(payload)
    else:
        t = report["totals"]
        print(f"lineages audited : {t['lineages']}")
        for level, count in t["by_level"].items():
            print(f"  {level:<24} {count}")
        print("reason codes:")
        for reason, count in t["by_reason"].items():
            print(f"  {reason:<32} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
