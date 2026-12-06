import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import pytest

from trader.config import AppConfig, StrategyDefinitionConfig
from trader.daily import (
    BEIJING,
    DailyCandidate,
    DailyManifest,
    DailyQuote,
    DailyStrategyPlan,
    finalize_daily_run,
    finalize_t2_run,
    prepare_daily_run,
    prepare_t2_run,
    rank_research_candidates,
)
from trader.execution import StrategyPreflightReport
from trader.models import (
    ExecutionMode,
    FootballMarket,
    OrderDraft,
    Outcome,
    OutcomeQuote,
    StrategyLifecycle,
    StrategyMode,
)
from trader.storage import Storage, StorageConflictError

NOW = datetime(2026, 7, 13, 12, tzinfo=UTC)


class FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)
        self.scan_calls = []
        self.refresh_calls = []

    def scan(self, codes, *, starts_after, starts_before):
        self.scan_calls.append((tuple(codes), starts_after, starts_before))
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        self.refresh_calls.append((market_id, event_id, league))
        return next(market for market in self.markets if market.market_id == market_id)


@pytest.fixture
def storage(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize(_config().strategies)
    yield db
    db.close()


def test_prepare_writes_sorted_machine_and_operator_artifacts(tmp_path, storage):
    late = _market("m-late", "Zulu", "United", NOW + timedelta(hours=20))
    early = _market("m-early", "Alpha", "Beta", NOW + timedelta(hours=4))
    public = FakePublic([late, early])

    result = prepare_daily_run(
        storage=storage,
        public=public,
        competition_codes=("epl",),
        runs_dir=tmp_path / "runs",
        hours=48,
        now=NOW,
    )

    assert result.run_id == "20260713T120000Z"
    assert public.scan_calls == [(('epl',), NOW, NOW + timedelta(hours=48))]
    manifest = DailyManifest.model_validate_json(
        result.candidates_json.read_text(encoding="utf-8")
    )
    assert [item.market_id for item in manifest.candidates] == [
        "m-early",
        "m-late",
    ]
    assert [item.candidate_key for item in manifest.candidates] == ["m001", "m002"]
    assert manifest.candidates[0].kickoff_beijing.utcoffset() == timedelta(hours=8)
    assert manifest.candidates[0].quotes[0].yes_spread == Decimal("0.02")
    assert manifest.candidates[0].quotes[0].no_spread == Decimal("0.02")
    assert storage.scalar("SELECT COUNT(*) FROM market_snapshots") == 2
    assert "2026-07-14 00:00" in result.candidates_markdown.read_text(
        encoding="utf-8"
    )
    assert "contrary_case" in result.research_brief.read_text(encoding="utf-8")
    assert result.research_dir.is_dir()


def test_research_brief_embeds_candidate_local_language_source_plans(
    tmp_path, storage
):
    korean = _market(
        "m-kor", "Daejeon", "Gwangju", NOW + timedelta(hours=4)
    ).model_copy(update={"competition": "kor"})
    mexican = _market(
        "m-mex", "Cruz Azul", "Atlante", NOW + timedelta(hours=5)
    ).model_copy(update={"competition": "mex"})

    result = prepare_daily_run(
        storage,
        FakePublic([korean, mexican]),
        ("kor", "mex"),
        tmp_path / "runs",
        48,
        NOW,
    )

    brief = result.research_brief.read_text(encoding="utf-8")
    assert "m001 (kor; Daejeon vs Gwangju)" in brief
    assert "부상" in brief
    assert "m002 (mex; Cruz Azul vs Atlante)" in brief
    assert "alineacion probable" in brief
    assert "single prediction site is never sufficient" in brief
    assert "leave the rest missing" in brief


def test_research_brief_prioritizes_bounded_clear_market_leaders(
    tmp_path, storage
):
    """Issue #54: the static priority hint is bounded by
    SCAN_RESEARCH_BATCH_LIMIT and keeps the deterministic leadership
    ranking; the authoritative machine-readable batch is the daily-run
    scan_batch block."""
    from trader.daily import SCAN_RESEARCH_BATCH_LIMIT

    def market(market_id: str, team: str, home_bid: str, home_ask: str):
        value = _market(
            market_id,
            team,
            f"{team} Away",
            NOW + timedelta(hours=8),
        )
        return value.model_copy(
            update={
                "quotes": (
                    _quote(Outcome.HOME, home_bid, home_ask),
                    _quote(Outcome.DRAW, "0.23", "0.25"),
                    _quote(Outcome.AWAY, "0.18", "0.20"),
                )
            }
        )

    markets = [market("m-a", "Alpha", "0.44", "0.46")] + [
        market(
            f"m-{chr(ord('b') + index)}",
            f"Team{index}",
            f"0.{69 - index}",
            f"0.{71 - index}",
        )
        for index in range(SCAN_RESEARCH_BATCH_LIMIT + 2)
    ]

    result = prepare_daily_run(
        storage,
        FakePublic(markets),
        ("epl",),
        tmp_path / "runs",
        48,
        NOW,
    )

    brief = result.research_brief.read_text(encoding="utf-8")
    priority = brief.split("## Automation priority batch", 1)[1].split(
        "## Required source process", 1
    )[0]
    assert f"batch_keys" in priority
    assert f"at most {SCAN_RESEARCH_BATCH_LIMIT}" in priority
    # The bounded hint lists at most SCAN_RESEARCH_BATCH_LIMIT candidates
    # in the deterministic leadership ranking — the weakest-leadership
    # market (Alpha) is dropped first, stronger leaders come first.
    listed = [line for line in priority.splitlines() if line.startswith("- ")]
    assert len(listed) == SCAN_RESEARCH_BATCH_LIMIT
    assert listed[0].startswith("- m002: Team0")
    assert listed[-1].startswith("- m009: Team7")
    assert "m001: Alpha" not in priority


def test_prepare_preserves_missing_quotes_explicitly(tmp_path, storage):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    quotes = list(market.quotes)
    quotes[1] = quotes[1].model_copy(update={"no_ask": None})
    public = FakePublic([market.model_copy(update={"quotes": tuple(quotes)})])

    result = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )

    payload = json.loads(result.candidates_json.read_text(encoding="utf-8"))
    assert payload["candidates"][0]["quotes"][1]["no_ask"] is None
    assert "N/A" in result.candidates_markdown.read_text(encoding="utf-8")


def test_prepare_empty_scan_still_writes_complete_run(tmp_path, storage):
    result = prepare_daily_run(
        storage, FakePublic([]), ("epl",), tmp_path / "runs", 24, NOW
    )

    manifest = DailyManifest.model_validate_json(
        result.candidates_json.read_text(encoding="utf-8")
    )
    assert manifest.candidates == ()
    assert "Eligible candidates: 0" in result.candidates_markdown.read_text(
        encoding="utf-8"
    )
    assert result.research_dir.is_dir()


