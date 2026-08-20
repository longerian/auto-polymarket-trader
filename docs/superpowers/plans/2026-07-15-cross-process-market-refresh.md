> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Cross-Process Market Refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make saved Polymarket markets refresh with their persisted Gamma event identity in a new CLI process so strategy preflight reaches live price, tick-size, minimum-order, and risk gates.

**Architecture:** SQLite remains the source of truth for `market_id`, `event_id`, and `league`. Storage returns that identity, execution and quote paths pass it explicitly, and `PublicPolymarket` refreshes the exact event while retaining its in-memory mapping only for same-process calls. Missing identity fails closed instead of guessing that a market ID is an event ID.

**Tech Stack:** Python 3.12, Pydantic, SQLite, httpx, pytest, Ruff, Polymarket Gamma and CLOB APIs.

## Global Constraints

- Do not change strategy selection, sizing, risk caps, or minimum-order logic.
- Do not change credentials, signatures, wallet identity, or geoblock handling.
- Do not add any order submission or cancellation behavior.
- Do not add a Gamma discovery request to the normal refresh path.
- `daily-finalize` must remain read-only; real execution remains a separate manually approved command.
- Never print or persist private keys, API keys, secrets, or passphrases.

---

### Task 1: Expose Persisted Market Identity

**Files:**
- Modify: `trader/storage.py`
- Test: `tests/test_storage.py`
- Test: `tests/test_execution.py`

**Interfaces:**
- Produces: `MarketIdentity(event_id: str, league: str)`.
- Produces: `Storage.load_market_identity(market_id: str) -> MarketIdentity`.
- Extends: `Storage.load_executable_strategy()` result with `.event_id` and `.league`.

- [ ] **Step 1: Write failing storage tests**

Add assertions after the existing market snapshot setup in `tests/test_storage.py`:

```python
def test_load_market_identity_returns_persisted_event_and_league(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market("market-1"), datetime(2026, 7, 12, tzinfo=UTC))

    identity = db.load_market_identity("market-1")

    assert identity.event_id == "event-1"
    assert identity.league == "epl"


def test_load_market_identity_rejects_unknown_market(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(LookupError, match="market 'missing' does not exist"):
        db.load_market_identity("missing")
```

Extend `test_real_storage_loads_executable_strategy_and_active_submission` in
`tests/test_execution.py`:

```python
assert strategy.event_id == "event-1"
assert strategy.league == "epl"
```

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_storage.py::test_load_market_identity_returns_persisted_event_and_league tests/test_storage.py::test_load_market_identity_rejects_unknown_market tests/test_execution.py::test_real_storage_loads_executable_strategy_and_active_submission -q
```

Expected: failures because `load_market_identity` and the strategy identity
fields do not exist.

- [ ] **Step 3: Implement the minimal storage identity API**

In `trader/storage.py`, import `dataclass` and add:

```python
@dataclass(frozen=True)
class MarketIdentity:
    event_id: str
    league: str
