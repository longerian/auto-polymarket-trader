> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Codex-Driven Polymarket Football Trader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a lightweight Codex-operated Python CLI that researches supported 90-minute football markets, produces fixed-risk single/double-result strategies, executes manually approved Polymarket orders, records all state in SQLite, and reports performance trends.

**Architecture:** Codex remains the researcher and orchestrator. The repository provides focused deterministic modules for configuration/domain models, SQLite persistence, public Polymarket market data, research-contract validation, strategy/risk calculation, authenticated execution, reconciliation, and reporting; `trader.py` is the only user-facing entry point.

**Tech Stack:** Python 3.12+, standard-library `argparse`/`sqlite3`/`tomllib`, Pydantic 2, HTTPX, Matplotlib, Polymarket `py-clob-client-v2==1.0.2`, pytest, Ruff.

## Global Constraints

- Supported competitions: EPL, La Liga, Bundesliga, Serie A, Ligue 1, UCL, UEL, and FIFA World Cup.
- Supported market only: 90-minute home win/draw/away, including stoppage time and excluding extra time and penalties.
- Market probabilities are the numeric baseline; Codex outputs ranking, `low/medium/high` confidence, market consistency, evidence, and veto—not adjusted probabilities.
- Conservative covers the first two ranked outcomes; aggressive covers the first; balanced covers one only when the first market probability is at least 60%, otherwise two.
- Match risk is `min(equity * 1%, $5, daily remaining, open-risk remaining)`; daily risk is `min(equity * 5%, $25)`; total unresolved risk is `min(equity * 10%, $50)`.
- Default execution mode is `manual`; `auto` must be explicitly configured and never changes risk limits.
- First release uses GTD limit orders with a maximum accepted price and always fails closed on stale data, unclear rules, geo-blocking, storage failure, or inconsistent remote state.
- T-24 GTD orders expire at T-2; T-2 orders expire 60 seconds before kickoff.
- Secrets never enter SQLite, reports, logs, fixtures, or Git.
- SQLite is the system of record; Decimal values are persisted as canonical strings, never binary floats.
- No FastAPI, Redis, Celery, browser UI, paper-matching engine, external search/LLM API, or Kelly sizing.

---

## File Map

- `pyproject.toml`: package metadata, dependency ranges, pytest and Ruff configuration.
- `config.toml`: non-secret competition, timing, execution, and risk defaults.
- `.env.example`: names of required live-trading environment variables without values.
- `AGENTS.md`: durable Codex T-24/T-2 research and execution instructions.
- `README.md`: operator quickstart, command reference, safety gates, and live activation steps.
- `trader.py`: tiny executable wrapper calling `trader.cli.main()`.
- `trader/models.py`: shared Pydantic enums and immutable domain models.
- `trader/config.py`: TOML and environment configuration loading.
- `trader/schema.sql`: SQLite schema and indexes.
- `trader/storage.py`: transactions, repositories, idempotency, snapshots, and aggregates.
- `trader/polymarket_public.py`: Gamma/CLOB/Data public HTTP adapter and market parsing.
- `trader/research.py`: Codex research JSON schema and validation.
- `trader/strategy.py`: probability normalization and single/double-result candidate construction.
- `trader/risk.py`: fixed maximum-loss budgets and order sizing.
- `trader/polymarket_live.py`: authenticated SDK boundary, secret loading, order/cancel/query operations.
- `trader/execution.py`: preflight, manual/auto authorization, idempotent submission, sync, and kill switch.
- `trader/reporting.py`: realized/unrealized P&L, benchmark comparison, CSV, and static charts.
- `trader/cli.py`: argument parsing and command orchestration.
- `tests/fixtures/*.json`: sanitized Gamma/CLOB/Data responses and research samples.
- `tests/conftest.py`: shared Decimal market, research, HTTP, SDK, storage, and service factories.
- `tests/test_*.py`: unit, adapter, storage, CLI, and integration tests.

---

### Task 1: Project Foundation, Configuration, and Domain Types

**Files:**
- Create: `pyproject.toml`
- Create: `config.toml`
- Create: `.env.example`
- Create: `trader/__init__.py`
- Create: `trader/models.py`
- Create: `trader/config.py`
- Create: `tests/conftest.py`
- Test: `tests/test_config.py`
- Test: `tests/test_models.py`

**Interfaces:**
- Produces: `load_config(path: Path) -> AppConfig`.
- Produces: `Outcome`, `Confidence`, `MarketConsistency`, `StrategyMode`, `ExecutionMode`, `OutcomeQuote`, `FootballMarket`, `ResearchAssessment`, `StrategyCandidate`, `OrderDraft`.

- [ ] **Step 1: Write failing configuration and model tests**

```python
# tests/test_config.py
from decimal import Decimal
from pathlib import Path
from trader.config import load_config

def test_load_config_uses_confirmed_risk_defaults(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('[execution]\nmode="manual"\n', encoding="utf-8")
    config = load_config(path)
    assert config.execution.mode.value == "manual"
    assert config.risk.match_fraction == Decimal("0.01")
    assert config.risk.match_cap == Decimal("5")
    assert config.risk.daily_fraction == Decimal("0.05")
    assert config.risk.daily_cap == Decimal("25")
    assert config.risk.open_fraction == Decimal("0.10")
    assert config.risk.open_cap == Decimal("50")
    assert config.risk.balanced_single_threshold == Decimal("0.60")

# tests/test_models.py
import pytest
from trader.models import Confidence, MarketConsistency, Outcome, ResearchAssessment

def test_research_ranking_must_contain_three_unique_outcomes():
    with pytest.raises(ValueError, match="three unique outcomes"):
        ResearchAssessment(
            market_id="m1", ranking=[Outcome.HOME, Outcome.HOME, Outcome.AWAY],
            confidence=Confidence.HIGH, market_consistency=MarketConsistency.ALIGNED,
            veto=False, veto_reasons=[], evidence=[]
        )
```

- [ ] **Step 2: Run tests and verify the import failure**

Run: `python -m pytest tests/test_config.py tests/test_models.py -v`

Expected: FAIL during collection with `ModuleNotFoundError: No module named 'trader'`.

- [ ] **Step 3: Add packaging, dependencies, models, and config loader**