def test_prepare_excludes_markets_owned_by_an_active_workflow_but_refreshes_them(
    tmp_path, storage
):
    covered = _market("m-covered", "Old", "Match", NOW + timedelta(hours=5))
    new = _market("m-new", "New", "Match", NOW + timedelta(hours=6))

    result = prepare_daily_run(
        storage,
        FakePublic([covered, new]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
        excluded_market_ids=("m-covered",),
    )

    manifest = DailyManifest.model_validate_json(
        result.candidates_json.read_text(encoding="utf-8")
    )
    assert [candidate.market_id for candidate in manifest.candidates] == ["m-new"]
    assert manifest.candidates[0].candidate_key == "m001"
    assert storage.scalar("SELECT COUNT(*) FROM market_snapshots") == 2


def test_t2_research_brief_uses_only_t2_folder_and_stage_checks(tmp_path, storage):
    prepared = _prepare_one(tmp_path, storage)
    result = prepare_t2_run(
        storage,
        FakePublic([_market("m1", "Home", "Away", NOW + timedelta(hours=5))]),
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(hours=3),
    )

    brief = result.research_brief.read_text(encoding="utf-8")
    assert "Codex T-2 research brief" in brief
    assert "as `research-t2/<candidate-key>.json`" in brief
    assert "as `research/<candidate-key>.json`" not in brief
    assert "Do not reuse stale T-24 claims" in brief
    assert "Automation priority batch" in brief
    assert "scan_batch.batch_keys" in brief
    assert "durable" in brief


def test_prepare_refuses_existing_run_before_scanning_or_saving(tmp_path, storage):
    run_dir = tmp_path / "runs" / "20260713T120000Z"
    run_dir.mkdir(parents=True)
    public = FakePublic([_market("m1", "Home", "Away", NOW + timedelta(hours=5))])

    with pytest.raises(FileExistsError, match="daily run already exists"):
        prepare_daily_run(storage, public, ("epl",), tmp_path / "runs", 24, NOW)

    assert public.scan_calls == []
    assert storage.scalar("SELECT COUNT(*) FROM market_snapshots") == 0


def test_prepare_t2_refreshes_only_matches_inside_window_and_writes_templates(
    tmp_path, storage
) -> None:
    selected = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    too_early = _market("m2", "Alpha", "Beta", NOW + timedelta(hours=6))
    public = FakePublic([selected, too_early])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    recheck_now = NOW + timedelta(hours=3, minutes=30)

    result = prepare_t2_run(
        storage=storage,
        public=public,
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        hours_before=2,
        now=recheck_now,
    )

    manifest = DailyManifest.model_validate_json(
        result.candidates_json.read_text(encoding="utf-8")
    )
    assert [candidate.market_id for candidate in manifest.candidates] == ["m1"]
    assert public.refresh_calls == [
        ("m1", "event-m1", "epl"),
        ("m2", "event-m2", "epl"),
    ]
    assert result.research_dir == prepared.run_dir / "research-t2"
    assert (result.research_dir / "m001.template.json").exists()
    assert "late injuries" in result.research_brief.read_text(encoding="utf-8")
    assert storage.scalar("SELECT COUNT(*) FROM market_snapshots") == 3


def test_prepare_t2_rejects_changed_match_identity(tmp_path, storage) -> None:
    original = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    changed = original.model_copy(update={"away_team": "Different"})
    prepared = prepare_daily_run(
        storage, FakePublic([original]), ("epl",), tmp_path / "runs", 24, NOW
    )

    with pytest.raises(ValueError, match="identity changed"):
        prepare_t2_run(
            storage,
            FakePublic([changed]),
            tmp_path / "runs",
            prepared.run_id,
            2,
            NOW + timedelta(minutes=30),
        )


def test_prepare_t2_uses_refreshed_kickoff_when_match_moves_into_window(
    tmp_path, storage
) -> None:
    original = _market("m1", "Home", "Away", NOW + timedelta(hours=4))
    public = FakePublic([original])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    public.markets = [
        original.model_copy(update={"kickoff_at": NOW + timedelta(hours=3)})
    ]

    result = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(hours=1, minutes=30),
    )

    manifest = DailyManifest.model_validate_json(
        result.candidates_json.read_text(encoding="utf-8")
    )
    assert [candidate.market_id for candidate in manifest.candidates] == ["m1"]


def test_scoped_t2_runs_are_additive_for_staggered_candidates(tmp_path, storage):
    first_market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    second_market = _market("m2", "Alpha", "Beta", NOW + timedelta(hours=8))
    public = FakePublic([first_market, second_market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )

    first = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(hours=3, minutes=30),
        candidate_key="m001",
    )
    second = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(hours=6, minutes=30),
        candidate_key="m002",
    )

    assert first.run_dir == prepared.run_dir / "t2" / "m001"
    assert second.run_dir == prepared.run_dir / "t2" / "m002"
    assert first.candidates_json != second.candidates_json
    assert first.research_dir.is_dir()
    assert second.research_dir.is_dir()
    _write_research(first.research_dir / "m001.json", "m1")
    _write_research(second.research_dir / "m002.json", "m2")

    first_plan = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(hours=3, minutes=30),
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m001",
    )
    second_plan = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(hours=6, minutes=30),
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m002",
    )

    assert first_plan.plan.candidates[0].candidate_key == "m001"
    assert second_plan.plan.candidates[0].candidate_key == "m002"
    assert first.run_dir in first_plan.plan_json.parents
    assert second.run_dir in second_plan.plan_json.parents
    assert first_plan.plan_json.name == "strategy-plan.json"
    assert second_plan.plan_json.name == "strategy-plan.json"


def test_scoped_t2_lineages_are_additive_for_same_candidate(tmp_path, storage):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )

    first = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
        lineage="sha256:first-t24",
    )
    second = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
        lineage="sha256:second-t24",
    )

    assert first.run_dir != second.run_dir
    assert first.run_dir.is_dir()
    assert second.run_dir.is_dir()
    assert prepared.run_dir / "t2" / "m001" in first.run_dir.parents
    assert prepared.run_dir / "t2" / "m001" in second.run_dir.parents


def test_scoped_t2_changed_research_creates_immutable_attempt(tmp_path, storage):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
    )
    research_path = scoped.research_dir / "m001.json"
    _write_research(research_path, "m1")
    first = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=30),
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m001",
    )
    revised = json.loads(research_path.read_text(encoding="utf-8"))
    revised["summary"] = "Updated late evidence still supports the home side."
    research_path.write_text(json.dumps(revised), encoding="utf-8")

    second = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=45),
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m001",
    )

    assert first.plan_json != second.plan_json
    assert first.plan_json.exists()
    assert second.plan_json.exists()
    assert storage.scalar(
        "SELECT COUNT(*) FROM research_runs WHERE phase = 'T2'"
    ) == 2


def test_scoped_t2_rejects_unknown_or_unsafe_candidate_key(tmp_path, storage):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )

    with pytest.raises(ValueError, match="candidate key"):
        prepare_t2_run(
            storage,
            public,
            tmp_path / "runs",
            prepared.run_id,
            2,
            NOW + timedelta(minutes=30),
            candidate_key="../m001",
        )
    with pytest.raises(LookupError, match="candidate m999"):
        prepare_t2_run(
            storage,
            public,
            tmp_path / "runs",
            prepared.run_id,
            2,
            NOW + timedelta(minutes=30),
            candidate_key="m999",
        )

    assert not (prepared.run_dir / "t2").exists()


def test_scoped_t2_finalize_rejects_manifest_for_another_candidate(
    tmp_path, storage
):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
    )
    manifest = DailyManifest.model_validate_json(
        scoped.candidates_json.read_text(encoding="utf-8")
    )
    tampered = manifest.model_copy(
        update={
            "candidates": (
                manifest.candidates[0].model_copy(
                    update={"candidate_key": "m999"}
                ),
            )
        }
    )
    scoped.candidates_json.write_text(
        tampered.model_dump_json(), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="prepared T2 manifest"):
        finalize_t2_run(
            storage,
            _config(),
            tmp_path / "runs",
            prepared.run_id,
            NOW + timedelta(minutes=30),
            lambda strategy_id, now: _preflight_report(
                strategy_id, ready=True
            ),
            candidate_key="m001",
        )