```

Add the storage method:

```python
def load_market_identity(self, market_id: str) -> MarketIdentity:
    row = self.conn.execute(
        "SELECT event_id, league FROM markets WHERE market_id = ?",
        (market_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"market {market_id!r} does not exist")
    return MarketIdentity(event_id=row["event_id"], league=row["league"])
```

Extend the `load_executable_strategy` SELECT and returned namespace:

```python
SELECT
    strategies.*,
    markets.rules_verified,
    markets.event_id,
    markets.league,
    markets.market_id AS market_id
```

```python
strategy = SimpleNamespace(
    id=strategy_id,
    market_id=row["market_id"],
    event_id=row["event_id"],
    league=row["league"],
    status="ready" if row["status"] == "candidate" else row["status"],
    valid_until=valid_until,
    rules_verified=bool(row["rules_verified"]),
    mode=candidate.mode.value,
    covered_outcomes=candidate.covered_outcomes,
)
```

- [ ] **Step 4: Run the focused tests and verify GREEN**

Run the Step 2 command again.

Expected: all three selected tests pass.

- [ ] **Step 5: Commit Task 1**

```powershell
git add trader/storage.py tests/test_storage.py tests/test_execution.py
git commit -m "fix: expose persisted market identity"
```

---

### Task 2: Refresh an Explicit Gamma Event Without Process Memory

**Files:**
- Modify: `trader/polymarket_public.py`
- Test: `tests/test_polymarket_public.py`

**Interfaces:**
- Produces: `PublicPolymarket.refresh_market(market_id: str, *, event_id: str | None = None, league: str | None = None) -> FootballMarket`.
- Preserves: same-process scan then `refresh_market(market_id)` behavior.

- [ ] **Step 1: Write failing public-client tests**

Add to `tests/test_polymarket_public.py`:

```python
def test_refresh_market_uses_explicit_event_identity_without_prior_scan(
    public_client_factory,
):
    client = public_client_factory()

    market = client.refresh_market(
        "market-ars-che-home",
        event_id="event-ars-che-2026-08-02",
        league="epl",
    )

    assert market.market_id == "market-ars-che-home"
    assert market.event_id == "event-ars-che-2026-08-02"


def test_refresh_market_fails_closed_without_any_event_identity(
    public_client_factory,
):
    client = public_client_factory()

    with pytest.raises(MarketRejected, match="event id unavailable"):
        client.refresh_market("market-ars-che-home")
```

Keep the existing `test_refresh_market_refetches_single_event` unchanged to
prove the in-memory same-process path still works.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_polymarket_public.py::test_refresh_market_uses_explicit_event_identity_without_prior_scan tests/test_polymarket_public.py::test_refresh_market_fails_closed_without_any_event_identity tests/test_polymarket_public.py::test_refresh_market_refetches_single_event -q
```

Expected: the explicit keyword test fails because the method does not accept
the new arguments, and the missing-identity test makes the old guessed request.

- [ ] **Step 3: Implement explicit identity resolution**

Replace `refresh_market` identity selection in
`trader/polymarket_public.py` with:

```python
def refresh_market(
    self,
    market_id: str,
    *,
    event_id: str | None = None,
    league: str | None = None,
) -> FootballMarket:
    cached_event_id, cached_league = self._market_events.get(
        market_id, ("", "")
    )
    resolved_event_id = event_id or cached_event_id
    known_league = league or cached_league
    if not resolved_event_id:
        raise MarketRejected("event id unavailable")

    event = self.request_json(f"{GAMMA}/events/{resolved_event_id}")
    resolved_league = known_league or str(
        event.get("sport")
        or event.get("league")
        or event.get("competition")
        or ""
    )
    parsed = self._parse_three_way_event(event, resolved_league or "epl")
    if parsed is None:
        raise MarketRejected("requires exactly three outcomes")
    event_market_ids = {
        str(item.get("id")) for item in event.get("markets", ())
    }
    if market_id not in event_market_ids:
        raise MarketRejected("refreshed event does not contain requested market")
    market = self._attach_books(parsed).model_copy(update={"market_id": market_id})
    self._market_events[market_id] = (market.event_id, market.competition)
    return market
```

- [ ] **Step 4: Run the focused tests and verify GREEN**

Run the Step 2 command again.

Expected: all three selected tests pass.

- [ ] **Step 5: Commit Task 2**

```powershell
git add trader/polymarket_public.py tests/test_polymarket_public.py
git commit -m "fix: refresh markets by explicit event identity"
```

---

### Task 3: Wire Strategy Preflight and Quote to Persisted Identity

**Files:**
- Modify: `trader/execution.py`
- Modify: `trader/cli.py`
- Test: `tests/test_execution.py`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Consumes: `strategy.event_id`, `strategy.league`, and `Storage.load_market_identity` from Task 1.
- Consumes: explicit keyword arguments on `PublicPolymarket.refresh_market` from Task 2.
- Produces: cross-process-safe `preflight-strategy`, `daily-finalize`, and `quote` behavior.

- [ ] **Step 1: Write failing wiring tests**

Extend `FakeStrategy` and `FakePublic` in `tests/test_execution.py`:

```python
@dataclass
class FakeStrategy:
    id: str = "s1"
    market_id: str = "m1"
    event_id: str = "event-1"
    league: str = "epl"
    status: str = "ready"
    valid_until: datetime = NOW + timedelta(hours=1)
    rules_verified: bool = True
    mode: str = "balanced"
    covered_outcomes: tuple[Outcome, ...] = (Outcome.HOME,)


class FakePublic:
    def __init__(self):
        self.geo_blocked = False
        self.closed = False
        self.token_id = "token-1"
        self.no_token_id = None
        self.best_ask = Decimal("0.80")
        self.no_ask = None
        self.tick_size = Decimal("0.01")
        self.min_order_size = Decimal("0.50")
        self.refresh_error = None
        self.refresh_identity = None

    def refresh_market(self, market_id, *, event_id=None, league=None):
        self.refresh_identity = (market_id, event_id, league)
        if self.refresh_error is not None:
            raise self.refresh_error
        return SimpleNamespace(
            market_id=market_id,
            closed=self.closed,
            quotes=[
                SimpleNamespace(
                    token_id=self.token_id,
                    no_token_id=self.no_token_id,
                    best_ask=self.best_ask,
                    no_ask=self.no_ask,
                    tick_size=self.tick_size,
                    min_order_size=self.min_order_size,
                )
            ],
        )
```

Add:

```python
def test_strategy_preflight_refreshes_persisted_event_identity(service):
    service, gateway = service

    report = service.preflight_strategy("s1", NOW)

    assert report.ready is True
    assert service.public.refresh_identity == ("m1", "event-1", "epl")
    assert gateway.post_count == 0
    assert gateway.cancel_count == 0
```

Replace `FakePublic` in `tests/test_end_to_end.py` with the compatible interface:

```python
class FakePublic:
    def __init__(self, market: FootballMarket):
        self.market = market
        self.refresh_identity = None

    def scan(self, leagues, starts_after, starts_before):
        _ = leagues, starts_after, starts_before
        return [self.market]

    def refresh_market(self, market_id, *, event_id=None, league=None):
        assert market_id == self.market.market_id
        assert event_id == self.market.event_id
        assert league == self.market.competition
        self.refresh_identity = (market_id, event_id, league)
        return self.market

    def check_geoblock(self):
        return type("Geo", (), {"blocked": False})()
```

Add a quote test using a fresh `CodexTraderApp` instance over the same SQLite
file:

```python
def test_quote_refreshes_saved_market_in_a_new_app_process(tmp_path):
    db_path = tmp_path / "trader.db"
    first_public = FakePublic(_market())
    first = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=first_public,
    )
    first.storage.save_market_snapshot(_market(), NOW)

    second_public = FakePublic(_market())
    second = CodexTraderApp(
        config_path=_daily_config(tmp_path),
        db_path=db_path,
        public=second_public,
    )

    assert second.quote(market_id="m1") == "quoted market: m1"
    assert second_public.refresh_identity == ("m1", "event-1", "epl")
```

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
python -m pytest tests/test_execution.py::test_strategy_preflight_refreshes_persisted_event_identity tests/test_end_to_end.py::test_quote_refreshes_saved_market_in_a_new_app_process -q
```

Expected: failures because execution and quote do not yet pass persisted
identity.

- [ ] **Step 3: Pass strategy identity during preflight**

In `trader/execution.py`, replace the refresh call with:

```python
market = self.public.refresh_market(
    strategy.market_id,
    event_id=strategy.event_id,
    league=strategy.league,
)
```

- [ ] **Step 4: Pass stored identity in the quote command**

In `trader/cli.py`, update `quote`:

```python
def quote(self, *, market_id: str) -> str:
    now = datetime.now(UTC)
    identity = self.storage.load_market_identity(market_id)
    market = self.public.refresh_market(
        market_id,
        event_id=identity.event_id,
        league=identity.league,
    )
    self.storage.save_market_snapshot(market, now)
    return f"quoted market: {market.market_id}"
```

- [ ] **Step 5: Run the focused tests and verify GREEN**

Run the Step 2 command again.

Expected: both selected tests pass and both assert zero order/cancel side
effects where applicable.

- [ ] **Step 6: Run the daily workflow regression tests**

Run:

```powershell
python -m pytest tests/test_daily.py tests/test_end_to_end.py -q
```

Expected: all daily and end-to-end tests pass.

- [ ] **Step 7: Commit Task 3**

```powershell
git add trader/execution.py trader/cli.py tests/test_execution.py tests/test_end_to_end.py
git commit -m "fix: persist identity across market refreshes"
```

---

### Task 4: Full Verification and First Live Read-Only Recheck

**Files:**
- Verify: all tracked source and test files
- Runtime artifacts only: `runs/20260715T142625Z/strategy-plan.json`, `runs/20260715T142625Z/strategy-plan.md`

**Interfaces:**
- Consumes: completed Tasks 1-3.
- Produces: evidence that the original 404 path is gone and the strategy reaches its actual live gates without an order or cancellation.

- [ ] **Step 1: Run the complete automated test suite**

Run:

```powershell
python -m pytest
```

Expected: all tests pass with zero failures.

- [ ] **Step 2: Run the complete lint suite**

Run:

```powershell
python -m ruff check .
```

Expected: `All checks passed!`.

- [ ] **Step 3: Verify the worktree diff and branch state**

Run:

```powershell
git diff --check
git status --short --branch
```

Expected: no whitespace errors; only intentional changes remain before the
final commit, or a clean branch after the task commits.

- [ ] **Step 4: Re-run the exact conservative read-only preflight**

Run:

```powershell
python trader.py preflight-strategy --strategy daily-20260715T142625Z-m001-conservative
```

Expected: the output must not contain `PublicDataUnavailable` caused by
`/events/2891165`. It must report current ask, tick size, minimum shares, risk
budget, and either READY or an explicit NO TRADE reason. It must include
`side_effects=none` and send no order or cancellation.

- [ ] **Step 5: Regenerate the finalized daily plan safely**

Because finalization refuses to overwrite an existing plan, preserve the first
run as audit evidence and prepare a fresh run while capturing its generated ID:

```powershell
$prepareOutput = python trader.py daily-prepare --hours 48
$prepareOutput
$runId = [regex]::Match(
    $prepareOutput,
    'daily run prepared: ([0-9]{8}T[0-9]{6}Z)'
).Groups[1].Value
if (-not $runId) { throw "daily run id was not found" }
```

Read `runs/$runId/candidates.json`, conduct current source-backed Codex research,
and create one JSON file per researched candidate under
`runs/$runId/research/` using the exact contract in
`runs/$runId/research-brief.md`. Every research `market_id` must equal its
candidate market ID. Then run:

```powershell
python trader.py daily-finalize --run $runId
```

Expected: finalization reaches the actual conservative strategy gates and
prints `No order or cancellation was sent.` in the generated plan. Do not run
`execute`.

- [ ] **Step 6: Push the verified branch**

```powershell
git push origin codex/implement-mvp
```

Expected: the private remote branch advances to the verified implementation
commits.
