"""Issue #287: config-driven K3 metadata model_ref regression tests.

The production primary for polymarket-specialist switched from
``kimi/k3`` to ``kimi/kimi-for-coding`` on 2026-09-20. The delegation
envelope ``model_ref`` and ledger ``requested_model`` are METADATA
ONLY and must follow ``[k3_specialists].model_ref`` from config —
never a hardcoded constant — while the spawn iron rule stays: the ref
is NEVER passed as a spawn ``model`` parameter (spawn passes agentId
only; the executed model is decided by the OpenClaw agent config).
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from trader.config import K3SpecialistsConfig
from trader.delegation import (
    K3_MODEL_REF,
    KIMI_FOR_CODING_MODEL_REF,
    DelegationStatus,
    FallbackLayer,
    default_ledger_path,
    parse_ledger,
    resolve_k3_model_ref,
)
from trader.k3_dispatch import (
    candidate_has_valid_delegation_receipt,
    delegate_t24_candidate,
)


def _valid_research_payload(market_id: str) -> dict[str, object]:
    return {
        "market_id": market_id,
        "researched_at": "2026-08-25T00:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side favored",
                "source_url": "https://example.com/x",
                "source_name": "example",
                "published_at": "2026-08-25T00:00:00Z",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away side may steal a point",
        "summary": "home favored on form",
    }


def _candidate(market_id: str = "market-1", key: str = "epl-a-b"):
    from trader.daily import DailyCandidate

    kickoff = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id=market_id,
        event_id="event-1",
        question=f"Will {key} home team win?",
        competition="EPL",
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


class _WritingSpawn:
    """Spawn stub: records call kwargs, writes the staged artifact."""

    def __init__(self, payload: str, effective_model: str):
        self.payload = payload
        self.effective_model = effective_model
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        self.calls.append(
            {
                "task_id": task_id,
                "message_path": str(message_path),
                "model_override": kwargs.get("model_override"),
            }
        )
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(self.payload, encoding="utf-8")
        return SimpleNamespace(
            returncode=0,
            effective_model=self.effective_model,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={},
        )


def test_config_schema_default_is_kimi_for_coding() -> None:
    # Schema default matches production since 2026-09-20.
    assert K3SpecialistsConfig().model_ref == "kimi/kimi-for-coding"
    # The repo config must parse and carry the same explicit value.
    from trader.config import load_config

    repo_root = Path(__file__).resolve().parent.parent
    cfg = load_config(repo_root / "config.toml")
    assert cfg.k3_specialists.model_ref == "kimi/kimi-for-coding"


def test_resolve_k3_model_ref_follows_config_and_falls_back() -> None:
    cfg = SimpleNamespace(
        k3_specialists=K3SpecialistsConfig(model_ref="kimi/custom-ref")
    )
    assert resolve_k3_model_ref(cfg) == "kimi/custom-ref"
    # schema default resolves through the same path
    default_cfg = SimpleNamespace(k3_specialists=K3SpecialistsConfig())
    assert resolve_k3_model_ref(default_cfg) == KIMI_FOR_CODING_MODEL_REF
    # config object predating the field -> legacy constant fallback
    legacy = SimpleNamespace(
        k3_specialists=SimpleNamespace(enabled=True, t24_research=True)
    )
    assert resolve_k3_model_ref(legacy) == K3_MODEL_REF
    # no config at all -> legacy constant fallback
    assert resolve_k3_model_ref(None) == K3_MODEL_REF


def test_delegate_envelope_and_ledger_follow_configured_model_ref(
    tmp_path: Path,
) -> None:
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")),
        KIMI_FOR_CODING_MODEL_REF,
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        model_ref=KIMI_FOR_CODING_MODEL_REF,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    # ledger requested_model follows the config value, not the constant
    assert record.requested_model == KIMI_FOR_CODING_MODEL_REF
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", "run-1"))
    assert all(
        r.requested_model == KIMI_FOR_CODING_MODEL_REF for r in ledger
    ), [r.requested_model for r in ledger]
    # envelope model_ref metadata follows the config value
    raw = Path(spawn.calls[0]["message_path"]).read_text(encoding="utf-8")
    envelope = json.loads(raw.split("\n", 1)[1])
    assert envelope["model_ref"] == KIMI_FOR_CODING_MODEL_REF
    # spawn iron rule: model_ref is NEVER a spawn model parameter
    assert spawn.calls[0]["model_override"] is None
    assert "model" not in spawn.calls[0]


def test_delegate_without_model_ref_falls_back_to_legacy_constant(
    tmp_path: Path,
) -> None:
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), K3_MODEL_REF
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.requested_model == K3_MODEL_REF


def test_receipt_gate_accepts_legacy_and_new_refs(tmp_path: Path) -> None:
    # Historical receipts stamped kimi/k3 remain valid; new receipts
    # carry the config-driven kimi/kimi-for-coding ref (Issue #287).
    for ref in (K3_MODEL_REF, KIMI_FOR_CODING_MODEL_REF):
        runs_dir = tmp_path / f"runs-{ref.replace('/', '_')}"
        research_dir = tmp_path / f"research-{ref.replace('/', '_')}"
        spawn = _WritingSpawn(json.dumps(_valid_research_payload("market-1")), ref)
        record = delegate_t24_candidate(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=research_dir,
            runs_dir=runs_dir,
            spawn=spawn,
            model_ref=ref,
        )
        assert record.status is DelegationStatus.COMPLETED_VALID
        assert candidate_has_valid_delegation_receipt(
            run_id="run-1",
            candidate_key="epl-a-b",
            runs_dir=runs_dir,
            research_dir=research_dir,
            workflow_id="wf-1",
        )