def test_scoped_t2_finalize_accepts_reordered_rule_blocks(
    tmp_path, storage
):
    # Regression: three-way markets concatenate the win/draw/loss
    # sub-market rule blocks, and the public API may return those blocks
    # in a different order between the T-24 and T-2 observations. A scoped
    # T-2 manifest whose rules only reorder identical blocks must still
    # finalize against the authoritative T-24 candidate.
    canonical_rules = (
        'If Home wins, this market will resolve to "Yes".\n'
        'Otherwise, this market will resolve to "No".\n\n'
        'If the game ends in a draw, this market will resolve to "Yes".\n'
        'Otherwise, this market will resolve to "No".\n\n'
        'If Away wins, this market will resolve to "Yes".\n'
        'Otherwise, this market will resolve to "No".'
    )
    reordered_rules = "\n\n".join(reversed(canonical_rules.split("\n\n")))
    assert reordered_rules != canonical_rules
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    try:
        market = market.model_copy(update={"rules": canonical_rules})
    except AttributeError:  # pragma: no cover - pydantic v1 fallback
        market.rules = canonical_rules
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    _write_research(prepared.research_dir / "m001.json", "m1")
    finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )
    recheck_now = NOW + timedelta(hours=3, minutes=30)
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        recheck_now,
        candidate_key="m001",
    )
    _write_research(scoped.research_dir / "m001.json", "m1")
    manifest = DailyManifest.model_validate_json(
        scoped.candidates_json.read_text(encoding="utf-8")
    )
    reordered = manifest.model_copy(
        update={
            "candidates": (
                manifest.candidates[0].model_copy(
                    update={"rules": reordered_rules}
                ),
            )
        }
    )
    scoped.candidates_json.write_text(
        reordered.model_dump_json(), encoding="utf-8"
    )
    (scoped.run_dir / "prepared-manifest.sha256").write_text(
        sha256(scoped.candidates_json.read_bytes()).hexdigest(),
        encoding="utf-8",
    )

    result = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        recheck_now,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m001",
    )

    assert result.plan.phase == "T2"
    assert result.plan.candidates[0].decision == "recommend"


@pytest.mark.parametrize(
    "identity_field",
    [
        "market_id",
        "event_id",
        "competition",
        "home_team",
        "away_team",
        "rules",
        "rules_verified",
        "quote_token",
    ],
)
def test_scoped_t2_finalize_rejects_tampered_candidate_identity(
    tmp_path, storage, identity_field
):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
    )
    manifest = DailyManifest.model_validate_json(
        scoped.candidates_json.read_text(encoding="utf-8")
    )
    candidate = manifest.candidates[0]
    if identity_field == "quote_token":
        quotes = (
            candidate.quotes[0].model_copy(update={"yes_token_id": "tampered"}),
            *candidate.quotes[1:],
        )
        tampered_candidate = candidate.model_copy(update={"quotes": quotes})
    else:
        replacements = {
            "market_id": "other-market",
            "event_id": "other-event",
            "competition": "ucl",
            "home_team": "Other Home",
            "away_team": "Other Away",
            "rules": "includes extra time",
            "rules_verified": False,
        }
        tampered_candidate = candidate.model_copy(
            update={identity_field: replacements[identity_field]}
        )
    scoped.candidates_json.write_text(
        manifest.model_copy(
            update={"candidates": (tampered_candidate,)}
        ).model_dump_json(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="prepared T2 manifest"):
        finalize_t2_run(
            storage,
            _config(),
            tmp_path / "runs",
            prepared.run_id,
            NOW + timedelta(minutes=30),
            lambda strategy_id, now: _preflight_report(
                strategy_id, ready=True
            ),
            candidate_key="m001",
        )


def test_scoped_t2_accepts_untampered_refreshed_kickoff_and_quotes(
    tmp_path, storage
):
    original = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    refreshed_quotes = tuple(
        quote.model_copy(
            update={
                "best_bid": quote.best_bid - Decimal("0.01"),
                "best_ask": quote.best_ask + Decimal("0.01"),
            }
        )
        for quote in original.quotes
    )
    refreshed = original.model_copy(
        update={
            "kickoff_at": original.kickoff_at + timedelta(minutes=5),
            "quotes": refreshed_quotes,
        }
    )
    public = FakePublic([original])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    public.markets = [refreshed]
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
    )
    _write_research(scoped.research_dir / "m001.json", "m1")

    result = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=30),
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
        candidate_key="m001",
    )

    assert result.plan.candidates[0].candidate_key == "m001"
    assert result.plan.candidates[0].research_status == "accepted"


@pytest.mark.parametrize("dynamic_field", ["kickoff", "quote_price"])
def test_scoped_t2_rejects_dynamic_manifest_tampering_after_prepare(
    tmp_path, storage, dynamic_field
):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    scoped = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
        candidate_key="m001",
    )
    manifest = DailyManifest.model_validate_json(
        scoped.candidates_json.read_text(encoding="utf-8")
    )
    candidate = manifest.candidates[0]
    if dynamic_field == "kickoff":
        tampered = candidate.model_copy(
            update={"kickoff_utc": candidate.kickoff_utc + timedelta(minutes=5)}
        )
    else:
        quotes = (
            candidate.quotes[0].model_copy(update={"best_ask": Decimal("0.99")}),
            *candidate.quotes[1:],
        )
        tampered = candidate.model_copy(update={"quotes": quotes})
    scoped.candidates_json.write_text(
        manifest.model_copy(
            update={"candidates": (tampered,)}
        ).model_dump_json(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="prepared T2 manifest"):
        finalize_t2_run(
            storage,
            _config(),
            tmp_path / "runs",
            prepared.run_id,
            NOW + timedelta(minutes=30),
            lambda strategy_id, now: _preflight_report(
                strategy_id, ready=True
            ),
            candidate_key="m001",
        )


def test_finalize_saves_and_recommends_bounded_loss_strategy(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")
    preflight_ids = []

    def preflight(strategy_id, now):
        preflight_ids.append(strategy_id)
        return _preflight_report(strategy_id, ready=True)

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=preflight,
    )

    decision = result.plan.candidates[0]
    assert [row.mode for row in decision.strategies] == [
        StrategyMode.CONSERVATIVE
    ]
    assert decision.decision == "recommend"
    assert decision.recommended_strategy_id is not None
    assert decision.recommended_strategy_id.endswith("-conservative")
    assert preflight_ids == [row.strategy_id for row in decision.strategies]
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 1
    saved = DailyStrategyPlan.model_validate_json(
        result.plan_json.read_text(encoding="utf-8")
    )
    assert saved == result.plan
    markdown = result.plan_markdown.read_text(encoding="utf-8")
    assert decision.recommended_strategy_id in markdown
    assert "execute --strategy" in markdown
    assert "No order or cancellation was sent" in markdown


def test_finalize_v2_shaped_research_persists_after_v2_retirement(
    tmp_path, storage
):
    """Issue #650 regression: a v2 (market-blind) T-24 delegation artifact
    on the v1-only finalize path (v2 challenger retired,
    v2_sampling_enabled=False) must still load + persist. The v1 fallback
    probes the v2 shape and recovers via load_research_v2 +
    derive_v1_research (deterministic Market Join against the persisted
    market snapshot) — research_runs gets its T24 row instead of the
    pre-fix ResearchError dead end."""
    from trader.models import StrategyLifecycle
    from trader import strategy_versions

    assert (
        strategy_versions.EDGE_SIZED_V2_DEFINITION.lifecycle
        is StrategyLifecycle.RETIRED
    )  # #415 production SSOT — the fix must not depend on re-activation
    prepared = _prepare_one(tmp_path, storage)
    _write_research_v2(prepared.research_dir / "m001.json", "m1")

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: _preflight_report(
            strategy_id, ready=True
        ),
    )
    decision = result.plan.candidates[0]
    assert decision.research_status == "accepted"
    assert decision.research is not None
    assert decision.research.ranking[0] == "home"
    rows = storage.conn.execute(
        "SELECT phase FROM research_runs ORDER BY created_at"
    ).fetchall()
    assert [r["phase"] for r in rows] == ["T24"]
    assert storage.scalar("SELECT COUNT(*) FROM strategies") >= 1