```toml
# pyproject.toml
[build-system]
requires = ["hatchling>=1.26,<2"]
build-backend = "hatchling.build"

[project]
name = "auto-polymarket-trader"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "httpx>=0.28,<1",
  "matplotlib>=3.9,<4",
  "pydantic>=2.10,<3",
  "py-clob-client-v2==1.0.2",
]

[project.optional-dependencies]
dev = ["pytest>=8.3,<10", "pytest-cov>=6,<8", "ruff>=0.9,<1"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.ruff]
line-length = 100
target-version = "py312"
```

```python
# trader/models.py (core definitions; include every field shown)
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, model_validator

class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)

class Outcome(StrEnum): HOME="home"; DRAW="draw"; AWAY="away"
class Confidence(StrEnum): LOW="low"; MEDIUM="medium"; HIGH="high"
class MarketConsistency(StrEnum): ALIGNED="aligned"; CONFLICT="conflict"; UNCLEAR="unclear"
class StrategyMode(StrEnum): CONSERVATIVE="conservative"; BALANCED="balanced"; AGGRESSIVE="aggressive"
class ExecutionMode(StrEnum): MANUAL="manual"; AUTO="auto"

class Evidence(FrozenModel):
    url: str
    published_at: datetime | None = None
    summary: str = Field(min_length=1)
    reliability: str = Field(min_length=1)

class ResearchAssessment(FrozenModel):
    market_id: str
    ranking: tuple[Outcome, Outcome, Outcome]
    confidence: Confidence
    market_consistency: MarketConsistency
    veto: bool
    veto_reasons: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()

    @model_validator(mode="after")
    def unique_ranking(self):
        if len(set(self.ranking)) != 3:
            raise ValueError("ranking must contain three unique outcomes")
        return self

class OutcomeQuote(FrozenModel):
    outcome: Outcome
    yes_token_id: str
    no_token_id: str
    yes_bid: Decimal
    yes_ask: Decimal
    no_bid: Decimal
    no_ask: Decimal
    min_size: Decimal
    tick_size: Decimal

class FootballMarket(FrozenModel):
    market_id: str
    event_id: str
    league: str
    title: str
    starts_at: datetime
    rules: str
    rules_verified: bool
    neg_risk: bool
    quotes: tuple[OutcomeQuote, OutcomeQuote, OutcomeQuote]

class StrategyCandidate(FrozenModel):
    market_id: str
    mode: StrategyMode
    covered: tuple[Outcome, ...]
    token_id: str
    token_outcome: str
    unit_cost: Decimal
    coverage_probability: Decimal
    unit_profit_if_hit: Decimal
    hit_roi: Decimal
    full_loss_probability: Decimal

class OrderDraft(FrozenModel):
    strategy_id: str
    token_id: str
    price: Decimal
    shares: Decimal
    max_loss: Decimal
    expires_at: datetime
```

```python
# trader/config.py
from decimal import Decimal
from pathlib import Path
import tomllib
from pydantic import BaseModel, Field
from trader.models import ExecutionMode

class RiskConfig(BaseModel):
    match_fraction: Decimal = Decimal("0.01")
    match_cap: Decimal = Decimal("5")
    daily_fraction: Decimal = Decimal("0.05")
    daily_cap: Decimal = Decimal("25")
    open_fraction: Decimal = Decimal("0.10")
    open_cap: Decimal = Decimal("50")
    balanced_single_threshold: Decimal = Decimal("0.60")

class ExecutionConfig(BaseModel):
    mode: ExecutionMode = ExecutionMode.MANUAL
    stale_after_seconds: int = 30

class AppConfig(BaseModel):
    database_path: Path = Path("data/trader.db")
    leagues: tuple[str, ...] = ("epl", "lal", "bun", "sea", "fl1", "ucl", "uel", "fif")
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)

def load_config(path: Path = Path("config.toml")) -> AppConfig:
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return AppConfig.model_validate(data)
```

- [ ] **Step 4: Add confirmed defaults to `config.toml` and secret names to `.env.example`**

```toml
[risk]
match_fraction = "0.01"
match_cap = "5"
daily_fraction = "0.05"
daily_cap = "25"
open_fraction = "0.10"
open_cap = "50"
balanced_single_threshold = "0.60"

[execution]
mode = "manual"
stale_after_seconds = 30
```

```dotenv
POLYMARKET_PRIVATE_KEY=
POLYMARKET_API_KEY=
POLYMARKET_API_SECRET=
POLYMARKET_API_PASSPHRASE=
POLYMARKET_FUNDER_ADDRESS=
POLYMARKET_SIGNATURE_TYPE=3
```

- [ ] **Step 5: Install and verify**

Run: `python -m pip install -e ".[dev]"`

Run: `python -m pytest tests/test_config.py tests/test_models.py -v`

Expected: all tests PASS.

- [ ] **Step 6: Commit foundation**

```powershell
git add pyproject.toml config.toml .env.example trader/__init__.py trader/models.py trader/config.py tests/conftest.py tests/test_config.py tests/test_models.py
git commit -m "feat: add trader configuration and domain models"
```

---

### Task 2: SQLite Schema and Transactional Repository

**Files:**
- Create: `trader/schema.sql`
- Create: `trader/storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Consumes: domain models from Task 1.
- Produces: `Storage.open(path)`, `Storage.initialize()`, `Storage.transaction()`, `save_market_snapshot`, `save_research`, `save_strategy`, `reserve_submission`, `update_order`, `latest_account_snapshot`, `risk_totals`, and query helpers used by execution/reporting.

- [ ] **Step 1: Write failing transaction and idempotency tests**

```python
from pathlib import Path
import pytest
from trader.storage import DuplicateSubmission, Storage

