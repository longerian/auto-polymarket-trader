"""Issue #236 PR-C: decision-time capture wiring.

Aggregates the exact decision-time artifacts (envelope, prompt,
config, snapshots, retrieval evidence, frozen outputs) into an
immutable :class:`~trader.replay.contract.BundleStore` bundle per
``(market_id, decision_phase, occurrence/lineage)``.

Design contract (issue #236 §二 + PR-C plan, #236 comment 5697467271):

- **capture never blocks the trading path**: every public capture
  entry point swallows its own failure and records a readiness
  reason instead (fail-open to PARTIAL classification); only
  :meth:`DecisionTimeCapture.finalize` raises, and callers on the
  hot path use :meth:`safe_finalize` which returns a structured
  result instead;
- **exact bytes only**: every artifact is captured as the exact
  bytes that were (or will be) consumed/produced at decision time —
  envelopes and prompts are captured *before* dispatch, outputs
  *immediately* after validation, snapshots as the frozen payload;
- **retrieval evidence** (issue §2.3): content-addressed blobs under
  ``inputs/context/`` with query/URL/fetched_at metadata and an
  explicit ``capture_level``; secrets are rejected by pattern;
- **settlement labels are physically isolated** (issue §2.2): labels
  never live inside the write-once bundle — they are appended to a
  separate per-bundle label chain outside the bundles directory,
  and appending never rewrites bundle bytes.

This module does NOT touch selection, edge, sizing, risk or
execution behavior — it is a passive observer of the pipeline.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.replay.contract import (
    BundleConflictError,
    BundleFileEntry,
    BundleStore,
    BundleVerificationError,
    CalibrationRef,
    CounterfactualRef,
    FeatureSnapshotRef,
    ForecastRef,
    ModelProvenance,
    ReplayBundleManifestV1,
    SnapshotRef,
    sha256_bytes,
    validate_bundle_id,
)

logger = logging.getLogger(__name__)

#: reason-code label reused by the gate-state invariant (kept in
#: sync with ``readiness.GATE_STATE_MISSING_FOR_EXACT``; imported
#: lazily-free literal to avoid a module-level cycle — the SSOT
#: remains ``trader.replay.readiness``).
GATE_STATE_MISSING_FOR_EXACT_LABEL = "gate_state_missing_for_exact"

#: Sub-directory (inside the store root, OUTSIDE ``bundles/``-style
#: bundle dirs) holding the per-bundle settlement label chains.
LABELS_DIRNAME = ".labels"

_BUNDLE_ID_SANITIZE = re.compile(r"[^A-Za-z0-9_-]+")

#: Naive secret sniffing for retrieval payloads (issue §2.3: never
#: persist API keys / cookies / auth material). Deliberately
#: conservative — a hit rejects the blob with a reason, it does not
#: crash the pipeline.
_SECRET_KEY_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|cookie)\s*[:=]\s*\S+"),
    # #236 review P2-5: broader conservative patterns
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    # JWT: three base64url segments starting with the canonical
    # {"alg": ...} header prefix
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)aws[_-]?(secret[_-]?)?access[_-]?key\s*[:=]\s*\S+"),
)

#: Values that must never be persisted into a retrieval blob.
FORBIDDEN_RETRIEVAL_KEYS = frozenset(
    {"api_key", "apikey", "authorization", "cookie", "token", "secret"}
)


def _utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


def derive_bundle_id(
    *, phase: str, market_id: str, lineage_key: str, attempt: int = 1
) -> str:
    """Build a contract-legal bundle id from decision identity."""
    slug = _BUNDLE_ID_SANITIZE.sub("-", f"{market_id}-{lineage_key}")
    slug = slug.strip("-") or "unknown"
    bundle_id = f"{phase}-{slug}-a{attempt}"
    return validate_bundle_id(bundle_id[:120])


def _entry(path: str, data: bytes) -> BundleFileEntry:
    return BundleFileEntry(
        path=path, bytes=len(data), sha256=sha256_bytes(data)
    )


@dataclass
class CaptureProblem:
    """One failed/missing capture component (readiness reason)."""

    reason_code: str
    detail: str


@dataclass
class CaptureResult:
    """Outcome of a (safe) finalize attempt."""

    ok: bool
    bundle_id: str
    problems: list[CaptureProblem] = field(default_factory=list)
    bundle_dir: str | None = None

    def __bool__(self) -> bool:  # pragma: no cover - convenience
        return self.ok


class DecisionTimeCapture:
    """Aggregates one decision's exact artifacts into a bundle.

    Usage (wiring layer)::

        cap = DecisionTimeCapture(
            store=store, market_id=..., phase="T24",
            lineage_key=..., decision_at=..., decision_cutoff=...,
            research_regime=..., repo_sha=...,
        )
        cap.capture_envelope(envelope_bytes)
        cap.capture_prompt_template(prompt_bytes)
        ...
        result = cap.safe_finalize()   # never raises
    """

    def __init__(
        self,
        *,
        store: BundleStore,
        market_id: str,
        phase: str,  # "T24" | "T2"
        lineage_key: str,
        decision_at: str,
        decision_cutoff: str,
        research_regime: str,
        repo_sha: str,
        fixture_id: str | None = None,
        workflow_id: str | None = None,
        run_id: str | None = None,
        candidate_key: str | None = None,
        attempt: int = 1,
        capture_level: str | None = None,
    ) -> None:
        if phase not in ("T24", "T2"):
            raise ValueError(f"phase must be T24 or T2: {phase!r}")
        # #249 R2 P1-1 (unknown_as_partial): an UNSPECIFIED capture
        # level can never upgrade to ``exact`` — unknown/legacy data
        # degrades fail-closed to ``assembled_partial``. ``exact`` is
        # the explicit, controlled entry point reserved for the
        # future post-gate builder (PR-C2, TODO #236) that captures
        # the exact gate-consumed state.
        if capture_level is None:
            capture_level = "assembled_partial"
        if capture_level not in ("exact", "assembled_partial"):
            raise ValueError(
                f"capture_level must be exact or assembled_partial: "
                f"{capture_level!r}"
            )
        if not re.fullmatch(r"[0-9a-f]{40}", repo_sha):
            # capture proceeds; finalize records the reason instead of
            # crashing the caller (fail-open to PARTIAL).
            self._problems: list[CaptureProblem] = [
                CaptureProblem(
                    reason_code="missing_model_provenance",
                    detail=f"repo_sha not a 40-hex git sha: {repo_sha!r}",
                )
            ]
            repo_sha = "0" * 40  # placeholder; blocks FULL readiness
        else:
            self._problems = []
        self.store = store
        self.bundle_id = derive_bundle_id(
            phase=phase,
            market_id=market_id,
            lineage_key=lineage_key,
            attempt=attempt,
        )
        self._manifest_kwargs: dict[str, Any] = dict(
            bundle_id=self.bundle_id,
            lineage_key=lineage_key,
            market_id=market_id,
            fixture_id=fixture_id,
            workflow_id=workflow_id,
            run_id=run_id,
            candidate_key=candidate_key,
            phase=phase,
            decision_at=decision_at,
            decision_cutoff=decision_cutoff,
            research_regime=research_regime,
            repo_sha=repo_sha,
            capture_level=capture_level,
        )
        self._files: dict[str, bytes] = {}
        self._finalized = False

    # ------------------------------------------------------------------
    # capture entry points — all fail-open (record reason, never raise)
    # ------------------------------------------------------------------

    def _record(self, reason_code: str, detail: str) -> None:
        self._problems.append(
            CaptureProblem(reason_code=reason_code, detail=detail)
        )

    def record_problem(self, reason_code: str, detail: str) -> None:
        """Record a readiness problem from a wiring layer (#236 P0-1).

        Lets the pipeline hooks report sidecar-resolution failures
        (e.g. no matching dispatch-capture directory) as first-class
        readiness reasons instead of silently guessing a sidecar.
        """
        self._record(reason_code, detail)
        logger.warning(
            "capture %s: %s: %s", self.bundle_id, reason_code, detail
        )

    def _put(self, path: str, data: bytes) -> bool:
        if self._finalized:
            self._record(
                "evidence_binding_failed", f"capture after finalize: {path}"
            )
            return False
        if path in self._files:
            if self._files[path] == data:
                return True  # idempotent re-capture
            self._record(
                "hash_mismatch",
                f"conflicting bytes re-captured for {path}",
            )
            return False
        self._files[path] = data
        return True

    def capture_t2_evidence(self, path: str, data: bytes) -> bool:
        """Bind a T-2 phase evidence artifact (#281 PR-B; #284 P3-2).

        Public typed entry for the T-2 wiring layer: producer-request
        bytes, producer-request identity and probability-revision
        evidence land under ``inputs/t2-*`` — callers no longer touch
        the private ``_put``.
        """
        if not path.startswith("inputs/t2-"):
            self._record(
                "evidence_binding_failed",
                f"capture_t2_evidence path outside inputs/t2-*: {path!r}",
            )
            return False
        return self._put(path, data)

    def capture_envelope(self, envelope_bytes: bytes) -> bool:
        """Exact producer envelope bytes (pre-dispatch)."""
        if not self._put("inputs/producer-envelope.bin", envelope_bytes):
            return False
        if not envelope_bytes:
            self._record("missing_envelope", "envelope bytes empty")
            return False
        return True

    def capture_prompt_template(self, prompt_bytes: bytes) -> bool:
        if not self._put("inputs/prompt-template.bin", prompt_bytes):
            return False
        if not prompt_bytes:
            self._record("missing_prompt_bytes", "prompt bytes empty")
            return False
        return True

    def capture_research_schema(self, schema_bytes: bytes) -> bool:
        return self._put("inputs/research-schema.json", schema_bytes)

    def capture_decision_config(self, config_bytes: bytes) -> bool:
        return self._put("inputs/decision-config.json", config_bytes)

    def capture_strategy_definition(self, definition_bytes: bytes) -> bool:
        return self._put("inputs/strategy-definition.json", definition_bytes)

    def capture_sizing(self, sizing_bytes: bytes) -> bool:
        return self._put("inputs/sizing.json", sizing_bytes)

    def capture_account_risk_snapshot(self, risk_bytes: bytes) -> bool:
        return self._put("inputs/account-risk-snapshot.json", risk_bytes)

    def capture_calibration(
        self, *, version: str, payload: bytes
    ) -> bool:
        if not self._put("inputs/calibration.json", payload):
            return False
        self._calibration = (version, sha256_bytes(payload))
        return True

    def capture_market_snapshot(
        self, *, snapshot_id: int | str, payload: bytes
    ) -> bool:
        """Frozen decision-time market snapshot (exact payload)."""
        if not self._put("inputs/market-snapshot.json", payload):
            return False
        if not payload:
            self._record(
                "missing_market_snapshot", "market snapshot payload empty"
            )
            return False
        self._market_snapshot = (snapshot_id, sha256_bytes(payload))
        return True

    def capture_feature_snapshot(
        self, *, payload: bytes, build_status: str
    ) -> bool:
        """PIT feature snapshot; ``build_status`` per issue §2.1
        (``build_failed`` never counts as Gate-0 consumption)."""
        if build_status not in ("ok", "build_failed", "partial"):
            raise ValueError(f"invalid build_status: {build_status!r}")
        if not self._put("inputs/football-feature-snapshot.json", payload):
            return False
        self._feature_snapshot = (build_status, sha256_bytes(payload))
        if build_status != "ok":
            self._record(
                "feature_snapshot_build_failed",
                f"feature snapshot build_status={build_status}",
            )
        return True

    def capture_retrieval(
        self,
        *,
        content: bytes,
        query: str | None = None,
        url: str | None = None,
        tool: str | None = None,
        fetched_at: str | None = None,
        capture_level: str = "full_content",
        meta: dict[str, Any] | None = None,
    ) -> bool:
        """Freeze retrieval evidence actually fed to the producer.

        Issue §2.3: exact bytes of what entered the model context,
        content-addressed under ``inputs/context/`` with metadata.

        #259 final-review P1-4: the envelope ``context_manifest`` is
        deliberately NOT captured through this method — a references-
        only manifest is not retrieval content (see
        :meth:`capture_context_manifest`). Only real retrieval bytes
        (producer-session capture, TODO(#236) PR-C3) belong here.
        """
        if capture_level not in ("full_content", "excerpt", "search_result"):
            raise ValueError(f"invalid capture_level: {capture_level!r}")
        if not content:
            self._record(
                "missing_retrieval_content", "retrieval content empty"
            )
            return False
        lowered = {k.lower() for k in (meta or {})}
        if lowered & FORBIDDEN_RETRIEVAL_KEYS:
            self._record(
                "missing_retrieval_content",
                "retrieval meta carries forbidden secret-bearing keys",
            )
            return False
        # #236 review P2-5: FULL scan — the previous 64KB head-only
        # truncation let a secret past byte 65536 slip through; a hit
        # still only rejects the blob (never crashes the pipeline).
        text = content.decode("utf-8", "replace")
        for pattern in _SECRET_KEY_PATTERNS:
            if pattern.search(text):
                self._record(
                    "missing_retrieval_content",
                    "retrieval content matches secret pattern; refused",
                )
                return False
        digest = sha256_bytes(content)
        manifest_meta = {
            "query": query,
            "url": url,
            "tool": tool,
            "fetched_at": fetched_at,
            "capture_level": capture_level,
            "sha256": digest,
            "bytes": len(content),
        }
        if meta:
            manifest_meta["meta"] = {
                k: v
                for k, v in meta.items()
                if k.lower() not in FORBIDDEN_RETRIEVAL_KEYS
            }
        blob_path = f"inputs/context/{digest[:2]}/{digest}.bin"
        ok = self._put(blob_path, content)
        desc_path = f"inputs/context/{digest[:2]}/{digest}.json"
        self._put(desc_path, json.dumps(manifest_meta, sort_keys=True).encode())
        if not ok:
            self._record(
                "missing_retrieval_content",
                f"retrieval blob write failed: {digest[:12]}",
            )
            return False
        return True

    def capture_gate_state(self, payload: bytes) -> bool:
        """Freeze the exact gate-consumed state (post-gate builder).

        #236 PR-C3 (P0-2): the post-gate exact builder captures the
        exact sizing/risk-gate state the decision actually consumed
        (orders_today, risk caps, exposures, breaker / risk-gate
        outcomes, commitment-recovery flag, sized order) at the
        decision-path exit point — the values are serialized at the
        consumption point inside the SAME synchronous decision call,
        never re-derived after the fact (the #259 R1 P1-3 lesson:
        reconstruction must never impersonate decision-time capture).
        ``capture_level=exact`` is only legal with this evidence
        bound (see :meth:`mark_postgate_exact` and the contract-level
        ``inputs/gate-state.json`` verification).
        """
        if not payload:
            # journal-only refusal (#236 PR-C3): the caller (the
            # finalize wrapper) journals ``gate_state_missing_for_exact``;
            # recording a FATAL problem here would lose the whole bundle
            # over a degradable capture gap — the honest degradation is
            # "stays assembled_partial", never "no bundle at all".
            return False
        if not self._put("inputs/gate-state.json", payload):
            return False
        self._gate_state_captured = True
        return True

    def mark_postgate_exact(
        self, gate_state: dict[str, Any] | bytes
    ) -> bool:
        """One-way upgrade to ``capture_level=exact`` (post-gate).

        Requires the gate-consumed state evidence; without it the
        capture stays ``assembled_partial`` (honest degradation — a
        fake FULL is never published). One-way: once exact, always
        exact (and the gate-state bytes are write-once like every
        other artifact).
        """
        if self._finalized:
            self._record(
                "evidence_binding_failed",
                "mark_postgate_exact after finalize",
            )
            return False
        payload = (
            gate_state
            if isinstance(gate_state, bytes)
            else json.dumps(gate_state, sort_keys=True).encode()
        )
        # #236 PR-C3 review P2: validate the payload structure with
        # the SAME SSOT validator the verify leg uses BEFORE switching
        # the capture to exact — a non-empty but malformed gate-state
        # (wrong shape / missing the fields the gates consumed) must
        # degrade honestly to assembled_partial + journal (via the
        # finalize wrapper's gate_state_missing_for_exact), NEVER
        # sink the whole bundle at verify time. Nothing is written
        # and no problem is recorded here: recording would make the
        # strict finalize fatal and lose the bundle over a degradable
        # capture gap.
        from trader.replay.contract import validate_gate_state_payload

        if validate_gate_state_payload(payload):
            logger.warning(
                "mark_postgate_exact: malformed gate-state refused — "
                "bundle stays assembled_partial (#236 PR-C3 P2)"
            )
            return False
        if not self.capture_gate_state(payload):
            return False
        self._manifest_kwargs["capture_level"] = "exact"
        return True

    def capture_context_manifest(self, content: bytes) -> bool:
        """Freeze the envelope's context manifest (references-only).

        #259 final-review P1-4: a context manifest is a REFERENCE
        LIST (queries/ids/tools), not retrieval content — it must
        never be registered as ``retrieval_refs`` evidence, because
        readiness's ``has_retrieval_content`` then means "real
        retrieval bytes that entered the producer context exist".
        Frozen here as its own content-addressed artifact instead;
        producer-session retrieval bytes stay TODO(#236) PR-C3.
        """
        if not content:
            return False
        digest = sha256_bytes(content)
        return self._put(
            f"inputs/context-manifest/{digest[:2]}/{digest}.json", content
        )

    # ---------------- outputs (frozen at validation time) -------------

    def capture_raw_producer_response(self, raw: bytes) -> bool:
        """Exact spawn stdout bytes (#236 PR-C2: wired via the
        write-once dispatch sidecar ``raw-producer-response.bin``;
        size-capped to excerpt with the degradation journaled)."""
        return self._put("outputs/raw-producer-response.bin", raw)

    def capture_validated_research(self, research_bytes: bytes) -> bool:
        return self._put("outputs/validated-research.json", research_bytes)

    def capture_strategy_plan(self, plan_bytes: bytes) -> bool:
        # #236 PR-C2: the exact plan bytes are frozen at the production
        # write points via ``persist_strategy_plan_capture``; per-market
        # bundle binding is deferred to PR-C3 (T2 bundle assembly).
        return self._put("outputs/strategy-plan.json", plan_bytes)

    def capture_delegation_receipt(self, receipt_bytes: bytes) -> bool:
        # #236 PR-C2: wired — the terminal ledger record of the winning
        # (dispatch_id, attempt) is bound into the bundle at assembly.
        return self._put("outputs/delegation-receipt.json", receipt_bytes)

    def capture_forecast(self, forecast_bytes: bytes) -> bool:
        """Frozen forecast row (p_raw/p_calibrated/quotes/spread/fees)."""
        return self._put("outputs/forecast.json", forecast_bytes)

    def capture_counterfactuals(self, cf_bytes: bytes) -> bool:
        return self._put("outputs/counterfactuals.json", cf_bytes)

    def capture_model_provenance(
        self,
        *,
        requested_model: str,
        effective_model: str,
        fallback_used: bool,
        attempt: int,
        fallback_reason: str | None = None,
        dispatch_id: str | None = None,
        session_id: str | None = None,
        sampling: dict[str, Any] | None = None,
    ) -> bool:
        normalized_sampling = {
            k: ("provider_default" if v is None else v)
            for k, v in (sampling or {}).items()
        }
        prompt = self._files.get("inputs/prompt-template.bin")
        envelope = self._files.get("inputs/producer-envelope.bin")
        if prompt is None or envelope is None:
            self._record(
                "missing_model_provenance",
                "model provenance set before prompt/envelope capture",
            )
            return False
        self._model_provenance = ModelProvenance(
            requested_model=requested_model,
            effective_model=effective_model,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            attempt=attempt,
            dispatch_id=dispatch_id,
            session_id=session_id,
            prompt_sha256=sha256_bytes(prompt),
            envelope_sha256=sha256_bytes(envelope),
            sampling=normalized_sampling,
        )
        return True

    # ------------------------------------------------------------------
    # finalize
    # ------------------------------------------------------------------

    def _required_invariants(self) -> list[CaptureProblem]:
        """Everything the strict manifest demands at finalize time."""
        problems: list[CaptureProblem] = list(self._problems)

        def need_bytes(path: str, reason: str) -> bytes | None:
            data = self._files.get(path)
            if data is None:
                problems.append(
                    CaptureProblem(
                        reason_code=reason, detail=f"missing {path}"
                    )
                )
            return data

        need_bytes("inputs/producer-envelope.bin", "missing_envelope")
        need_bytes("inputs/prompt-template.bin", "missing_prompt_bytes")
        need_bytes("inputs/research-schema.json", "missing_strategy_identity")
        need_bytes(
            "inputs/decision-config.json", "missing_strategy_identity"
        )
        need_bytes(
            "inputs/strategy-definition.json", "missing_strategy_identity"
        )
        need_bytes("inputs/sizing.json", "missing_sizing_risk_identity")
        need_bytes(
            "inputs/account-risk-snapshot.json",
            "missing_sizing_risk_identity",
        )
        need_bytes("outputs/validated-research.json", "evidence_binding_failed")
        if getattr(self, "_calibration", None) is None:
            problems.append(
                CaptureProblem(
                    reason_code="missing_strategy_identity",
                    detail="calibration not captured",
                )
            )
        if getattr(self, "_market_snapshot", None) is None:
            problems.append(
                CaptureProblem(
                    reason_code="missing_market_snapshot",
                    detail="market snapshot not captured",
                )
            )
        else:
            need_bytes(
                "inputs/market-snapshot.json", "missing_market_snapshot"
            )
        if getattr(self, "_model_provenance", None) is None:
            problems.append(
                CaptureProblem(
                    reason_code="missing_model_provenance",
                    detail="model provenance not captured",
                )
            )
        forecast = need_bytes("outputs/forecast.json", "hash_mismatch")
        if forecast is None:
            problems.append(
                CaptureProblem(
                    reason_code="missing_counterfactual_rows",
                    detail="forecast payload not captured",
                )
            )
        need_bytes(
            "outputs/counterfactuals.json", "missing_counterfactual_rows"
        )
        # #236 PR-C3: ``capture_level=exact`` is only legal with the
        # gate-consumed state evidence bound — fail-closed at strict
        # finalize (safe_finalize journals
        # ``gate_state_missing_for_exact`` and the bundle either
        # degrades honestly or is not published).
        if self._manifest_kwargs["capture_level"] == "exact" and not getattr(
            self, "_gate_state_captured", False
        ):
            problems.append(
                CaptureProblem(
                    reason_code=GATE_STATE_MISSING_FOR_EXACT_LABEL,
                    detail=(
                        "capture_level=exact requires the gate-consumed "
                        "state evidence (inputs/gate-state.json) — "
                        "refusing to publish a fake FULL (#236 PR-C3)"
                    ),
                )
            )
        return problems

    def _build_manifest(self) -> ReplayBundleManifestV1:
        files = [
            _entry(path, data)
            for path, data in sorted(self._files.items())
        ]
        cal_version, cal_sha = self._calibration  # type: ignore[misc]
        snap_id, snap_sha = self._market_snapshot  # type: ignore[misc]
        kwargs = dict(self._manifest_kwargs)
        kwargs.update(
            model_provenance=self._model_provenance,
            market_snapshot=SnapshotRef(
                snapshot_id=snap_id,
                payload_path="inputs/market-snapshot.json",
                sha256=snap_sha,
            ),
            forecast=ForecastRef(
                payload_path="outputs/forecast.json",
                sha256=sha256_bytes(
                    self._files["outputs/forecast.json"]
                ),
            ),
            counterfactuals=CounterfactualRef(
                payload_path="outputs/counterfactuals.json",
                sha256=sha256_bytes(
                    self._files["outputs/counterfactuals.json"]
                ),
            ),
            producer_envelope=_entry(
                "inputs/producer-envelope.bin",
                self._files["inputs/producer-envelope.bin"],
            ),
            prompt_template=_entry(
                "inputs/prompt-template.bin",
                self._files["inputs/prompt-template.bin"],
            ),
            research_schema=_entry(
                "inputs/research-schema.json",
                self._files["inputs/research-schema.json"],
            ),
            decision_config=_entry(
                "inputs/decision-config.json",
                self._files["inputs/decision-config.json"],
            ),
            strategy_definition=_entry(
                "inputs/strategy-definition.json",
                self._files["inputs/strategy-definition.json"],
            ),
            calibration=CalibrationRef(
                version=cal_version,
                payload_path="inputs/calibration.json",
                sha256=cal_sha,
            ),
            sizing=_entry(
                "inputs/sizing.json", self._files["inputs/sizing.json"]
            ),
            account_risk_snapshot=_entry(
                "inputs/account-risk-snapshot.json",
                self._files["inputs/account-risk-snapshot.json"],
            ),
            validated_research=_entry(
                "outputs/validated-research.json",
                self._files["outputs/validated-research.json"],
            ),
            feature_snapshot=None,
            retrieval_refs=[
                _entry(p, d)
                for p, d in sorted(self._files.items())
                if p.startswith("inputs/context/") and p.endswith(".bin")
            ],
            files=files,
            created_at=_utc_now_iso(),
            finalized_at=_utc_now_iso(),
        )
        if getattr(self, "_feature_snapshot", None) is not None:
            fstatus, fsha = self._feature_snapshot  # type: ignore[misc]
            kwargs["feature_snapshot"] = FeatureSnapshotRef(
                payload_path="inputs/football-feature-snapshot.json",
                sha256=fsha,
                build_status=fstatus,
            )
        return ReplayBundleManifestV1(**kwargs)

    def finalize(self) -> Path:
        """Strict finalize — raises on any missing invariant.

        Callers on the trading path should use :meth:`safe_finalize`.
        """
        problems = self._required_invariants()
        fatal = [p for p in problems if not _is_nonfatal(p)]
        if fatal:
            raise BundleVerificationError(
                f"capture {self.bundle_id}: missing required artifacts: "
                + "; ".join(f"{p.reason_code}({p.detail})" for p in fatal)
            )
        manifest = self._build_manifest()
        path = self.store.finalize(manifest, self._files)
        self._finalized = True
        return path

    def safe_finalize(self) -> CaptureResult:
        """Never-raises finalize for the hot path.

        Missing artifacts record readiness reason codes (the bundle
        simply is not finalized → downstream readiness audit reports
        the lineage as PARTIAL/NON_REPLAYABLE), exactly as required
        by "capture never blocks the trading path".
        """
        try:
            path = self.finalize()
            return CaptureResult(
                ok=True, bundle_id=self.bundle_id, bundle_dir=str(path)
            )
        except (
            BundleVerificationError,
            BundleConflictError,
            ValueError,
            OSError,
        ) as exc:
            detail = str(exc)
            code = "evidence_binding_failed"
            for candidate_code in (
                "missing_envelope",
                "missing_prompt_bytes",
                "missing_market_snapshot",
                "missing_model_provenance",
                "missing_counterfactual_rows",
                "hash_mismatch",
                GATE_STATE_MISSING_FOR_EXACT_LABEL,
            ):
                if candidate_code in detail:
                    code = candidate_code
                    break
            return CaptureResult(
                ok=False,
                bundle_id=self.bundle_id,
                problems=(
                    # #249 R1 P1-5: surface EVERY recorded readiness
                    # problem (wiring-layer reason codes like
                    # dispatch_capture_dir_not_found) alongside the
                    # finalize exception — the durable failure journal
                    # must carry the precise reason codes.
                    list(self._problems)
                    + [
                        CaptureProblem(
                            reason_code=code, detail=detail
                        )
                    ]
                ),
            )


def _is_nonfatal(problem: CaptureProblem) -> bool:
    """Problems that do not block strict finalize.

    A feature-snapshot build failure is recorded but must not block
    the bundle (the snapshot ref carries build_status explicitly and
    Gate-0 accounting refuses to count it as consumption).
    """
    return problem.reason_code == "feature_snapshot_build_failed"


# ----------------------------------------------------------------------
# Settlement labels — physically isolated append-only chains (§2.2)
# ----------------------------------------------------------------------


class SettlementLabelError(RuntimeError):
    pass


def _label_chain_dir(store_root: Path, bundle_id: str) -> Path:
    return store_root / LABELS_DIRNAME / validate_bundle_id(bundle_id)


def append_settlement_label(
    store_root: str | Path,
    bundle_id: str,
    label: dict[str, Any],
    *,
    idempotent: bool = False,
) -> Path | None:
    """Append one settlement label for a published bundle.

    The label lives OUTSIDE the write-once bundle, in
    ``<store_root>/.labels/<bundle_id>/label-<n>.json``. Each label
    records the sha256 of the previous label (hash chain); rewriting
    or reordering is impossible because files are created with
    ``O_CREAT | O_EXCL`` and sequence numbers are monotonic.

    #249 R1 P1-4: with ``idempotent=True`` a label carrying the
    exact same ``settled_ids`` mapping as an existing label in the
    chain is SKIPPED (returns None) — a retried settlement of the
    same ids never appends a duplicate label. Callers must only
    reach this AFTER the settlement transactions committed.
    """
    root = Path(store_root)
    chain_dir = _label_chain_dir(root, bundle_id)
    chain_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(
        (p for p in chain_dir.iterdir() if _LABEL_RE.match(p.name)),
        key=lambda p: int(_LABEL_RE.match(p.name).group(1)),  # type: ignore[union-attr]
    )
    prev_sha: str | None = None
    existing_docs: list[dict[str, Any]] = []
    if existing:
        for _p in existing:
            existing_docs.append(json.loads(_p.read_bytes()))
        prev = existing[-1]
        prev_sha = hashlib.sha256(prev.read_bytes()).hexdigest()
        if existing_docs[-1].get("next") is not None:
            raise SettlementLabelError(
                f"label chain integrity broken at {prev.name}"
            )
    if idempotent and label.get("settled_ids") is not None:
        for doc in existing_docs:
            if doc.get("label", {}).get("settled_ids") == label.get(
                "settled_ids"
            ):
                # exact settled-id set already labeled — skip
                return None
    seq = len(existing) + 1
    doc = {
        "schema_version": 1,
        "bundle_id": bundle_id,
        "previous_label_sha256": prev_sha,
        "label": label,
        "appended_at": _utc_now_iso(),
    }
    body = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    path = chain_dir / f"label-{seq:04d}.json"
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        os.write(fd, body)
    finally:
        os.close(fd)
    return path


_LABEL_RE = re.compile(r"^label-(\d{4})\.json$")


def verify_settlement_labels(
    store_root: str | Path, bundle_id: str
) -> list[dict[str, Any]]:
    """Verify a label chain: strict sequence + hash linkage."""
    chain_dir = _label_chain_dir(Path(store_root), bundle_id)
    if not chain_dir.is_dir():
        # #236 review P3: never leak a bare FileNotFoundError from the
        # missing-directory case — it is a chain-integrity fact.
        raise SettlementLabelError(
            f"label chain directory missing for bundle {bundle_id}"
        )
    labels: list[dict[str, Any]] = []
    prev_sha: str | None = None
    for i, path in enumerate(
        sorted(
            (p for p in chain_dir.iterdir() if _LABEL_RE.match(p.name)),
            key=lambda p: int(_LABEL_RE.match(p.name).group(1)),  # type: ignore[union-attr]
        ),
        start=1,
    ):
        if path.name != f"label-{i:04d}.json":
            raise SettlementLabelError(f"gap in label chain at {path.name}")
        raw = path.read_bytes()
        doc = json.loads(raw)
        if doc.get("previous_label_sha256") != prev_sha:
            raise SettlementLabelError(
                f"label chain hash mismatch at {path.name}"
            )
        prev_sha = hashlib.sha256(raw).hexdigest()
        labels.append(doc)
    return labels