def test_finalize_v2_shaped_research_without_snapshot_fails_closed(
    tmp_path, storage
):
    """Issue #650 boundary: the Market Join needs a persisted market
    snapshot; with none in storage the v2-shaped recovery fails closed
    with an explicit blocker (same semantics as the v2_enabled branch),
    never a crash and never a silently-skip row."""
    prepared = _prepare_one(tmp_path, storage)
    _write_research_v2(prepared.research_dir / "m001.json", "m1")
    # No snapshot row for m1: wipe every persisted snapshot so the
    # lazy Market Join resolution hits the fail-closed branch.
    storage.conn.execute("DELETE FROM market_snapshots")
    storage.conn.commit()

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: _preflight_report(
            strategy_id, ready=True
        ),
    )
    decision = result.plan.candidates[0]
    assert decision.research_status == "invalid"
    assert any(
        "no saved market snapshot" in blocker
        for blocker in decision.blockers
    )
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 0

def test_finalize_generates_live_and_shadow_but_recommends_only_live(
    tmp_path, storage
) -> None:
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")
    config = _config().model_copy(
        update={
            "trading": _config().trading.model_copy(
                update={"active_strategy_key": "football_1x2_coverage"}
            ),
            "strategies": (
                _definition("1.0.0", StrategyLifecycle.LIVE, "0.60"),
                _definition("1.1.0", StrategyLifecycle.SHADOW, "0.65"),
            )
        }
    )
    storage.initialize(config.strategies)

    result = finalize_daily_run(
        storage=storage,
        config=config,
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=lambda strategy_id, now: _preflight_report(
            strategy_id, ready=True
        ),
    )

    decision = result.plan.candidates[0]
    assert len(decision.strategies) == 6
    assert {row.strategy_version for row in decision.strategies} == {
        "1.0.0",
        "1.1.0",
    }
    live_rows = [
        row
        for row in decision.strategies
        if row.lifecycle is StrategyLifecycle.LIVE
    ]
    shadow_rows = [
        row
        for row in decision.strategies
        if row.lifecycle is StrategyLifecycle.SHADOW
    ]
    assert all(row.ready for row in live_rows)
    assert all(not row.ready for row in shadow_rows)
    assert all(
        "strategy definition is not live" in row.blockers for row in shadow_rows
    )
    assert decision.recommended_strategy_id == next(
        row.strategy_id
        for row in live_rows
        if row.mode is StrategyMode.CONSERVATIVE
    )
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 6


def test_finalize_marks_missing_research_without_aborting(tmp_path, storage):
    prepared = _prepare_one(tmp_path, storage)

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: pytest.fail("preflight must not run"),
    )

    decision = result.plan.candidates[0]
    assert decision.research_status == "awaiting_research"
    assert decision.decision == "no_trade"
    assert decision.strategies == ()
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 0


def test_finalize_isolates_invalid_research_from_valid_candidate(tmp_path, storage):
    markets = [
        _market("m1", "Alpha", "Beta", NOW + timedelta(hours=4)),
        _market("m2", "Gamma", "Delta", NOW + timedelta(hours=5)),
    ]
    prepared = prepare_daily_run(
        storage, FakePublic(markets), ("epl",), tmp_path / "runs", 24, NOW
    )
    (prepared.research_dir / "m001.json").write_text("{bad json", encoding="utf-8")
    _write_research(prepared.research_dir / "m002.json", "m2")

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )

    assert [item.research_status for item in result.plan.candidates] == [
        "invalid",
        "accepted",
    ]
    assert result.plan.candidates[0].strategies == ()
    assert result.plan.candidates[1].decision == "recommend"
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 1


def test_finalize_rejects_submitted_ranking_that_disagrees_with_market(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(
        prepared.research_dir / "m001.json",
        "m1",
        ranking=["away", "draw", "home"],
    )

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: pytest.fail("preflight must not run"),
    )

    decision = result.plan.candidates[0]
    assert decision.research_status == "invalid"
    assert any("top outcome conflicts" in item for item in decision.blockers)
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 0


def test_finalize_rejects_ambiguous_midpoint_tie(tmp_path, storage):
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    quotes = list(market.quotes)
    quotes[1] = quotes[1].model_copy(
        update={"best_bid": Decimal("0.50"), "best_ask": Decimal("0.52")}
    )
    prepared = prepare_daily_run(
        storage,
        FakePublic([market.model_copy(update={"quotes": tuple(quotes)})]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )
    _write_research(prepared.research_dir / "m001.json", "m1")

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: pytest.fail("preflight must not run"),
    )

    assert any(
        "market leader is ambiguous" in blocker
        for blocker in result.plan.candidates[0].blockers
    )


def test_finalize_never_falls_back_when_conservative_is_blocked(tmp_path, storage):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")

    def preflight(strategy_id, now):
        blocked = strategy_id.endswith("-conservative")
        return _preflight_report(
            strategy_id,
            ready=not blocked,
            blockers=("risk-sized order is below market minimum",) if blocked else (),
        )

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        preflight,
    )

    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert decision.recommended_strategy_id is None
    assert len(decision.strategies) == 1
    assert decision.strategies[0].ready is False
    assert "Preferred conservative strategy is blocked" in decision.blockers


def test_finalize_global_blocker_writes_no_trade_without_preflight(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: pytest.fail("preflight must not run"),
        global_blocker="live preflight unavailable: MissingCredentials",
    )

    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert len(decision.strategies) == 1
    assert all(not strategy.ready for strategy in decision.strategies)
    assert all(
        strategy.blockers == (
            "live preflight unavailable: MissingCredentials",
        )
        for strategy in decision.strategies
    )


@pytest.mark.parametrize("run_id", ["../secrets", "20260713T120000Z/other", "bad"])
def test_finalize_rejects_invalid_run_ids(tmp_path, storage, run_id):
    with pytest.raises(ValueError, match="invalid daily run ID"):
        finalize_daily_run(
            storage,
            _config(),
            tmp_path / "runs",
            run_id,
            NOW,
            lambda strategy_id, now: pytest.fail("preflight must not run"),
        )


def test_finalize_reuses_existing_plan_when_t24_inputs_are_unchanged(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    _write_research(prepared.research_dir / "m001.json", "m1")

    def callback(strategy_id, now):
        return _preflight_report(strategy_id, ready=True)

    first = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        callback,
    )
    fingerprint_path = prepared.run_dir / "strategy-plan.inputs.sha256"
    fingerprint_path.unlink()

    second = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        callback,
    )

    assert second.plan_json == first.plan_json
    assert second.plan == first.plan
    assert fingerprint_path.is_file()
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 1