def test_schema_and_submission_idempotency(tmp_path: Path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.reserve_submission("key-1", "strategy-1", "2026-07-12T00:00:00Z")
    with pytest.raises(DuplicateSubmission):
        db.reserve_submission("key-1", "strategy-1", "2026-07-12T00:00:01Z")

def test_transaction_rolls_back_on_failure(tmp_path: Path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO audit_events(kind, payload_json) VALUES (?, ?)", ("x", "{}"))
            raise RuntimeError("stop")
    assert db.scalar("SELECT COUNT(*) FROM audit_events") == 0
```

- [ ] **Step 2: Run tests and verify missing storage module**

Run: `python -m pytest tests/test_storage.py -v`

Expected: FAIL with `ModuleNotFoundError: trader.storage`.

- [ ] **Step 3: Create normalized schema with required uniqueness**

```sql
-- trader/schema.sql
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS markets (
  market_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, league TEXT NOT NULL,
  title TEXT NOT NULL, starts_at TEXT NOT NULL, rules TEXT NOT NULL,
  rules_verified INTEGER NOT NULL, neg_risk INTEGER NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_snapshots (
  id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
  captured_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS research_runs (
  id TEXT PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
  phase TEXT NOT NULL CHECK(phase IN ('T24','T2')), created_at TEXT NOT NULL,
  assessment_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategies (
  id TEXT PRIMARY KEY, research_id TEXT NOT NULL REFERENCES research_runs(id),
  market_id TEXT NOT NULL REFERENCES markets(market_id), mode TEXT NOT NULL,
  is_baseline INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
  valid_until TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
  strategy_id TEXT NOT NULL REFERENCES strategies(id), remote_order_id TEXT UNIQUE,
  status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fills (
  trade_id TEXT PRIMARY KEY, order_id INTEGER REFERENCES orders(id),
  matched_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS position_snapshots (
  id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlements (
  market_id TEXT PRIMARY KEY REFERENCES markets(market_id), resolved_at TEXT NOT NULL,
  winning_outcome TEXT NOT NULL, realized_pnl TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_snapshots (
  id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, cash TEXT NOT NULL,
  position_value TEXT NOT NULL, equity TEXT NOT NULL, open_risk TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS performance_snapshots (
  day TEXT PRIMARY KEY, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  kind TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_market_time ON market_snapshots(market_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_orders_strategy ON orders(strategy_id);
```

- [ ] **Step 4: Implement transaction and idempotency primitives**

```python
# trader/storage.py
from contextlib import contextmanager
from pathlib import Path
import sqlite3

class DuplicateSubmission(RuntimeError): pass

class Storage:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> "Storage":
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite3.connect(path))

    def initialize(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        self.conn.executescript(schema)

    @contextmanager
    def transaction(self):
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def reserve_submission(self, key: str, strategy_id: str, created_at: str) -> int:
        try:
            with self.transaction() as conn:
                cur = conn.execute(
                    "INSERT INTO orders(idempotency_key,strategy_id,status,created_at,updated_at,payload_json) VALUES(?,?,?,?,?,?)",
                    (key, strategy_id, "pending_submit", created_at, created_at, "{}"),
                )
                return int(cur.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise DuplicateSubmission(key) from exc

    def scalar(self, sql: str, params: tuple = ()):
        return self.conn.execute(sql, params).fetchone()[0]
```

- [ ] **Step 5: Add repository methods with JSON serialization and Decimal strings**

Add these exact repository signatures and use `model_dump_json()` for Pydantic payloads:

```python
def save_market_snapshot(self, market: FootballMarket, captured_at: datetime) -> int: ...
def save_research(self, research_id: str, phase: str, assessment: ResearchAssessment, created_at: datetime) -> None: ...
def save_strategy(self, strategy_id: str, research_id: str, candidate: StrategyCandidate,
                  valid_until: datetime, is_baseline: bool = False) -> None: ...
def update_order(self, local_id: int, *, status: str, remote_order_id: str | None,
                 payload_json: str, updated_at: datetime) -> None: ...
def latest_account_snapshot(self) -> sqlite3.Row | None: ...
def risk_totals(self, day: date) -> tuple[Decimal, Decimal]: ...
```

`risk_totals` must sum the `max_loss` stored in strategy/order payloads for live, matched, and pending submissions only; cancelled, rejected, expired, and settled rows contribute zero. Add assertions that `Decimal("0.80")` persists as `"0.80"` and UTC ISO-8601 timestamps sort correctly.

- [ ] **Step 6: Run storage tests and commit**

Run: `python -m pytest tests/test_storage.py -v`

Expected: all tests PASS.

```powershell
git add trader/schema.sql trader/storage.py tests/test_storage.py
git commit -m "feat: add transactional SQLite storage"
```

---

### Task 3: Public Polymarket Discovery, Order Books, and Rule Verification

**Files:**
- Create: `trader/polymarket_public.py`
- Create: `tests/fixtures/gamma_soccer_event.json`
- Create: `tests/fixtures/clob_books.json`
- Test: `tests/test_polymarket_public.py`

**Interfaces:**
- Produces: `verify_regulation_rules(text: str) -> bool`.
- Produces: `PublicPolymarket.scan(leagues, starts_after, starts_before) -> list[FootballMarket]`.
- Produces: `PublicPolymarket.refresh_market(market_id) -> FootballMarket` and `check_geoblock() -> GeoStatus`.

- [ ] **Step 1: Save sanitized fixtures and write failing parser tests**

The Gamma fixture must contain one `moneyline` event with three named home/draw/away markets, `negRisk: true`, start time, and rules containing “regulation time including stoppage time” plus exclusion of extra time and penalties. The CLOB fixture must contain Yes/No token IDs, bids, asks, `min_order_size`, and `tick_size` for all three outcomes.

```python
from datetime import datetime, timezone
from pathlib import Path
import json
from trader.polymarket_public import PublicPolymarket, verify_regulation_rules

def test_rule_verifier_rejects_ambiguous_rules():
    assert verify_regulation_rules("Winner of the match") is False
    assert verify_regulation_rules(
        "Resolves on regulation time including stoppage time; extra time and penalties do not count."
    ) is True

def test_parse_three_way_moneyline(fake_http):
    client = PublicPolymarket(fake_http)
    markets = client.scan(
        ("epl",), datetime(2026, 8, 1, tzinfo=timezone.utc),
        datetime(2026, 8, 3, tzinfo=timezone.utc)
    )
    assert len(markets) == 1
    assert markets[0].rules_verified is True
    assert [q.outcome.value for q in markets[0].quotes] == ["home", "draw", "away"]
```

- [ ] **Step 2: Run parser tests and verify failure**

Run: `python -m pytest tests/test_polymarket_public.py -v`

Expected: FAIL because `trader.polymarket_public` does not exist.

- [ ] **Step 3: Implement injected HTTP adapter and strict rule verifier**

```python
# trader/polymarket_public.py
from dataclasses import dataclass
from datetime import datetime
import httpx

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

@dataclass(frozen=True)
class GeoStatus:
    blocked: bool
    country: str
    region: str

class MarketRejected(ValueError): pass
class PublicDataUnavailable(RuntimeError): pass

def verify_regulation_rules(text: str) -> bool:
    value = " ".join(text.lower().split())
    regulation = "regulation time" in value or "90 minutes" in value
    stoppage = "stoppage" in value or "injury time" in value
    excludes_extra = "extra time" in value and ("does not" in value or "not include" in value or "do not count" in value)
    excludes_penalties = "penalt" in value and ("does not" in value or "not include" in value or "do not count" in value)
    return regulation and stoppage and excludes_extra and excludes_penalties

class PublicPolymarket:
    def __init__(self, http: httpx.Client): self.http = http
    def check_geoblock(self) -> GeoStatus:
        data = self.http.get("https://polymarket.com/api/geoblock").raise_for_status().json()
        return GeoStatus(bool(data["blocked"]), data.get("country", ""), data.get("region", ""))
```

Wrap idempotent public GET requests in `request_json`: attempt at most three times for timeout, HTTP 429, or HTTP 5xx, with injected sleeper delays `0.25` then `0.50` seconds; never retry other 4xx responses. Tests inject `sleep=lambda _: None` and assert exactly three calls before `PublicDataUnavailable`.

- [ ] **Step 4: Implement `/sports` to tag mapping, `/events` discovery, and batched `/books` retrieval**

Implement this request sequence and keep event parsing isolated:

```python
def scan(self, leagues, starts_after, starts_before):
    sports = self.http.get(f"{GAMMA}/sports").raise_for_status().json()
    tags = {row["sport"]: row["tags"].split(",")[-1] for row in sports if row["sport"] in leagues}
    results = []
    for league, tag_id in tags.items():
        events = self.http.get(f"{GAMMA}/events", params={
            "tag_id": tag_id, "active": "true", "closed": "false",
            "start_date_min": starts_after.isoformat(), "start_date_max": starts_before.isoformat(),
        }).raise_for_status().json()
        for event in events:
            parsed = self._parse_three_way_event(event, league)
            if parsed is not None:
                results.append(self._attach_books(parsed))
    return results
```

`_parse_three_way_event` must require exactly three `sportsMarketType == "moneyline"` outcomes and a verified rules string. `_attach_books` must batch-fetch all six token books and raise `MarketRejected("missing order book")` if any token is absent.

- [ ] **Step 5: Test HTTP errors and ambiguous events**

Add this parameterized rejection test; fixture mutations must target one failure at a time:

```python
@pytest.mark.parametrize("mutation, reason", [
    ("missing_draw", "requires exactly three outcomes"),
    ("empty_book", "missing order book"),
    ("non_moneyline", "unsupported sports market type"),
    ("unclear_rules", "90-minute rules not verified"),
])
def test_invalid_events_fail_closed(public_client_factory, mutation, reason):
    client = public_client_factory(mutation)
    with pytest.raises(MarketRejected, match=reason):
        client.scan(("epl",), START, END)
```

Add a separate `httpx.TimeoutException` test and assert it is converted to `PublicDataUnavailable` without returning partial markets.

- [ ] **Step 6: Run tests and commit**

Run: `python -m pytest tests/test_polymarket_public.py -v`

Expected: all tests PASS.

```powershell
git add trader/polymarket_public.py tests/fixtures tests/test_polymarket_public.py
git commit -m "feat: discover verified football markets"
```

---

### Task 4: Codex Research Contract and Veto Rules

**Files:**
- Create: `trader/research.py`
- Create: `tests/fixtures/research_high_aligned.json`
- Test: `tests/test_research.py`

**Interfaces:**
- Produces: `load_research(path: Path, expected_market_id: str) -> ResearchAssessment`.
- Produces: `research_is_tradeable(assessment) -> tuple[bool, tuple[str, ...]]`.

- [ ] **Step 1: Write failing validation and gate tests**

```python
from pathlib import Path
from trader.models import Confidence, MarketConsistency
from trader.research import load_research, research_is_tradeable

def test_high_aligned_research_is_tradeable(fixtures: Path):
    result = load_research(fixtures / "research_high_aligned.json", "m1")
    assert result.confidence is Confidence.HIGH
    assert research_is_tradeable(result) == (True, ())

def test_low_or_conflicting_research_is_rejected(make_research):
    low = make_research(confidence="low")
    conflict = make_research(market_consistency="conflict")
    assert research_is_tradeable(low)[0] is False
    assert research_is_tradeable(conflict)[0] is False
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_research.py -v`

Expected: FAIL because `trader.research` does not exist.

- [ ] **Step 3: Implement strict UTF-8 JSON loading and fail-closed gates**

```python
# trader/research.py
import json
from pathlib import Path
from pydantic import ValidationError
from trader.models import Confidence, MarketConsistency, ResearchAssessment

class ResearchError(ValueError): pass

def load_research(path: Path, expected_market_id: str) -> ResearchAssessment:
    try:
        assessment = ResearchAssessment.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ResearchError(str(exc)) from exc
    if assessment.market_id != expected_market_id:
        raise ResearchError("research market_id does not match requested market")
    if not assessment.evidence:
        raise ResearchError("research requires at least one evidence source")
    return assessment

def research_is_tradeable(a: ResearchAssessment) -> tuple[bool, tuple[str, ...]]:
    reasons = list(a.veto_reasons)
    if a.veto: reasons.append("research veto")
    if a.confidence is Confidence.LOW: reasons.append("low research confidence")
    if a.market_consistency is not MarketConsistency.ALIGNED:
        reasons.append("AI ranking is not aligned with market ranking")
    return (not reasons, tuple(dict.fromkeys(reasons)))
```

- [ ] **Step 4: Add fixture with evidence URLs and complete ranking**

The fixture must use `home`, `draw`, `away`, include two independent source URLs, `confidence: high`, `market_consistency: aligned`, and `veto: false`. Add rejection tests for duplicate ranking, missing evidence, wrong market ID, malformed timestamp, and empty summary.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_research.py -v`

Expected: all tests PASS.

```powershell
git add trader/research.py tests/fixtures/research_high_aligned.json tests/test_research.py
git commit -m "feat: validate Codex research assessments"
```

---

### Task 5: Probability Normalization and Strategy Construction

**Files:**
- Create: `trader/strategy.py`
- Test: `tests/test_strategy.py`

**Interfaces:**
- Consumes: `FootballMarket`, `ResearchAssessment`, `StrategyMode`.
- Produces: `normalized_probabilities(market) -> dict[Outcome, Decimal]`.
- Produces: `build_candidate(market, research, mode, balanced_threshold) -> StrategyCandidate`.

- [ ] **Step 1: Write failing 51/29/20 strategy tests**

```python
from decimal import Decimal
from trader.models import Outcome, StrategyMode
from trader.strategy import build_candidate, normalized_probabilities

def test_confirmed_example_builds_conservative_home_or_draw(market_51_29_20, research_home_draw_away):
    c = build_candidate(market_51_29_20, research_home_draw_away, StrategyMode.CONSERVATIVE, Decimal("0.60"))
    assert c.covered == (Outcome.HOME, Outcome.DRAW)
    assert c.token_outcome == "No"
    assert c.unit_cost == Decimal("0.80")
    assert c.coverage_probability == Decimal("0.80")
    assert c.unit_profit_if_hit == Decimal("0.20")
    assert c.hit_roi == Decimal("0.25")
    assert c.full_loss_probability == Decimal("0.20")

def test_balanced_uses_two_results_below_sixty_percent(market_51_29_20, research_home_draw_away):
    c = build_candidate(market_51_29_20, research_home_draw_away, StrategyMode.BALANCED, Decimal("0.60"))
    assert c.covered == (Outcome.HOME, Outcome.DRAW)

def test_aggressive_uses_first_ranked_result(market_51_29_20, research_home_draw_away):
    c = build_candidate(market_51_29_20, research_home_draw_away, StrategyMode.AGGRESSIVE, Decimal("0.60"))
    assert c.covered == (Outcome.HOME,)
    assert c.unit_cost == Decimal("0.51")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_strategy.py -v`

Expected: FAIL because `trader.strategy` does not exist.

- [ ] **Step 3: Implement Decimal-only normalization and coverage selection**

```python
# trader/strategy.py
from decimal import Decimal
from trader.models import FootballMarket, Outcome, ResearchAssessment, StrategyCandidate, StrategyMode

ONE = Decimal("1")

def normalized_probabilities(market: FootballMarket) -> dict[Outcome, Decimal]:
    mids = {q.outcome: (q.yes_bid + q.yes_ask) / 2 for q in market.quotes}
    total = sum(mids.values(), Decimal("0"))
    if total <= 0: raise ValueError("market midpoint total must be positive")
    return {outcome: value / total for outcome, value in mids.items()}

def build_candidate(market, research, mode, balanced_threshold):
    probs = normalized_probabilities(market)
    first, second, third = research.ranking
    cover_two = mode is StrategyMode.CONSERVATIVE or (
        mode is StrategyMode.BALANCED and probs[first] < balanced_threshold
    )
    if cover_two:
        excluded = third
        quote = next(q for q in market.quotes if q.outcome is excluded)
        covered, token, label, cost = (first, second), quote.no_token_id, "No", quote.no_ask
    else:
        quote = next(q for q in market.quotes if q.outcome is first)
        covered, token, label, cost = (first,), quote.yes_token_id, "Yes", quote.yes_ask
    if not market.rules_verified: raise ValueError("90-minute rules not verified")
    if not (Decimal("0") < cost < ONE): raise ValueError("unit cost must be between zero and one")
    probability = sum((probs[o] for o in covered), Decimal("0"))
    profit = ONE - cost
    return StrategyCandidate(
        market_id=market.market_id, mode=mode, covered=covered, token_id=token,
        token_outcome=label, unit_cost=cost, coverage_probability=probability,
        unit_profit_if_hit=profit, hit_roi=profit / cost,
        full_loss_probability=ONE - probability,
    )
```

- [ ] **Step 4: Add edge-case tests**

Test normalization when mids sum to `1.03`, balanced single-result behavior at exactly `0.60`, ranked-away favorite, unavailable No book, `unit_cost <= 0`, `unit_cost >= 1`, and unverified rules. Candidate creation must reject invalid costs and unverified rules.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_strategy.py -v`

Expected: all tests PASS.

```powershell
git add trader/strategy.py tests/test_strategy.py
git commit -m "feat: build fixed-coverage football strategies"
```

---

### Task 6: Fixed Maximum-Loss Budgets and Order Drafts

**Files:**
- Create: `trader/risk.py`
- Test: `tests/test_risk.py`

**Interfaces:**
- Produces: `RiskState(equity, daily_used, open_used)`.
- Produces: `match_budget(config, state) -> Decimal`.
- Produces: `strategy_expiry(starts_at, phase) -> datetime`.
- Produces: `size_order(strategy_id, candidate, budget, min_size, tick_size, expires_at) -> OrderDraft`.

- [ ] **Step 1: Write failing budget and sizing tests**

```python
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from trader.risk import RiskState, match_budget, size_order, strategy_expiry

def test_budget_applies_percentage_and_dollar_caps(risk_config):
    state = RiskState(equity=Decimal("1000"), daily_used=Decimal("22"), open_used=Decimal("49"))
    assert match_budget(risk_config, state) == Decimal("1")

def test_five_dollar_conservative_example_buys_6_25_shares(candidate_home_draw):
    draft = size_order(
        "s1", candidate_home_draw, Decimal("5"), Decimal("5"), Decimal("0.01"),
        datetime(2026, 7, 12, 12, tzinfo=timezone.utc)
    )
    assert draft.shares == Decimal("6.25")
    assert draft.max_loss == Decimal("5.0000")

def test_strategy_expiries_are_before_known_catalysts():
    kickoff = datetime(2026, 7, 12, 20, tzinfo=timezone.utc)
    assert strategy_expiry(kickoff, "T24") == kickoff - timedelta(hours=2)
    assert strategy_expiry(kickoff, "T2") == kickoff - timedelta(seconds=60)
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_risk.py -v`

Expected: FAIL because `trader.risk` does not exist.

- [ ] **Step 3: Implement budget calculation and round-down sizing**

```python
# trader/risk.py
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN
from trader.config import RiskConfig
from trader.models import OrderDraft, StrategyCandidate

@dataclass(frozen=True)
class RiskState:
    equity: Decimal
    daily_used: Decimal
    open_used: Decimal
    match_used: Decimal = Decimal("0")

def match_budget(c: RiskConfig, s: RiskState) -> Decimal:
    match_remaining = max(Decimal("0"), min(s.equity*c.match_fraction, c.match_cap)-s.match_used)
    daily_remaining = max(Decimal("0"), min(s.equity*c.daily_fraction, c.daily_cap)-s.daily_used)
    open_remaining = max(Decimal("0"), min(s.equity*c.open_fraction, c.open_cap)-s.open_used)
    return min(match_remaining, daily_remaining, open_remaining)

def strategy_expiry(starts_at: datetime, phase: str) -> datetime:
    if phase == "T24": return starts_at - timedelta(hours=2)
    if phase == "T2": return starts_at - timedelta(seconds=60)
    raise ValueError("phase must be T24 or T2")

def size_order(strategy_id, candidate, budget, min_size, tick_size, expires_at):
    if budget <= 0: raise ValueError("risk budget exhausted")
    shares = (budget / candidate.unit_cost).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    if shares < min_size: raise ValueError("sized order is below market minimum")
    price = candidate.unit_cost.quantize(tick_size, rounding=ROUND_DOWN)
    return OrderDraft(
        strategy_id=strategy_id, token_id=candidate.token_id, price=price,
        shares=shares, max_loss=price*shares, expires_at=expires_at
    )
```

- [ ] **Step 4: Add fail-closed tests**

Add explicit cases:

```python
@pytest.mark.parametrize("state", [
    RiskState(Decimal("0"), Decimal("0"), Decimal("0")),
    RiskState(Decimal("1000"), Decimal("25"), Decimal("0")),
    RiskState(Decimal("1000"), Decimal("0"), Decimal("50")),
])
def test_exhausted_budget_is_zero(risk_config, state):
    assert match_budget(risk_config, state) == Decimal("0")

def test_minimum_size_never_rounds_risk_up(candidate_home_draw):
    with pytest.raises(ValueError, match="below market minimum"):
        size_order("s", candidate_home_draw, Decimal("3"), Decimal("5"),
                   Decimal("0.01"), EXPIRES_AT)
```

Add `RiskState(Decimal("1000"), Decimal("0"), Decimal("0"), match_used=Decimal("4"))` and assert the remaining match budget is `Decimal("1")`.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_risk.py -v`

Expected: all tests PASS.

```powershell
git add trader/risk.py tests/test_risk.py
git commit -m "feat: size orders by fixed loss budgets"
```

---

### Task 7: Performance, Benchmark, CSV, and Trend Charts

**Files:**
- Create: `trader/reporting.py`
- Test: `tests/test_reporting.py`

**Interfaces:**
- Consumes: storage query rows for strategies, fills, settlements, positions, account snapshots, and untraded eligible markets.
- Produces: `compute_metrics(rows) -> PerformanceMetrics`.
- Produces: `write_report(storage, output_dir, days, mode, league) -> ReportPaths`.

- [ ] **Step 1: Write failing P&L, drawdown, and baseline tests**

```python
from decimal import Decimal
from trader.reporting import compute_drawdown, compute_selection_uplift

def test_max_drawdown_uses_equity_peak():
    curve = [Decimal("100"), Decimal("110"), Decimal("99"), Decimal("120")]
    assert compute_drawdown(curve) == Decimal("0.10")

def test_ai_selection_uplift_compares_same_mode_and_risk():
    selected = [{"pnl": Decimal("3")}, {"pnl": Decimal("-5")}]
    baseline = [{"pnl": Decimal("1")}, {"pnl": Decimal("-5")}, {"pnl": Decimal("-5")}]
    result = compute_selection_uplift(selected, baseline)
    assert result.selected_pnl == Decimal("-2")
    assert result.baseline_pnl == Decimal("-9")
    assert result.pnl_uplift == Decimal("7")
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_reporting.py -v`

Expected: FAIL because `trader.reporting` does not exist.

- [ ] **Step 3: Implement Decimal metrics and benchmark grouping**

```python
# trader/reporting.py
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

def compute_drawdown(values: list[Decimal]) -> Decimal:
    if not values: return Decimal("0")
    peak, worst = values[0], Decimal("0")
    for value in values:
        peak = max(peak, value)
        if peak > 0: worst = max(worst, (peak-value)/peak)
    return worst

@dataclass(frozen=True)
class SelectionUplift:
    selected_pnl: Decimal
    baseline_pnl: Decimal
    pnl_uplift: Decimal

@dataclass(frozen=True)
class PerformanceMetrics:
    total_pnl: Decimal
    max_drawdown: Decimal
    sample_count: int
    uplift: SelectionUplift

@dataclass(frozen=True)
class ReportPaths:
    csv: Path
    equity_png: Path
    drawdown_png: Path
    metrics: PerformanceMetrics

def compute_selection_uplift(selected, baseline):
    a = sum((r["pnl"] for r in selected), Decimal("0"))
    b = sum((r["pnl"] for r in baseline), Decimal("0"))
    return SelectionUplift(a, b, a-b)
```

- [ ] **Step 4: Implement report outputs**

Implement report files with explicit columns and a deterministic backend:

```python
import csv
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

CSV_FIELDS = ["day", "cash", "position_value", "equity", "realized_pnl",
              "unrealized_pnl", "open_risk", "sample_count", "max_drawdown",
              "selected_pnl", "baseline_pnl", "pnl_uplift"]

def sample_label(count: int) -> str:
    if count < 30: return "<30 observation only"
    if count <= 100: return "30-100 preliminary"
    return ">100 parameter review allowed"
```

`write_report` must use `csv.DictWriter(..., fieldnames=CSV_FIELDS)`, render equity and drawdown from account snapshots, and return paths for the CSV and both PNG files.

- [ ] **Step 5: Test empty data and deterministic chart creation**

Add these assertions:

```python
def test_report_files_and_empty_database(empty_storage, tmp_path):
    paths = write_report(empty_storage, tmp_path, days=30, mode=None, league=None)
    assert paths.csv.read_text(encoding="utf-8").splitlines()[0] == ",".join(CSV_FIELDS)
    assert paths.equity_png.stat().st_size > 0
    assert paths.drawdown_png.stat().st_size > 0
    assert paths.metrics.total_pnl == Decimal("0")
```

Add one open-position fixture and assert unrealized P&L uses the latest stored midpoint, not the last trade price.

- [ ] **Step 6: Run tests and commit**

Run: `python -m pytest tests/test_reporting.py -v`

Expected: all tests PASS.

```powershell
git add trader/reporting.py tests/test_reporting.py
git commit -m "feat: report trader performance and benchmarks"
```

---

### Task 8: Authenticated Polymarket SDK Boundary and Reconciliation

**Files:**
- Create: `trader/polymarket_live.py`
- Test: `tests/test_polymarket_live.py`

**Interfaces:**
- Produces protocol: `LiveGateway.post_gtd(draft) -> RemoteOrder`, `cancel_all()`, `open_orders()`, `trades()`, `positions()`.
- Produces: `build_live_gateway_from_env() -> LiveGateway` without exposing secrets.

- [ ] **Step 1: Write failing secret and adapter tests with a fake SDK**

```python
import pytest
from trader.polymarket_live import MissingCredentials, build_live_gateway_from_env

def test_missing_private_key_fails_without_echoing_environment(monkeypatch):
    monkeypatch.delenv("POLYMARKET_PRIVATE_KEY", raising=False)
    with pytest.raises(MissingCredentials) as error:
        build_live_gateway_from_env()
    assert "POLYMARKET_PRIVATE_KEY" in str(error.value)

def test_post_gtd_maps_draft_without_logging_key(fake_sdk, live_gateway, order_draft):
    remote = live_gateway.post_gtd(order_draft)
    assert remote.order_id == "order-123"
    assert fake_sdk.last_order["token_id"] == order_draft.token_id
    assert fake_sdk.last_order["price"] == order_draft.price
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_polymarket_live.py -v`

Expected: FAIL because `trader.polymarket_live` does not exist.

- [ ] **Step 3: Define an SDK-independent protocol and sanitized exceptions**

```python
# trader/polymarket_live.py
from dataclasses import dataclass
from typing import Protocol
import os
from trader.models import OrderDraft

class MissingCredentials(RuntimeError): pass

@dataclass(frozen=True)
class RemoteOrder:
    order_id: str
    status: str
    raw: dict

class LiveGateway(Protocol):
    def post_gtd(self, draft: OrderDraft) -> RemoteOrder: ...
    def cancel_all(self) -> dict: ...
    def open_orders(self) -> list[dict]: ...
    def trades(self) -> list[dict]: ...
    def positions(self) -> list[dict]: ...

def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value: raise MissingCredentials(f"missing required credential: {name}")
    return value
```

- [ ] **Step 4: Implement `PyClobV2Gateway` using `py-clob-client-v2==1.0.2`**

Initialize `ClobClient` with Polygon chain `137`, signature type from `POLYMARKET_SIGNATURE_TYPE`, and funder address. Map `OrderDraft` to `OrderArgs` plus `PartialCreateOrderOptions`, submit `OrderType.GTD`, and normalize response fields into `RemoteOrder`. Keep all SDK imports inside this module so public-data and report commands never require wallet initialization.

- [ ] **Step 5: Implement reconciliation normalization**

Normalize remote order/trade IDs, status, token ID, size, price, timestamps, fee, maker/taker side, and transaction hash. Tests must cover missing optional transaction hash, delayed trades, duplicate trade IDs, and `cancel_all` partial failures.

- [ ] **Step 6: Run tests and commit**

Run: `python -m pytest tests/test_polymarket_live.py -v`

Expected: all tests PASS with no network access.

```powershell
git add trader/polymarket_live.py tests/test_polymarket_live.py
git commit -m "feat: add authenticated Polymarket gateway"
```

---

### Task 9: Idempotent Execution, Preflight, Sync, and Kill Switch

**Files:**
- Create: `trader/execution.py`
- Test: `tests/test_execution.py`

**Interfaces:**
- Consumes: `Storage`, `PublicPolymarket`, `LiveGateway`, `AppConfig`, saved `StrategyCandidate` and `OrderDraft`.
- Produces: `ExecutionService.execute(strategy_id, approved, now) -> RemoteOrder`.
- Produces: `ExecutionService.sync(now) -> SyncSummary` and `cancel_all(now) -> CancelSummary`.

- [ ] **Step 1: Write failing authorization, stale quote, and idempotency tests**

```python
import pytest
from trader.execution import ExecutionRejected

def test_manual_mode_requires_explicit_approval(service):
    with pytest.raises(ExecutionRejected, match="explicit approval"):
        service.execute("s1", approved=False, now=service.now)

def test_stale_quote_fails_before_sdk_call(service, fake_gateway):
    service.storage.age_latest_snapshot("s1", seconds=31)
    with pytest.raises(ExecutionRejected, match="stale"):
        service.execute("s1", approved=True, now=service.now)
    assert fake_gateway.post_count == 0

def test_duplicate_strategy_does_not_post_twice(service, fake_gateway):
    service.execute("s1", approved=True, now=service.now)
    with pytest.raises(ExecutionRejected, match="already submitted"):
        service.execute("s1", approved=True, now=service.now)
    assert fake_gateway.post_count == 1
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_execution.py -v`

Expected: FAIL because `trader.execution` does not exist.

- [ ] **Step 3: Implement preflight in exact fail-closed order**

```python
# trader/execution.py (core sequence)
from hashlib import sha256

class ExecutionRejected(RuntimeError): pass

def idempotency_key(draft) -> str:
    value = f"{draft.strategy_id}|{draft.token_id}|{draft.price}|{draft.shares}|{draft.expires_at.isoformat()}"
    return sha256(value.encode()).hexdigest()

def execute(self, strategy_id, approved, now):
    strategy, draft = self.storage.load_executable_strategy(strategy_id)
    if self.config.execution.mode.value == "manual" and not approved:
        raise ExecutionRejected("manual mode requires explicit approval")
    if strategy.status != "ready": raise ExecutionRejected("strategy is not ready")
    if strategy.valid_until <= now: raise ExecutionRejected("strategy expired")
    if not strategy.rules_verified: raise ExecutionRejected("90-minute rules not verified")
    if self.public.check_geoblock().blocked: raise ExecutionRejected("geographic restriction blocks trading")
    refreshed = self.public.refresh_market(strategy.market_id)
    self._check_snapshot_age_and_price(refreshed, draft, now)
    self._check_balance_allowance_and_risk(strategy, draft)
    local_id = self.storage.reserve_submission(idempotency_key(draft), strategy_id, now.isoformat())
    try:
        remote = self.live.post_gtd(draft)
    except Exception as exc:
        self.storage.mark_order_failed(local_id, self._sanitize(exc), now.isoformat())
        raise
    self.storage.mark_order_submitted(local_id, remote, now.isoformat())
    return remote
```

- [ ] **Step 4: Implement sync and state reconciliation**

Fetch open orders, trades, positions, account state, and resolved market outcomes; upsert by remote order/trade IDs in one transaction; create settlement rows and realized P&L only from an authoritative resolved winner; compute unresolved risk from actual committed cost; reject new execution while a local pending order has unknown remote state. Never infer a fill or settlement from order disappearance alone.

If `post_gtd` times out after local reservation, do not retry submission. Run reconciliation by idempotency key, token, size, price, and timestamp; leave the row `unknown_remote_state` and block new orders until an operator sync resolves it.

- [ ] **Step 5: Implement kill switch**

`cancel_all` must first call the remote cancel endpoint, then sync, then report `canceled` and `not_canceled` IDs. It must remain callable even when normal execution is disabled or the exchange is cancel-only.

- [ ] **Step 6: Add remaining preflight tests**

Add a parameterized preflight test with one fake-service mutation per rejection:

```python
@pytest.mark.parametrize("mutation, message", [
    ("geo_blocked", "geographic restriction"),
    ("closed", "market is not open"),
    ("price_up", "approved maximum"),
    ("stale", "stale"),
    ("invalid_tick", "tick size"),
    ("insufficient_balance", "balance"),
    ("missing_allowance", "allowance"),
    ("daily_limit", "daily risk"),
    ("open_limit", "open risk"),
])
def test_preflight_rejections(service_factory, mutation, message):
    service, gateway = service_factory(mutation)
    with pytest.raises(ExecutionRejected, match=message):
        service.execute("s1", approved=True, now=service.now)
    assert gateway.post_count == 0
```

Add dedicated tests for database failure before post, secret-sanitized SDK errors, partial cancel results, and auto mode skipping only the manual-approval gate.

- [ ] **Step 7: Run tests and commit**

Run: `python -m pytest tests/test_execution.py -v`

Expected: all tests PASS.

```powershell
git add trader/execution.py tests/test_execution.py
git commit -m "feat: execute and reconcile orders safely"
```

---

### Task 10: CLI, Codex Operating Guide, End-to-End Dry Run, and Live Gate

**Files:**
- Create: `trader/cli.py`
- Create: `trader.py`
- Create: `AGENTS.md`
- Create: `README.md`
- Test: `tests/test_cli.py`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Produces commands: `scan`, `quote`, `calculate`, `execute`, `sync`, `report`, `cancel-all`.
- Consumes all interfaces from Tasks 1-9.

- [ ] **Step 1: Write failing CLI safety tests**

```python
from trader.cli import main

def test_execute_requires_approve_flag_in_manual_mode(capsys, app):
    code = main(["execute", "--strategy", "s1"], app=app)
    assert code == 2
    assert "--approve" in capsys.readouterr().err

def test_scan_and_calculate_do_not_initialize_live_gateway(app):
    assert main(["scan", "--hours", "24"], app=app) == 0
    assert main(["calculate", "--research", "tests/fixtures/research_high_aligned.json"], app=app) == 0
    assert app.live_gateway_build_count == 0
```

- [ ] **Step 2: Run tests and verify failure**

Run: `python -m pytest tests/test_cli.py -v`

Expected: FAIL because `trader.cli` does not exist.

- [ ] **Step 3: Implement argparse commands and lazy live initialization**

```python
# trader.py
from trader.cli import main
raise SystemExit(main())
```

`scan` stores eligible/rejected events and snapshots. `quote` refreshes one market. `calculate` loads the research file, rejects non-tradeable research, stores all three strategy candidates plus mechanical baselines, and prints costs/payoffs/risks. `execute` requires `--approve` in manual mode. `sync`, `report`, and `cancel-all` call their dedicated services. Return code `0` for success/no-op, `2` for user/config rejection, and `1` for operational failure.

- [ ] **Step 4: Write `AGENTS.md` with the exact Codex workflow**

Write these exact sections in `AGENTS.md`:

```markdown
# Operating Rules
## Supported competitions and 90-minute market only
## T-24 workflow: scan -> research -> calculate -> preview
## Required evidence and contrary review
## Research JSON contract: ranking, confidence, consistency, veto, evidence
## T-2 workflow: cancel/expire -> refresh -> revalidate -> preview
## Manual confirmation and automatic-mode boundary
## Never fabricate probabilities, use Kelly, log secrets, or bypass preflight
## No trade is a valid outcome
## Emergency: python trader.py cancel-all
```

- [ ] **Step 5: Write README operator runbook**

Document Python setup, `pip install -e ".[dev]"`, public dry run, research JSON example, manual preview, wallet environment variables, geo check, first `$5` maximum live order, sync, report locations, auto-mode activation warning, and emergency `cancel-all`.

- [ ] **Step 6: Add end-to-end fake-adapter test**

```python
def test_daily_flow_from_scan_to_report(fake_app, tmp_path):
    assert fake_app.run(["scan", "--hours", "24"]) == 0
    assert fake_app.run(["calculate", "--research", str(fake_app.research_file)]) == 0
    strategy_id = fake_app.storage.latest_ready_strategy_id("balanced")
    assert fake_app.run(["execute", "--strategy", strategy_id, "--approve"]) == 0
    assert fake_app.run(["sync"]) == 0
    assert fake_app.run(["report", "--days", "30"]) == 0
    assert (tmp_path / "reports" / "performance.csv").exists()
    assert fake_app.live.post_count == 1
```

- [ ] **Step 7: Run the complete verification suite**

Run: `python -m ruff check .`

Expected: exit 0 with no diagnostics.

Run: `python -m pytest -v`

Expected: all tests PASS.

Run: `python trader.py --help`

Expected: lists all seven commands.

Run: `python trader.py scan --hours 24`

Expected: public API scan completes without loading wallet secrets; zero eligible games is a successful result.

- [ ] **Step 8: Perform read-only wallet gate before any live order**

With the dedicated small wallet environment loaded, run `python trader.py sync`. Verify the displayed funder address, cash, open orders, positions, and geo status against Polymarket. Do not run `execute` until the user separately approves the exact preview.

- [ ] **Step 9: Commit implementation documentation and CLI**

```powershell
git add trader/cli.py trader.py AGENTS.md README.md tests/test_cli.py tests/test_end_to_end.py
git commit -m "feat: complete Codex trading workflow"
```

- [ ] **Step 10: Push only after fresh verification**

Run `git status --short` and require empty output. Run `python -m ruff check .` and `python -m pytest -v` again in the same turn, then push the current branch. Do not submit a live order as part of implementation completion.

---

## Plan Completion Checklist

- [ ] Every design requirement maps to a task above.
- [ ] Public-data and reporting commands work without any secret or live gateway.
- [ ] Research disagreement/low confidence fails closed rather than inventing probabilities.
- [ ] The 51/29/20 conservative example produces a home-or-draw position costing 0.80 per payout unit.
- [ ] Match/daily/open fixed-risk caps are tested with both percentage and dollar limits.
- [ ] Manual approval, auto mode, geo-block, stale data, idempotency, sync, and kill switch are tested.
- [ ] Performance includes AI-selection uplift versus the same-mode mechanical baseline.
- [ ] No implementation completion claim is made before Ruff, pytest, dry-run, and repository status checks pass.
