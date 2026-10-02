#!/usr/bin/env python3
"""Issue #333 follow-up: deterministic settlement facts for hindsight envelopes.

Background (2026-09-27 incident, issue #333): the Phase 2 hindsight
delegation envelope is composed by the daily-review orchestrating LLM at
spawn time. On 2026-09-27 the LLM hand-wrote ``winning_outcome=home`` for
market 4016640 while the DB resolution (and every post-match source) said
``draw`` (2-2). There is no code path that injects the settlement into the
envelope — the wrong value was an LLM transcription hallucination.

Fix direction: settlement facts in the envelope must come from the DB via
deterministic script (single source of truth: ``market_resolutions``),
and the orchestrator pastes the JSON output **verbatim**. The LLM never
hand-writes a winning outcome again.

Issue #347 extension — ``input_refs``: the specialist sandbox cannot see
the repo ``runs/`` tree, so the evidence[] diff step of hindsight
attribution was impossible and every attribution failed closed into
``match_variance``. The script now also resolves the research artifact
**actually used by the decision** (same selection rule as the 3a error
sample definition: latest ``researched_at`` per market — a T-2 artifact
overrides the T-24 one because T-2 fires later) and emits it as an
absolute repo path under ``input_refs.research_artifact``. When no
artifact exists, ``input_refs`` is explicitly ``null`` with a machine
readable ``input_refs_reason`` — a path is NEVER fabricated. The CLI
invocation form is unchanged (``--market-id <id> [--db ...]``) for exec
whitelist compatibility; only the output payload grows.

Issue #349 refinement — ``exact lineage``: the resolution now prefers
the DB strategies row ``research_id``
(``edge-sized-v2:<run_id>:<market_id>``, written at finalize) over the
latest-researched_at heuristic, so a market re-researched after the
decision (T-2 non-dispatch, next-run re-check) no longer mis-attributes
a newer, unused artifact. Degrades to the heuristic (annotated
``resolution="fallback"`` + ``fallback_reason``) when research_id is
missing/unparseable, the artifact file is gone, or the artifact's
researched_at postdates the decision (upper-bound violation).

Contract:
    exit 0  -> stdout is a single JSON object with the settlement facts
    exit 2  -> usage error (bad arguments)
    exit 3  -> no resolution row for the market (fail closed: the
               orchestrator must NOT spawn the specialist and must leave
               the market pending)

Usage:
    python scripts/hindsight_envelope_facts.py --market-id 4016640
        [--db data/trader.db] [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Distinct exit codes so callers (and cron prompts) can branch reliably.
EXIT_USAGE = 2
EXIT_NO_RESOLUTION = 3

#: Reason codes for ``input_refs`` fail-closed output (#347).
INPUT_REFS_REASON_NO_ARTIFACT = "no_research_artifact"

#: v2 lineage prefix (SSOT: ``trader/strategy_versions.py``
#: EDGE_SIZED_V2_ID_PREFIX; written at ``trader/storage.py`` as
#: ``research_id = f"{prefix}{research_run_id}:{market_id}"``). The script
#: intentionally keeps a literal (not an import) so it stays loadable
#: standalone via importlib (see tests) with zero trader-package deps.
_RESEARCH_ID_PREFIX = "edge-sized-v2:"

#: Fallback reason codes (#349) — machine readable, logged to stderr.
FALLBACK_NO_DECISION_LINEAGE = "no_decision_lineage"
FALLBACK_RESEARCH_ID_PARSE_FAILED = "research_id_parse_failed"
FALLBACK_EXACT_ARTIFACT_MISSING = "exact_artifact_missing"
FALLBACK_RESEARCHED_AFTER_DECISION = "researched_after_decision"
#: Review P2-2 (#357): v2 exact lineage matched multiple candidates for
#: the same market inside one run — the id carries no candidate key, so
#: picking one would be a silent guess. Degrade instead of guessing.
FALLBACK_EXACT_AMBIGUOUS = "exact_ambiguous"

#: Research id segment whitelist (review P2-1, #357): run ids and
#: candidate keys only ever contain alphanumerics in production
#: (compact ISO timestamps or 64-hex fingerprints). Anything else
#: (``..``, ``/``, ...) is a path-safety hazard and fails the exact path.
_ID_SEGMENT_RE = re.compile(r"^[A-Za-z0-9]+$")


def fetch_decision_lineage(db_path: Path, market_id: str) -> dict[str, str] | None:
    """Latest decision (strategies) row lineage for one market (#349).

    Returns ``{"research_id": ..., "decided_at": ...}`` for the most
    recent *live* (not superseded) strategy row of the market, or
    ``None`` when the table is absent / the query fails / no row exists.
    Superseded rows are excluded so a superseded decision never pins
    stale lineage over the live one (review P2-3, #357); rows with a
    blank research_id still return their ``decided_at`` with an empty
    ``research_id`` so the caller can classify it precisely
    (research_id_parse_failed, not no_decision_lineage). Read-only;
    any DB-level error degrades to ``None`` (caller falls back to the
    heuristic — the settlement facts above already validated the DB).
    """
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT research_id, created_at FROM strategies "
            "WHERE market_id = ? AND status != 'superseded' "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (market_id,),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if row is None:
        return None
    return {
        "research_id": str(row["research_id"] or ""),
        "decided_at": str(row["created_at"] or "").strip(),
    }


def _parse_research_id(research_id: str) -> tuple[str, str | None, str | None] | None:
    """Split a research_id into ``(run_id, candidate_key, market_id)``.

    Two lineage formats exist in the wild (both are read-only history
    here — the writer SSOTs live in ``trader/storage.py`` /
    ``trader/replay/pipeline_hooks.py``):

    - v2:  ``edge-sized-v2:<run_id>:<market_id>`` (candidate key is
      NOT in the id — the run's research dir is scanned by payload)
    - v1 legacy: ``daily-<run_id>-<candidate_key>[-t24|-t2][-<fp>]``
      (market id is NOT in the id — validated via artifact payload)

    Unknown/unwhitelisted formats return ``None`` (caller falls back).
    Path safety (review P2-1, #357): run_id and candidate_key segments
    must match ``^[A-Za-z0-9]+$`` — production shapes are compact ISO
    timestamps and 64-hex fingerprints, so anything else (``..``, ``/``,
    NUL, ...) is rejected before it can reach a filesystem join.
    """
    if research_id.startswith(_RESEARCH_ID_PREFIX):
        tail = research_id[len(_RESEARCH_ID_PREFIX) :]
        run_id, sep, market_id = tail.rpartition(":")
        if not sep or not run_id or not market_id or not _ID_SEGMENT_RE.match(run_id):
            return None
        return run_id, None, market_id
    if research_id.startswith("daily-"):
        parts = research_id[len("daily-") :].split("-")
        # run_id is a compact ISO timestamp (no dashes), candidate key
        # is mNNN; optional -t24/-t2 phase and fingerprint follow.
        if (
            len(parts) < 2
            or not parts[0]
            or not parts[1]
            or not _ID_SEGMENT_RE.match(parts[0])
            or not _ID_SEGMENT_RE.match(parts[1])
        ):
            return None
        return parts[0], parts[1], None
    return None


def _parse_ts(raw: str) -> datetime | None:
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts


def _exact_artifact(
    runs_dir: Path,
    run_id: str,
    market_id: str,
    candidate_key: str | None = None,
) -> dict[str, object] | None:
    """Locate the artifact under ``runs/<run_id>/research/`` for the
    market. When the lineage carries the candidate key (v1 legacy ids)
    the exact file is read directly; otherwise the run's research dir
    is scanned for a matching payload ``market_id`` (v2 ids carry no
    candidate key — the file name IS the candidate key). Returns the
    parsed payload dict plus path metadata, ``None`` when the
    run/artifact is missing, or ``{"ambiguous": True}`` when the scan
    matches MULTIPLE candidate files for the same market in one run
    (review P2-2, #357) — the v2 id cannot disambiguate them, so the
    caller must degrade instead of silently picking one.
    """
    research_dir = runs_dir / run_id / "research"
    try:
        if not research_dir.is_dir():
            return None
        if candidate_key is not None:
            art = research_dir / f"{candidate_key}.json"
            if not art.is_file():
                return None
            try:
                payload = json.loads(art.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
            if not isinstance(payload, dict):
                return None
            if str(payload.get("market_id", "")) != market_id:
                return None
            return {
                "path": art,
                "payload": payload,
                "researched_at_raw": str(payload.get("researched_at", "")),
            }
        matches: list[tuple[Path, dict[str, object], str]] = []
        for art in sorted(research_dir.glob("*.json")):
            try:
                payload = json.loads(art.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            if str(payload.get("market_id", "")) != market_id:
                continue
            matches.append((art, payload, str(payload.get("researched_at", ""))))
    except OSError:
        return None
    if not matches:
        return None
    if len(matches) > 1:
        return {"ambiguous": True}
    art, payload, raw_ts = matches[0]
    return {
        "path": art,
        "payload": payload,
        "researched_at_raw": raw_ts,
    }


def resolve_research_artifact(
    runs_dir: Path,
    market_id: str,
    research_id: str | None = None,
    decided_at: str | None = None,
) -> dict[str, object] | None:
    """Resolve the research artifact the decision actually used (#347/#349).

    Exact path (#349, primary): when ``research_id`` (from the DB
    strategies row — ``trader/storage.py`` writes
    ``f"edge-sized-v2:{research_run_id}:{market_id}"``) is given and
    parses, the artifact is located directly under
    ``runs/<run_id>/research/`` by payload ``market_id``. This pins the
    artifact the decision actually consumed even when a later run
    re-researched the market between decision and settlement (the
    latest-researched_at heuristic would mis-attribute evidence there).

    Fallback (#347 semantics preserved): absent strategies row
    (no_decision_lineage), blank/unparseable/unsafe research_id
    (research_id_parse_failed), missing artifact file
    (exact_artifact_missing), multiple same-market candidates in one
    run under a v2 id (exact_ambiguous), or an upper-bound violation
    (``researched_at > decided_at`` — impossible for a decision input)
    degrades to the latest-``researched_at`` heuristic with a machine
    readable ``fallback_reason``.

    EXCEPT for the upper-bound violation (review P1-1, #357): that
    failure mode means the evidence trail itself is corrupted — the
    heuristic fallback would return the very same post-decision
    artifact the exact path just rejected, re-introducing the #349
    mis-attribution. So this reason returns a dict with NO
    ``research_artifact`` path (``research_artifact: None``) and only
    the machine-readable reasons; the caller emits ``input_refs: null``
    so consumers physically cannot diff against polluted evidence.

    The returned dict always carries ``resolution``: ``"exact"`` or
    ``"fallback"``. Returns ``None`` when no artifact exists at all
    (fail closed — never fabricate). Filesystem errors never raise.
    """
    fallback_reason: str | None = None

    # --- exact lineage path (#349) ---
    if research_id is not None:
        if not str(research_id).strip():
            # Review P3-2 (#357): a present-but-blank research_id is a
            # lineage-format failure, not a missing lineage.
            fallback_reason = FALLBACK_RESEARCH_ID_PARSE_FAILED
            print(
                f"[hindsight] blank research_id for market {market_id} -> fallback",
                file=sys.stderr,
            )
            parsed = None
        else:
            parsed = _parse_research_id(str(research_id))
        if parsed is None:
            if fallback_reason is None:
                fallback_reason = FALLBACK_RESEARCH_ID_PARSE_FAILED
                print(
                    f"[hindsight] research_id unparseable for market "
                    f"{market_id}: {research_id!r} -> fallback",
                    file=sys.stderr,
                )
        else:
            run_id, cand, id_market = parsed
            if id_market is not None and id_market != market_id:
                fallback_reason = FALLBACK_RESEARCH_ID_PARSE_FAILED
                print(
                    f"[hindsight] research_id market {id_market!r} != "
                    f"requested {market_id!r} -> fallback",
                    file=sys.stderr,
                )
            else:
                hit = _exact_artifact(runs_dir, run_id, market_id, candidate_key=cand)
                if hit is None:
                    fallback_reason = FALLBACK_EXACT_ARTIFACT_MISSING
                    print(
                        f"[hindsight] exact artifact missing for market "
                        f"{market_id}: runs/{run_id}/research/ "
                        f"-> fallback",
                        file=sys.stderr,
                    )
                elif hit.get("ambiguous"):
                    fallback_reason = FALLBACK_EXACT_AMBIGUOUS
                    print(
                        f"[hindsight] ambiguous exact lineage for market "
                        f"{market_id}: multiple candidates in "
                        f"runs/{run_id}/research/ -> fallback (no guess)",
                        file=sys.stderr,
                    )
                else:
                    art = hit["path"]
                    raw_ts = str(hit["researched_at_raw"])
                    ts = _parse_ts(raw_ts)
                    decided_ts = _parse_ts(decided_at) if decided_at else None
                    # Upper-bound hardening (#349 optional item): the
                    # decision's input cannot postdate the decision. An
                    # unparseable timestamp cannot be validated — accept
                    # (parse marker below flags it) rather than degrade.
                    if ts is not None and decided_ts is not None and ts > decided_ts:
                        print(
                            f"[hindsight] WARNING upper-bound violation for "
                            f"market {market_id}: artifact "
                            f"researched_at {raw_ts} > decided_at "
                            f"{decided_at} (run {run_id}) -> fallback",
                            file=sys.stderr,
                        )
                        fallback_reason = FALLBACK_RESEARCHED_AFTER_DECISION
                        # Review P1-1 (#357): do NOT fall through to the
                        # heuristic here — the latest artifact IS the
                        # post-decision pollution that the exact path just
                        # rejected. Fail closed with no path.
                        return {
                            "resolution": "fallback",
                            "fallback_reason": FALLBACK_RESEARCHED_AFTER_DECISION,
                            "research_artifact": None,
                        }
                    else:
                        return {
                            "research_artifact": str(art.resolve()),
                            "researched_at": raw_ts,
                            "researched_at_parse": ts is not None,
                            "run_id": run_id,
                            "candidate_key": art.stem,
                            "selection_rule": "db research_id lineage (exact)",
                            "resolution": "exact",
                        }

    # --- fallback: latest researched_at heuristic (#347) ---
    if fallback_reason is None:
        fallback_reason = FALLBACK_NO_DECISION_LINEAGE
    if not runs_dir.is_dir():
        return None
    best_key: tuple | None = None
    best_payload: dict[str, object] | None = None
    try:
        for run_dir in sorted(runs_dir.iterdir()):
            research_dir = run_dir / "research"
            if not run_dir.is_dir() or not research_dir.is_dir():
                continue
            for art in sorted(research_dir.glob("*.json")):
                try:
                    payload = json.loads(art.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(payload, dict):
                    continue
                if str(payload.get("market_id", "")) != market_id:
                    continue
                raw_ts = str(payload.get("researched_at", ""))
                # Parse to datetime for cross-format ordering; bare string
                # compare misorders near-identical timestamps across formats.
                ts = _parse_ts(raw_ts)
                # Tie-break: same researched_at across runs -> later run id.
                key = (ts is not None, ts, run_dir.name, art.name)
                if best_key is None or key > best_key:
                    best_key = key
                    best_payload = {
                        "research_artifact": str(art.resolve()),
                        "researched_at": raw_ts,
                        # Explicit parse-status marker (review P3-1):
                        # when the only artifacts carry unparseable
                        # timestamps, consumers must not trust
                        # ``researched_at`` as an ordering guarantee.
                        "researched_at_parse": ts is not None,
                        "run_id": run_dir.name,
                        "candidate_key": art.stem,
                        "selection_rule": "latest_researched_at (T-2 overrides T-24)",
                        "resolution": "fallback",
                        "fallback_reason": fallback_reason,
                    }
    except OSError:
        return None
    return best_payload


def fetch_settlement_facts(db_path: Path, market_id: str) -> dict[str, object]:
    """Return the settlement facts block for one market.

    Raises no exception for a missing row: a missing row is signaled
    by returning an empty dict (fail closed upstream via exit 3).
    """
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT market_id, resolved_at, winning_outcome, source, payload_json "
            "FROM market_resolutions WHERE market_id = ?",
            (market_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {}

    facts: dict[str, object] = {
        "market_id": str(row["market_id"]),
        "winning_outcome": str(row["winning_outcome"]),
        "resolved_at": str(row["resolved_at"]),
        "source": str(row["source"]),
    }

    # Best-effort score extraction from the resolution payload (e.g. gamma
    # payloads carry "score": "2-2"). Payload shape is provider-specific;
    # absence of a score must never fail the whole block.
    try:
        payload = json.loads(str(row["payload_json"]))
        if isinstance(payload, dict):
            score = payload.get("score")
            if isinstance(score, str) and score.strip():
                facts["score"] = score.strip()
    except (json.JSONDecodeError, TypeError):
        pass

    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic settlement facts for hindsight envelopes (#333)"
    )
    parser.add_argument("--market-id", required=True, help="Polymarket market id")
    parser.add_argument(
        "--db",
        default=str(PROJECT_ROOT / "data" / "trader.db"),
        help="path to trader.db (default: data/trader.db)",
    )
    parser.add_argument(
        "--runs-dir",
        default=str(PROJECT_ROOT / "runs"),
        help="repo runs/ dir for research artifact lookup (default: runs/)",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.is_file():
        print(
            json.dumps({"error": "db_not_found", "db": str(db_path)}),
            file=sys.stderr,
        )
        return EXIT_USAGE

    try:
        facts = fetch_settlement_facts(db_path, args.market_id)
    except sqlite3.Error as exc:
        # DB-level failure (corrupt file, lock, etc.). Undefined exit-1
        # tracebacks would leave the orchestrating LLM without a branch
        # rule — route everything to EXIT_USAGE so "non-zero => no spawn"
        # holds unconditionally (#333 review P2-1).
        print(
            json.dumps({"error": "db_error", "detail": str(exc)}),
            file=sys.stderr,
        )
        return EXIT_USAGE

    if not facts:
        print(
            json.dumps({"error": "no_resolution", "market_id": args.market_id}),
            file=sys.stderr,
        )
        return EXIT_NO_RESOLUTION

    # #347/#349: research artifact input ref (absolute repo path).
    # #349: the DB strategies row carries exact lineage
    # (research_id = "edge-sized-v2:<run_id>:<market_id>"); resolve
    # exactly from it first, degrading to the latest-researched_at
    # heuristic with a machine readable fallback_reason. Missing
    # runs/ or a missing artifact is NOT a spawn blocker — settlement
    # facts (above) are the gate — but the payload must say so
    # explicitly so the specialist fails the evidence diff closed
    # instead of guessing a path.
    lineage = fetch_decision_lineage(db_path, args.market_id)
    artifact = resolve_research_artifact(
        Path(args.runs_dir),
        args.market_id,
        research_id=lineage["research_id"] if lineage else None,
        decided_at=lineage["decided_at"] if lineage else None,
    )
    if artifact is not None and artifact.get("research_artifact"):
        facts["input_refs"] = artifact
    elif artifact is not None:
        # Resolved-but-pathless fallback (review P1-1, #357): the only
        # evidence trail is polluted (researched_after_decision) — emit
        # null with the machine-readable reason; resolution kept so the
        # exact/fallback statistics stay observable.
        facts["input_refs"] = None
        facts["input_refs_reason"] = artifact["fallback_reason"]
        facts["input_refs_resolution"] = artifact["resolution"]
    else:
        facts["input_refs"] = None
        facts["input_refs_reason"] = INPUT_REFS_REASON_NO_ARTIFACT

    json.dump(facts, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