def test_finalize_changed_t24_research_creates_immutable_attempt(
    tmp_path, storage
):
    prepared = _prepare_one(tmp_path, storage)
    research_path = prepared.research_dir / "m001.json"
    _write_research(research_path, "m1")

    def callback(strategy_id, now):
        return _preflight_report(strategy_id, ready=True)

    first = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        callback,
    )
    first_bytes = first.plan_json.read_bytes()
    revised = json.loads(research_path.read_text(encoding="utf-8"))
    revised["summary"] = "Revised after deeper local-language research."
    research_path.write_text(json.dumps(revised), encoding="utf-8")

    second = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=5),
        callback,
    )
    repeated = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=6),
        callback,
    )

    assert second.plan_json != first.plan_json
    assert second.plan_json.parent.parent.name == "t24-attempts"
    assert second.plan_json.read_bytes() == repeated.plan_json.read_bytes()
    assert repeated.plan_json == second.plan_json
    assert first.plan_json.read_bytes() == first_bytes
    assert (second.run_dir / "strategy-plan.inputs.sha256").is_file()
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 2


def test_finalize_retry_after_interrupted_attempt_is_idempotent(
    tmp_path, storage
):
    """Issue #80 (m002, wf-20260821T000241Z): a finalize_t24 attempt that
    committed its research/strategy rows but died before writing the plan
    files (or raced with a concurrent occurrence on the same input
    fingerprint) left the deterministic ids behind. Every retry re-ran
    rmtree → snapshot → plain INSERT and hit UNIQUE constraint failed:
    research_runs.id, failing the workflow closed forever. Re-entry must
    skip the already-persisted rows and complete the plan."""
    prepared = _prepare_one(tmp_path, storage)
    research_path = prepared.research_dir / "m001.json"
    _write_research(research_path, "m1")

    def callback(strategy_id, now):
        return _preflight_report(strategy_id, ready=True)

    finalize_daily_run(
        storage, _config(), tmp_path / "runs", prepared.run_id, NOW, callback
    )
    revised = json.loads(research_path.read_text(encoding="utf-8"))
    revised["summary"] = "Revised after deeper local-language research."
    research_path.write_text(json.dumps(revised), encoding="utf-8")
    second = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=5),
        callback,
    )
    assert second.plan_json.parent.parent.name == "t24-attempts"

    # Simulate the interrupted attempt: the rows are durable but the plan
    # files were never written (crash / killed occurrence).
    (second.run_dir / "strategy-plan.json").unlink()
    (second.run_dir / "strategy-plan.md").unlink()

    retried = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=10),
        callback,
    )

    assert retried.plan_json == second.plan_json
    assert retried.plan_json.is_file()
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 2
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 2


def test_finalize_retry_after_research_edit_fails_closed_not_split_brain(
    tmp_path, storage
):
    """Issue #80 R1 (4): the first finalize writes ids WITHOUT the
    fingerprint infix. If that attempt dies before the plan files land
    and the research file is then edited, the retry rebuilds the SAME id
    with DIFFERENT content. Blind ON CONFLICT DO NOTHING would return
    success with a plan built from the revised research while the
    durable lineage still holds the original row (silent split-brain);
    the retry must instead fail closed and leave the DB untouched."""
    prepared = _prepare_one(tmp_path, storage)
    research_path = prepared.research_dir / "m001.json"
    _write_research(research_path, "m1")

    def callback(strategy_id, now):
        return _preflight_report(strategy_id, ready=True)

    first = finalize_daily_run(
        storage, _config(), tmp_path / "runs", prepared.run_id, NOW, callback
    )
    research_id = f"daily-{prepared.run_id}-m001"
    original_json = storage.scalar(
        "SELECT assessment_json FROM research_runs WHERE id = ?",
        (research_id,),
    )
    assert original_json is not None

    # Simulate the interrupted attempt: rows durable, plan files never
    # written — then the operator revises the research.
    (first.run_dir / "strategy-plan.json").unlink()
    (first.run_dir / "strategy-plan.md").unlink()
    revised = json.loads(research_path.read_text(encoding="utf-8"))
    revised["summary"] = "Revised after deeper local-language research."
    research_path.write_text(json.dumps(revised), encoding="utf-8")

    with pytest.raises(StorageConflictError, match="research_runs.id"):
        finalize_daily_run(
            storage,
            _config(),
            tmp_path / "runs",
            prepared.run_id,
            NOW + timedelta(minutes=5),
            callback,
        )

    # The durable lineage keeps the original content and no new plan
    # was produced from the revised research.
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 1
    assert storage.scalar(
        "SELECT assessment_json FROM research_runs WHERE id = ?",
        (research_id,),
    ) == original_json
    assert not (first.run_dir / "strategy-plan.json").exists()
    assert not (
        first.run_dir / "t24-attempts"
    ).exists()


def test_finalize_t2_persists_fresh_phase_and_supersedes_t24_selection(
    tmp_path, storage
) -> None:
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    _write_research(prepared.research_dir / "m001.json", "m1")
    finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )
    recheck_now = NOW + timedelta(hours=3, minutes=30)
    recheck = prepare_t2_run(
        storage, public, tmp_path / "runs", prepared.run_id, 2, recheck_now
    )
    _write_research(recheck.research_dir / "m001.json", "m1")
    preflight_ids = []

    result = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        recheck_now,
        lambda strategy_id, now: (
            preflight_ids.append(strategy_id)
            or _preflight_report(strategy_id, ready=True)
        ),
    )

    assert result.plan.phase == "T2"
    assert result.plan.candidates[0].decision == "recommend"
    assert result.plan.candidates[0].recommended_strategy_id.endswith(
        "-t2-1_1_1-conservative"
    )
    assert all("-t2-" in strategy_id for strategy_id in preflight_ids)
    assert storage.scalar(
        "SELECT COUNT(*) FROM research_runs WHERE phase = 'T2'"
    ) == 1
    statuses = storage.conn.execute(
        "SELECT id, status FROM strategies ORDER BY id"
    ).fetchall()
    assert sum(row["status"] == "superseded" for row in statuses) == 1
    assert sum(row["status"] == "candidate" for row in statuses) == 1
    assert result.plan_json.name == "t2-strategy-plan.json"
    assert "daily-execute" in result.plan_markdown.read_text(encoding="utf-8")


def test_finalize_t2_blocks_new_strategy_when_t24_order_is_still_open(
    tmp_path, storage
) -> None:
    # Issue #53: kickoff shifted from +2h to +2h30m so the T24 strategy
    # finalized at NOW is not born-expired at the valid_until boundary
    # (kickoff − 2h == NOW) — strategies with valid_until <= now are no
    # longer persisted. The stale-open-order T2 path under test needs a
    # still-open window at the T2 finalize moment (NOW + 30m).
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=2, minutes=30))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, NOW
    )
    _write_research(prepared.research_dir / "m001.json", "m1")
    daily = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )
    order_id = storage.reserve_submission(
        "old-key", daily.plan.candidates[0].recommended_strategy_id, NOW.isoformat()
    )
    storage.update_order(
        order_id,
        status="live",
        remote_order_id="old-remote",
        payload_json="{}",
        updated_at=NOW,
    )
    recheck = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
    )
    _write_research(recheck.research_dir / "m001.json", "m1")

    result = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW + timedelta(minutes=30),
        lambda strategy_id, now: pytest.fail("preflight must not run"),
    )

    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any("stale project order" in blocker for blocker in decision.blockers)


def _market(
    market_id: str,
    home: str,
    away: str,
    kickoff_at: datetime,
) -> FootballMarket:
    return FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question=f"{home} vs {away}",
        competition="epl",
        home_team=home,
        away_team=away,
        kickoff_at=kickoff_at,
        rules="Regulation time including stoppage; extra time does not count.",
        rules_verified=True,
        quotes=tuple(
            _quote(outcome, yes_bid, yes_ask)
            for outcome, yes_bid, yes_ask in (
                (Outcome.HOME, "0.50", "0.52"),
                (Outcome.DRAW, "0.28", "0.30"),
                (Outcome.AWAY, "0.19", "0.21"),
            )
        ),
    )


def _quote(outcome: Outcome, yes_bid: str, yes_ask: str) -> OutcomeQuote:
    bid = Decimal(yes_bid)
    ask = Decimal(yes_ask)
    return OutcomeQuote(
        outcome=outcome,
        token_id=f"yes-{outcome.value}",
        no_token_id=f"no-{outcome.value}",
        best_bid=bid,
        best_ask=ask,
        no_bid=Decimal("1") - ask,
        no_ask=Decimal("1") - bid,
        min_order_size=Decimal("1"),
        tick_size=Decimal("0.01"),
    )


def _prepare_one(tmp_path, storage):
    return prepare_daily_run(
        storage,
        FakePublic([_market("m1", "Home", "Away", NOW + timedelta(hours=5))]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )


def _write_research(path, market_id, *, ranking=None):
    path.write_text(
        json.dumps(
            {
                "market_id": market_id,
                "researched_at": NOW.isoformat().replace("+00:00", "Z"),
                "ranking": ranking or ["home", "draw", "away"],
                "confidence": "high",
                "market_consistency": "aligned",
                "evidence": [
                    {
                        "claim": "The home side has the stronger current profile.",
                        "source_url": "https://example.com/team-news",
                        "source_name": "Example Team News",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Independent test fixture.",
                    },
                    {
                        "claim": "The away side has a shorter recovery window.",
                        "source_url": "https://example.org/schedule",
                        "source_name": "Example Schedule",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Second independent test fixture.",
                    },
                ],
                "veto_reasons": [],
                "limitations": [],
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Home or draw is preferred.",
            }
        ),
        encoding="utf-8",
    )


def _write_research_v2(path, market_id, *, forecast=None):
    """Issue #650 fixture: a v2 (market-blind) T-24 delegation
    artifact — forecast_probabilities, no ranking/market_consistency."""
    path.write_text(
        json.dumps(
            {
                "market_id": market_id,
                "researched_at": NOW.isoformat().replace("+00:00", "Z"),
                "forecast_probabilities": forecast
                or {"home": "0.75", "draw": "0.15", "away": "0.10"},
                "confidence": "medium",
                "evidence": [
                    {
                        "claim": "The home side has the stronger current profile.",
                        "source_url": "https://example.com/team-news",
                        "source_name": "Example Team News",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                    },
                    {
                        "claim": "The away side has a shorter recovery window.",
                        "source_url": "https://example.org/schedule",
                        "source_name": "Example Schedule",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                    },
                ],
                "veto_reasons": [],
                "limitations": [],
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Home or draw is preferred.",
            }
        ),
        encoding="utf-8",
    )

def _config() -> AppConfig:
    return AppConfig.model_validate(
        {
            "risk": {},
            "trading": {"strategy_mode": "conservative"},
            "competitions": {"codes": ["epl"]},
        }
    )


def _definition(
    version: str,
    lifecycle: StrategyLifecycle,
    balanced_threshold: str,
) -> StrategyDefinitionConfig:
    return StrategyDefinitionConfig(
        key="football_1x2_coverage",
        version=version,
        lifecycle=lifecycle,
        payload_schema_version=1,
        parameters={"balanced_single_threshold": balanced_threshold},
    )


def _preflight_report(
    strategy_id: str,
    *,
    ready: bool,
    blockers: tuple[str, ...] = (),
) -> StrategyPreflightReport:
    mode = StrategyMode(strategy_id.rsplit("-", 1)[-1])
    covered = (
        ("home",)
        if mode is StrategyMode.AGGRESSIVE
        else ("home", "draw")
    )
    draft = (
        OrderDraft(
            strategy_id=strategy_id,
            token_id="selected-token",
            side="BUY",
            price=Decimal("0.80"),
            size=Decimal("1"),
            max_loss=Decimal("0.80"),
            expires_at=NOW + timedelta(hours=1),
        )
        if ready
        else None
    )
    return StrategyPreflightReport(
        ready=ready,
        strategy_id=strategy_id,
        mode=mode.value,
        covered_outcomes=covered,
        execution_mode=ExecutionMode.MANUAL.value,
        geo_blocked=False,
        account_config_matches=True,
        cash=Decimal("100"),
        equity=Decimal("100"),
        collateral_allowance=Decimal("100"),
        open_orders=0,
        positions=0,
        limit_price=Decimal("0.80"),
        current_ask=Decimal("0.80"),
        tick_size=Decimal("0.01"),
        min_order_size=Decimal("1"),
        minimum_required_cost=Decimal("0.80"),
        risk_budget=Decimal("1"),
        target_size=Decimal("1.25"),
        principal=Decimal("1.00"),
        worst_case_fee=Decimal("0.000000"),
        maximum_cost=Decimal("1.000000"),
        fee_rate=Decimal("0"),
        fee_exponent=0,
        fee_source="clob-market-v2",
        share_shortfall=Decimal("0"),
        budget_shortfall=Decimal("0"),
        max_loss=Decimal("1.00"),
        profit_if_hit=Decimal("0.25"),
        blockers=blockers,
        draft=draft,
    )


# ── Issue #53: never persist born-expired strategies ──


def test_issue53_born_expired_t24_strategy_is_not_persisted(tmp_path, storage):
    """Requirement 7: a T24 finalize whose valid_until (kickoff − 2h) is
    already in the past must record no_trade and persist nothing — no
    research row, no strategy rows, no preflight calls."""
    prepared = _prepare_one(tmp_path, storage)
    # _prepare_one's market kicks off NOW + 5h; rewrite the manifest to a
    # market kicking off in 1h so T24 valid_until (NOW − 1h) is past.
    kickoff = NOW + timedelta(hours=1)
    manifest = DailyManifest.model_validate_json(
        prepared.candidates_json.read_text(encoding="utf-8")
    )
    refreshed = manifest.model_copy(
        update={
            "candidates": (
                manifest.candidates[0].model_copy(
                    update={
                        "kickoff_utc": kickoff,
                    }
                ),
            )
        }
    )
    prepared.candidates_json.write_text(
        refreshed.model_dump_json(), encoding="utf-8"
    )
    _write_research(prepared.research_dir / "m001.json", "m1")

    def preflight(strategy_id, now):
        raise AssertionError("preflight must not run for a born-expired window")

    result = finalize_daily_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW,
        preflight_strategy=preflight,
    )

    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert decision.recommended_strategy_id is None
    assert decision.strategies == ()
    assert any(
        "trading window closed" in blocker for blocker in decision.blockers
    )
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 0
    assert storage.scalar("SELECT COUNT(*) FROM research_runs") == 0


def test_issue53_born_expired_t2_strategy_is_not_persisted(tmp_path, storage):
    """Requirement 7 (T2 variant): a T2 finalize past kickoff − 60s must
    record no_trade and persist nothing on top of the T24 selection."""
    kickoff = NOW + timedelta(hours=2, minutes=30)
    market = _market("m1", "Home", "Away", kickoff)
    public = FakePublic([market])
    t24_at = NOW - timedelta(hours=1)
    prepared = prepare_daily_run(
        storage, public, ("epl",), tmp_path / "runs", 24, t24_at
    )
    _write_research(prepared.research_dir / "m001.json", "m1")
    daily = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        t24_at,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )
    assert daily.plan.candidates[0].decision == "recommend"

    recheck = prepare_t2_run(
        storage,
        public,
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(minutes=30),
    )
    _write_research(recheck.research_dir / "m001.json", "m1")

    # Finalize past kickoff − 60s: nothing new may be persisted.
    late = kickoff + timedelta(seconds=1)
    result = finalize_t2_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        late,
        lambda strategy_id, now: pytest.fail(
            "preflight must not run for a born-expired window"
        ),
    )

    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert decision.recommended_strategy_id is None
    assert decision.strategies == ()
    assert any(
        "trading window closed" in blocker for blocker in decision.blockers
    )
    # Only the T24 strategy row remains; no T2 row was ever written.
    assert storage.scalar("SELECT COUNT(*) FROM strategies") == 1
    storage_strategy = storage.conn.execute(
        "SELECT decision_phase FROM strategies"
    ).fetchone()
    assert str(storage_strategy["decision_phase"]) == "T24"


def test_research_brief_deadline_tier_places_last_serviceable_slot_first(
    tmp_path, storage
):
    """Issue #54 R2 (review 4943983201 blocker 2): the static priority
    hint uses the same deadline-aware ranking as the authoritative
    scan_batch — a weak-leadership candidate whose kickoff−60s cutoff
    falls before the next 6-hour base occurrence is listed FIRST, ahead
    of stronger-leadership later-kickoff markets, so a bounded
    occurrence cannot starve an initially serviceable candidate."""
    from trader.daily import SCAN_RESEARCH_BATCH_LIMIT

    def market(market_id: str, team: str, kickoff, gap: str):
        value = _market(market_id, team, f"{team} Away", kickoff)
        top_mid = Decimal("0.50") + Decimal(gap) / Decimal("2")
        second_mid = Decimal("0.50") - Decimal(gap) / Decimal("2")
        half = Decimal("0.01")
        return value.model_copy(
            update={
                "quotes": (
                    _quote(
                        Outcome.HOME,
                        str(top_mid - half),
                        str(top_mid + half),
                    ),
                    _quote(
                        Outcome.DRAW,
                        "0.09",
                        "0.11",
                    ),
                    _quote(
                        Outcome.AWAY,
                        str(second_mid - half),
                        str(second_mid + half),
                    ),
                )
            }
        )

    # The urgent candidate: kickoff NOW+5h30m (cutoff NOW+5h29m, before
    # the next slot NOW+6h) but the WEAKEST leadership; eight stronger
    # leaders kick off NOW+20h..NOW+27h.
    markets = [market("m-urgent", "Urgent", NOW + timedelta(minutes=330), "0.02")]
    markets += [
        market(
            f"m-strong-{index}",
            f"Strong{index}",
            NOW + timedelta(hours=20 + index),
            f"0.1{index}",
        )
        for index in range(1, 9)
    ]

    result = prepare_daily_run(
        storage,
        FakePublic(markets),
        ("epl",),
        tmp_path / "runs",
        48,
        NOW,
    )

    brief = result.research_brief.read_text(encoding="utf-8")
    priority = brief.split("## Automation priority batch", 1)[1].split(
        "## Required source process", 1
    )[0]
    assert "last serviceable slot" in priority
    listed = [line for line in priority.splitlines() if line.startswith("- ")]
    assert len(listed) == SCAN_RESEARCH_BATCH_LIMIT
    # The weak-leadership urgent candidate leads the bounded hint.
    assert listed[0].startswith("- m001: Urgent")


# ── Issue #75 (PR #78 R1 review 4989904014, blocker 1): the deadline
# tier must compare cutoffs against the TRUE next fixed 08:00/20:00 grid
# point, never a rolling now+12h window. ──


def _tier_quotes(gap: str):
    """Two-sided quotes whose top-quote gap is exactly `gap` (HOME mid
    0.50 + gap/2, AWAY mid 0.50 − gap/2), so leadership can be set
    independently of kickoff order inside a tier."""

    def quote(outcome, bid, ask):
        return DailyQuote(
            outcome=outcome,
            yes_token_id=f"yes-{outcome.value}",
            no_token_id=f"no-{outcome.value}",
            best_bid=bid,
            best_ask=ask,
            no_bid=Decimal("1") - ask,
            no_ask=Decimal("1") - bid,
            yes_spread=ask - bid,
            no_spread=ask - bid,
            min_order_size=Decimal("1"),
            tick_size=Decimal("0.01"),
        )

    top_mid = Decimal("0.50") + Decimal(gap) / Decimal("2")
    second_mid = Decimal("0.50") - Decimal(gap) / Decimal("2")
    half_spread = Decimal("0.01")
    return (
        quote(Outcome.HOME, top_mid - half_spread, top_mid + half_spread),
        quote(Outcome.AWAY, second_mid - half_spread, second_mid + half_spread),
    )


def _ranked_keys(markets, now):
    """Rank candidates by the real function under a chosen `now`.

    ``markets`` maps candidate key -> (kickoff, leadership gap): the
    urgent candidate under test always carries the WEAKEST leadership,
    so it only ever ranks first via the deadline tier — any assertion
    on its position therefore fails if the tier boundary drifts back
    to a rolling window that also admits the stronger siblings.
    """

    manifest = DailyManifest(
        run_id="20260720T195000Z",
        created_at=now,
        horizon_hours=48,
        candidates=tuple(
            DailyCandidate(
                candidate_key=key,
                market_id=key,
                event_id=f"event-{key}",
                question=f"{key} match",
                competition="epl",
                home_team=key,
                away_team=f"{key} Away",
                kickoff_utc=kickoff,
                kickoff_beijing=kickoff.astimezone(BEIJING),
                rules="Regulation time.",
                rules_verified=True,
                quotes=_tier_quotes(gap),
            )
            for key, (kickoff, gap) in markets.items()
        ),
    )
    return [
        candidate.candidate_key
        for candidate in rank_research_candidates(manifest, now=now)
    ]


def test_rank_deadline_tier_at_1950_retry_sees_2000_next_occurrence():
    """A 19:50 retry: the true next occurrence is 20:00 (ten minutes
    away), NOT next-day 07:50 as the retired rolling now+12h window
    computed. Only the candidate whose cutoff falls before 20:00 is
    tier-0; a stronger-leadership sibling whose cutoff sits after 20:00
    but before next-day 08:00 (wrongly tier-0 under the rolling window,
    where it would have ranked FIRST on leadership) stays tier-1."""
    # Beijing 19:50 on 2026-07-20; true next grid point 20:00.
    now = datetime(2026, 7, 20, 11, 50, tzinfo=UTC)
    keys = _ranked_keys(
        {
            # Cutoff 21:34:59 — after 20:00, tier-1 under the fixed grid
            # (the 20:00 occurrence can still serve it).
            "m-strong-later": (
                now + timedelta(hours=9, minutes=44, seconds=59),
                "0.20",
            ),
            # Cutoff 19:59:59 — before 20:00: tier-0 despite the weakest
            # leadership.
            "m-urgent": (now + timedelta(minutes=9, seconds=59), "0.02"),
        },
        now,
    )
    assert keys == ["m-urgent", "m-strong-later"]


def test_rank_deadline_tier_at_2001_sees_next_day_0800():
    """Beijing 20:01: the 20:00 occurrence has begun, so the next
    occurrence is next-day 08:00 (the retired rolling window would say
    20:01 + 12h = next-day 08:01). A cutoff at next-day 07:58:59 is
    tier-0; a stronger-leadership cutoff at next-day 08:00:01 — inside
    the one-minute band the rolling model got wrong — is tier-1."""
    # Beijing 20:01 on 2026-07-20; true next grid point next-day 08:00.
    now = datetime(2026, 7, 20, 12, 1, tzinfo=UTC)
    # Kickoff is 60s after the usable cutoff (kickoff − 60s), so:
    # urgent cutoff 07:58:59 needs kickoff 07:59:59 next day; strong
    # cutoff 08:00:01 needs kickoff 08:01:01 next day.
    next_morning = datetime(2026, 7, 21, 0, 0, tzinfo=UTC)
    keys = _ranked_keys(
        {
            # Cutoff next-day 08:00:01 — after the boundary: tier-1
            # (under the rolling window whose boundary was 08:01 it was
            # tier-0 and would have outranked the urgent candidate on
            # leadership).
            "m-strong-morning": (next_morning + timedelta(seconds=61), "0.20"),
            # Cutoff next-day 07:58:59 — before the boundary: tier-0.
            "m-urgent": (next_morning - timedelta(seconds=1), "0.02"),
        },
        now,
    )
    assert keys == ["m-urgent", "m-strong-morning"]


def test_rank_deadline_tier_at_0759_sees_0800():
    """Beijing 07:59 (inside the previous day's 20:00 occurrence): the
    next occurrence is 08:00 the same morning — not 19:59 as the
    retired rolling window computed. A cutoff at 07:58:59 is tier-0; a
    stronger-leadership cutoff at 08:00:01 is tier-1."""
    # Beijing 2026-07-21 07:59; true next grid point 08:00.
    now = datetime(2026, 7, 20, 23, 59, tzinfo=UTC)
    boundary = datetime(2026, 7, 21, 0, 0, tzinfo=UTC)
    keys = _ranked_keys(
        {
            # Cutoff 08:00:01 — after the boundary: tier-1 (under the
            # rolling window, whose boundary was 19:59, it would have
            # been tier-0 and ranked first on leadership).
            "m-strong-morning": (boundary + timedelta(seconds=61), "0.20"),
            # Cutoff 07:58:59 — before the boundary: tier-0.
            "m-urgent": (boundary - timedelta(seconds=1), "0.02"),
        },
        now,
    )
    assert keys == ["m-urgent", "m-strong-morning"]


def test_rank_deadline_tier_at_1950_does_not_over_admit():
    """Prove the 19:50 tier does NOT over-admit non-urgent candidates:
    with the true 20:00 boundary, ONLY the pre-20:00 cutoff is hoisted
    to tier-0. A cluster of stronger-leadership later cutoffs (21:30,
    23:00, next-day 02:00 — all before next-day 08:00, hence all
    wrongly tier-0 under the retired rolling window, where the weakest
    urgent candidate would have ranked LAST) stay tier-1 and keep their
    pure leadership order behind the single urgent candidate."""
    # Beijing 19:50 on 2026-07-20; true next grid point 20:00.
    now = datetime(2026, 7, 20, 11, 50, tzinfo=UTC)
    keys = _ranked_keys(
        {
            # Cutoff 19:59:59 — the only pre-20:00 cutoff: tier-0, but
            # the weakest leader of the whole manifest.
            "m-urgent": (now + timedelta(minutes=9, seconds=59), "0.02"),
            # Cutoffs 21:30 / 23:00 / next-day 02:00 — all tier-1 at
            # 19:50 (after 20:00), ordered among themselves by
            # leadership (strongest first).
            "m-later-a": (now + timedelta(hours=1, minutes=40), "0.10"),
            "m-later-b": (now + timedelta(hours=3, minutes=10), "0.14"),
            "m-later-c": (now + timedelta(hours=6, minutes=10), "0.18"),
        },
        now,
    )
    # The single urgent candidate leads; the rest keep leadership
    # order, NOT kickoff order — proving they were never tier-0.
    assert keys == ["m-urgent", "m-later-c", "m-later-b", "m-later-a"]


def test_finalize_enqueues_quote_freshness_observations(tmp_path, storage):
    """PR-Q1 wiring smoke (#394): the REAL finalize_daily_run enqueues
    bypass-observation requests (zero network) keyed by the actual input
    fingerprint attempt, with research lineage resolvable afterwards."""
    from trader.daily import finalize_daily_run

    prepared = _prepare_one(tmp_path, storage)
    daily_run_dir = tmp_path / "runs" / prepared.run_id
    manifest = DailyManifest.model_validate_json(
        (daily_run_dir / "candidates.json").read_text(encoding="utf-8")
    )
    _write_research(daily_run_dir / "research" / "m001.json", "m1")

    result = finalize_daily_run(
        storage,
        _config(),
        tmp_path / "runs",
        prepared.run_id,
        NOW,
        lambda strategy_id, now: _preflight_report(strategy_id, ready=True),
    )
    assert result.run_id == prepared.run_id

    # the real input fingerprint used for this finalize attempt
    fingerprint = (daily_run_dir / "strategy-plan.inputs.sha256").read_text(
        encoding="utf-8"
    ).strip()

    rows = storage.conn.execute(
        "SELECT run_id, candidate_key, attempt_key, market_id, phase, status, "
        "decision_ts FROM quote_freshness_observations"
    ).fetchall()
    assert rows, "finalize must enqueue freshness observations"
    for r in rows:
        assert r["run_id"] == prepared.run_id
        assert r["attempt_key"] == fingerprint  # REAL attempt lineage id
        assert r["phase"] == "T24"
        assert r["status"] == "pending"  # enqueue-only, no sampling inline
        assert r["market_id"] in {c.market_id for c in manifest.candidates}
    # research lineage for the enqueued candidate is resolvable afterwards
    rid = storage.conn.execute(
        "SELECT id FROM research_runs WHERE market_id='m1'").fetchone()
    assert rid is not None

    # Review r6: run the sidecar against the REAL finalize output — the
    # first T24 research is saved under the BARE id (strategy_infix == "");
    # the sidecar must bind it and produce EXACTLY one observation/sample.
    from trader import quote_freshness as _qf

    class _SamplingPublic:
        def refresh_market(self, market_id, *, event_id=None, league=None):
            return _market(
                market_id, "Home", "Away",
                NOW + timedelta(hours=5),
            )

    counts = _qf.run_observe_job(storage.conn, _SamplingPublic(), run_id=prepared.run_id)
    assert counts["observed"] == 1
    obs = storage.conn.execute(
        "SELECT research_id, research_id_status, status, research_infix "
        "FROM quote_freshness_observations"
    ).fetchall()
    assert len(obs) == 1
    assert obs[0]["research_id"] == rid["id"]          # bound to the bare id
    assert obs[0]["research_id_status"] == "bound"
    assert obs[0]["status"] == "observed"
    assert obs[0]["research_infix"] == ""              # first T24 contract
    assert storage.conn.execute(
        "SELECT COUNT(*) n FROM quote_freshness_samples").fetchone()["n"] == 1
