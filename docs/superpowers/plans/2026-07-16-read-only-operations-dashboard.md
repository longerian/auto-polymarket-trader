> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Read-Only Operations Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Use frontend-design:frontend-design before implementing Tasks 3-6.

**Goal:** Build a professional localhost dashboard that reads the trader's SQLite state without credentials and presents match-day decisions, actual versus decision performance, and recovery diagnostics.

**Architecture:** A small standard-library HTTP server opens SQLite in URI `mode=ro` with `PRAGMA query_only=ON`, exposes typed GET-only JSON read models, and serves a dependency-free HTML/CSS/JavaScript single-page interface. The process binds only to `127.0.0.1`; Codex starts it and opens it through the repository skill.

**Tech Stack:** Python 3.12 standard library (`sqlite3`, `http.server`, `importlib.resources`), Pydantic 2, vanilla HTML/CSS/JavaScript, inline SVG charts, pytest, Ruff.

## Global Constraints

- The dashboard is read-only: no POST/PUT/PATCH/DELETE business route, no approval button, and no order/cancel/repair/configuration mutation.
- Bind only to `127.0.0.1`; reject non-loopback host configuration.
- Open SQLite with `mode=ro` and `PRAGMA query_only=ON`; do not initialize or migrate the database from the dashboard process.
- Do not load `.env`, private keys, CLOB API credentials, the live gateway, or authenticated trading clients.
- Decimal amounts remain strings in JSON; timestamps remain UTC in JSON and render in Asia/Shanghai in the browser.
- Every account, quote, workflow, and diagnostic view exposes `fresh`, `stale`, `unknown`, or `unavailable` freshness.
- Actual cash P&L and non-cash decision evaluation are never summed or shown on the same unlabeled series.
- Empty and small samples must be labeled truthfully; do not fabricate data or extrapolated trends.
- Use the approved restrained dark match-day command-board direction: compact professional typography, clear risk colors, consistent spacing, and progressive disclosure.
- Use no external CDN, analytics, remote font, image, or chart dependency.
- No test or verification step may submit, cancel, replace, or close a real order.

---

## File and interface map

**Create**

- `trader/dashboard_models.py`: typed API view models and freshness enum.
- `trader/dashboard_read.py`: read-only SQLite connection and aggregate queries.
- `trader/dashboard_server.py`: loopback GET-only HTTP/static server.
- `trader/dashboard_static/index.html`: accessible SPA shell.
- `trader/dashboard_static/styles.css`: approved visual system and responsive layout.
- `trader/dashboard_static/app.js`: routing, fetching, formatting, SVG chart rendering.
- `tests/test_dashboard_read.py`, `tests/test_dashboard_server.py`, `tests/test_dashboard_assets.py`.

**Modify**

- `trader/cli.py`: `dashboard` command intercepted before `CodexTraderApp` construction.
- `pyproject.toml`, `tests/test_packaging.py`: include and verify static package resources.
- `.agents/skills/run-polymarket-daily/SKILL.md`, `.agents/skills/run-polymarket-daily/references/workflow.md`: conversational “open dashboard” behavior.
- `README.md`, `AGENTS.md`: local dashboard usage and read-only guarantees.

---

### Task 1: Typed read models and read-only SQLite boundary

**Files:**
- Create: `trader/dashboard_models.py`
- Create: `trader/dashboard_read.py`
- Create: `tests/test_dashboard_read.py`

**Interfaces:**
- Produces: `Freshness`, `MoneyMetric`, `UpcomingMatchView`, `WorkflowView`, `OverviewView`, `EquityPoint`, `PerformanceGroup`, `PerformanceView`, `DiagnosticView`, and `DiagnosticsView` Pydantic models.
- Produces: `DashboardReadStore.open(path)`, `overview(now)`, `performance(now)`, `diagnostics(now)`, `workflow(workflow_id, now)`, and `order_timeline(order_id, now)`.

- [ ] **Step 1: Write failing read-only and serialization tests**

```python
def test_dashboard_connection_is_read_only_and_does_not_migrate(tmp_path):
    db_path = seeded_operations_database(tmp_path)
    store = DashboardReadStore.open(db_path)
    assert store.conn.execute("PRAGMA query_only").fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
        store.conn.execute("INSERT INTO audit_events(kind, payload_json) VALUES ('x','{}')")


def test_overview_preserves_decimal_strings_and_utc_timestamps(dashboard_store):
    view = dashboard_store.overview(NOW)
    payload = view.model_dump(mode="json")
    assert payload["account"]["equity"]["value"] == "80.93"
    assert payload["account"]["equity"]["as_of"].endswith("Z")
    assert payload["account"]["equity"]["freshness"] == "fresh"
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_read.py -q`

Expected: FAIL because dashboard models/read store are absent.

- [ ] **Step 3: Define strict view models**

```python
class Freshness(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class MoneyMetric(BaseModel):
    model_config = ConfigDict(frozen=True)
    value: Decimal | None
    currency: str = "USDC"
    as_of: datetime | None
    freshness: Freshness


class OverviewView(BaseModel):
    model_config = ConfigDict(frozen=True)
    generated_at: datetime
    account: AccountOverview
    upcoming_matches: tuple[UpcomingMatchView, ...]
    workflows: tuple[WorkflowView, ...]
    alerts: tuple[AlertView, ...]
    next_automation_at: datetime | None
```

Use Pydantic JSON mode so `Decimal` serializes as strings. Reject naive datetimes.

- [ ] **Step 4: Implement the database boundary**

```python
@classmethod
def open(cls, path: Path) -> "DashboardReadStore":
    absolute = path.resolve()
    if not absolute.is_file():
        raise FileNotFoundError(absolute)
    uri = f"{absolute.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA foreign_keys = ON")
    return cls(conn)
```

Do not call `Storage.initialize()`. Query the latest account snapshot, open risk, upcoming markets, current workflow rows, open diagnostics, and next automation occurrence. Convert missing rows to `unavailable`, never to numeric zero.

- [ ] **Step 5: Add performance ledger-separation tests**

Seed one actual realized result and one unexecuted decision result. Assert the equity/realized series includes only account/actual data, while decision groups expose `not_cash_pnl=True` and never contribute to actual totals.

- [ ] **Step 6: Run focused tests**

Run: `python -m pytest tests/test_dashboard_read.py tests/test_reporting.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add trader/dashboard_models.py trader/dashboard_read.py tests/test_dashboard_read.py
git commit -m "feat: add read-only dashboard models"
```

### Task 2: Loopback GET-only HTTP server

**Files:**
- Create: `trader/dashboard_server.py`
- Create: `tests/test_dashboard_server.py`

**Interfaces:**
- Consumes: `DashboardReadStore` and packaged `trader/dashboard_static` resources.
- Produces: `create_dashboard_server(db_path, host="127.0.0.1", port=0) -> ThreadingHTTPServer` and `serve_dashboard()`.
- Produces GET routes `/api/meta`, `/api/overview`, `/api/workflows/{id}`, `/api/performance`, `/api/diagnostics`, `/api/orders/{id}/timeline`, `/`, `/styles.css`, and `/app.js`.

- [ ] **Step 1: Write failing route/security tests**

```python
def test_server_rejects_non_loopback_binding(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        create_dashboard_server(tmp_path / "trader.db", host="0.0.0.0")


def test_api_is_get_only(running_dashboard):
    status, body = request(running_dashboard, "POST", "/api/overview")
    assert status == 405
    assert json.loads(body)["error"] == "method_not_allowed"


def test_overview_route_returns_json_and_security_headers(running_dashboard):
    response = raw_request(running_dashboard, "GET", "/api/overview")
    assert response.status == 200
    assert response.getheader("Content-Type").startswith("application/json")
    assert response.getheader("Content-Security-Policy") == "default-src 'self'"
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_server.py -q`

Expected: FAIL because the server is absent.

- [ ] **Step 3: Implement exact route dispatch**

```python
class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path == "/api/overview":
            return self._json(HTTPStatus.OK, self.store.overview(self.clock()))
        if parsed.path == "/api/performance":
            return self._json(HTTPStatus.OK, self.store.performance(self.clock()))
        if parsed.path == "/api/diagnostics":
            return self._json(HTTPStatus.OK, self.store.diagnostics(self.clock()))
        return self._static(parsed.path)

    def do_POST(self) -> None:
        self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method_not_allowed"})

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST
```

Add `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` for API responses. Resolve static paths from a fixed allowlist so `..` cannot escape package resources.

- [ ] **Step 4: Implement stable error states**

Return JSON `404` for unknown API resources, `400` for malformed integer ids, and `503` with `{"error":"dashboard_data_unavailable"}` for SQLite read/schema failures. Log request method/path/status only; never log database payloads.

- [ ] **Step 5: Run focused tests**

Run: `python -m pytest tests/test_dashboard_server.py tests/test_dashboard_read.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add trader/dashboard_server.py tests/test_dashboard_server.py
git commit -m "feat: serve loopback read-only dashboard"
```

### Task 3: Professional SPA shell and design system

**Files:**
- Create: `trader/dashboard_static/index.html`
- Create: `trader/dashboard_static/styles.css`
- Create: `trader/dashboard_static/app.js`
- Create: `tests/test_dashboard_assets.py`

**Interfaces:**
- Produces hash routes `#/overview`, `#/performance`, and `#/diagnostics`.
- Produces reusable DOM/CSS primitives for status badges, metrics, tables, timelines, alerts, and empty states.

- [ ] **Step 1: Invoke and apply frontend-design guidance**

Read `frontend-design:frontend-design` immediately before UI work. Preserve the approved match-day command-board direction and avoid generic dashboard defaults, decorative gradients, excessive rounded cards, external icon libraries, and fake charts.

- [ ] **Step 2: Write failing asset/landmark tests**

```python
def test_dashboard_shell_has_three_pages_and_accessible_landmarks():
    html = asset("index.html")
    assert '<nav aria-label="主导航">' in html
    assert 'data-route="overview"' in html
    assert 'data-route="performance"' in html
    assert 'data-route="diagnostics"' in html
    assert '<main id="app"' in html


def test_assets_have_no_external_dependencies():
    combined = asset("index.html") + asset("styles.css") + asset("app.js")
    assert "https://" not in combined
    assert "http://" not in combined
    assert "cdn" not in combined.lower()
```

- [ ] **Step 3: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_assets.py -q`

Expected: FAIL because static assets are absent.

- [ ] **Step 4: Build the semantic shell**

```html
<body>
  <div class="app-shell">
    <aside class="rail">
      <a class="brand" href="#/overview" aria-label="Polymarket 运营台首页">PM</a>
      <nav aria-label="主导航">
        <a data-route="overview" href="#/overview">比赛日</a>
        <a data-route="performance" href="#/performance">资产与表现</a>
        <a data-route="diagnostics" href="#/diagnostics">诊断与恢复</a>
      </nav>
    </aside>
    <section class="workspace">
      <header id="page-header"></header>
      <main id="app" tabindex="-1" aria-live="polite"></main>
    </section>
  </div>
  <script type="module" src="/app.js"></script>
</body>
```

- [ ] **Step 5: Implement the visual tokens and responsive shell**

Use CSS custom properties with near-black blue surfaces, warm off-white text, muted blue-gray secondary copy, green/amber/red only for semantic states, 1px dividers, and compact 4/8/12/16/24/32 spacing. At widths below 820px, convert the rail to a bottom navigation and preserve table access via horizontal scroll.

- [ ] **Step 6: Implement router/fetch/format primitives**

```javascript
const routes = {
  overview: renderOverview,
  performance: renderPerformance,
  diagnostics: renderDiagnostics,
};

async function api(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${response.status}:${path}`);
  return response.json();
}

function beijingTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short",
  }).format(new Date(value));
}
```

Use `textContent` for remote/database values and a fixed template vocabulary; do not inject untrusted values through `innerHTML`.

- [ ] **Step 7: Run tests and commit**

Run: `python -m pytest tests/test_dashboard_assets.py tests/test_dashboard_server.py -q`

Expected: PASS.

```powershell
git add trader/dashboard_static tests/test_dashboard_assets.py
git commit -m "feat: add professional dashboard shell"
```

### Task 4: Page A — match-day command board

**Files:**
- Modify: `trader/dashboard_read.py`
- Modify: `trader/dashboard_static/app.js`
- Modify: `trader/dashboard_static/styles.css`
- Modify: `tests/test_dashboard_read.py`
- Modify: `tests/test_dashboard_assets.py`

**Interfaces:**
- Consumes: `/api/overview`.
- Produces: account strip, workflow timeline, upcoming match table, three-mode comparison, alert rail, freshness and next-run labels.

- [ ] **Step 1: Write failing overview projection tests**

```python
def test_overview_prioritizes_approval_and_blocker_alerts(dashboard_store):
    view = dashboard_store.overview(NOW)
    assert [item.severity for item in view.alerts][:2] == ["critical", "blocker"]
    assert view.workflows[0].next_action == "批准当前策略"
    assert view.upcoming_matches[0].kickoff_at.tzinfo is UTC


def test_overview_keeps_all_three_strategy_modes_visible(dashboard_store):
    match = dashboard_store.overview(NOW).upcoming_matches[0]
    assert {row.mode for row in match.strategies} == {
        "conservative", "balanced", "aggressive"
    }
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_read.py -q`

Expected: FAIL until overview queries contain prioritized alerts and strategy comparison.

- [ ] **Step 3: Complete overview queries**

Select upcoming markets ordered by `starts_at`, attach latest workflow stage, latest strategy plan rows, open diagnostics, and the next base/T-2 automation occurrence. Preserve missing quote/cost fields as `None`; never convert them to zero.

- [ ] **Step 4: Render the command board**

```javascript
async function renderOverview() {
  const data = await api("/api/overview");
  app.replaceChildren(
    accountStrip(data.account),
    commandGrid(
      matchTimeline(data.upcoming_matches),
      actionRail(data.alerts, data.next_automation_at),
    ),
    strategyComparison(data.upcoming_matches),
  );
  scheduleRefresh(renderOverview, 30_000);
}
```

The first viewport must answer: account state, next match, current workflow stage, next required action, and blockers. Strategy cards show coverage, maximum cost/loss, current ask, and status, with conservative visually primary but not falsely marked tradeable.

- [ ] **Step 5: Cover empty/stale states**

Render explicit Chinese copy for no eligible matches, no account snapshot, stale market data, waiting T-24 research, waiting T-2, and approval required. Add a manual refresh control that only reissues GET requests.

- [ ] **Step 6: Run tests and commit**

Run: `python -m pytest tests/test_dashboard_read.py tests/test_dashboard_assets.py -q`

Expected: PASS.

```powershell
git add trader/dashboard_read.py trader/dashboard_static/app.js trader/dashboard_static/styles.css tests/test_dashboard_read.py tests/test_dashboard_assets.py
git commit -m "feat: build match-day command board"
```

### Task 5: Page B — assets and performance

**Files:**
- Modify: `trader/dashboard_read.py`
- Modify: `trader/dashboard_static/app.js`
- Modify: `trader/dashboard_static/styles.css`
- Modify: `tests/test_dashboard_read.py`
- Modify: `tests/test_dashboard_assets.py`

**Interfaces:**
- Consumes: `/api/performance`.
- Produces: equity/realized P&L SVG, drawdown, trade distribution, actual metrics, decision metrics, and version/mode/league/phase/coverage tables.

- [ ] **Step 1: Write failing performance tests**

```python
def test_performance_groups_by_version_mode_phase_league_and_coverage(store):
    view = store.performance(NOW)
    key = view.groups[0]
    assert key.strategy_key == "football_1x2_coverage"
    assert key.strategy_version == "1.0.0"
    assert key.mode == "conservative"
    assert key.phase in {"T24", "T2"}
    assert key.coverage in {"single", "double"}


def test_small_samples_are_labeled_and_not_extrapolated(store):
    group = store.performance(NOW).groups[0]
    assert group.sample_label == "<30"
    assert group.annualized_return is None
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_read.py -q`

Expected: FAIL until the performance read model is complete.

- [ ] **Step 3: Build exact actual and decision series**

Use `account_snapshots` for equity; exact `strategy_results.realized_pnl` only when execution status is exact for realized P&L; and separate decision hit/one-share-return aggregates for all saved strategies. Return `fee_incomplete_count` and never add those rows to exact realized P&L.

- [ ] **Step 4: Render accessible inline SVG charts**

```javascript
function lineChart(points, { label, valueKey }) {
  if (!points.length) return emptyState(`${label}暂无数据`);
  const values = points.map((point) => Number(point[valueKey]));
  const path = scaledPath(values, 720, 220);
  const svg = svgElement("svg", { viewBox: "0 0 720 220", role: "img" });
  svg.setAttribute("aria-label", label);
  svg.append(pathElement(path));
  return svg;
}
```

Render axes/summary labels and a table fallback. Do not use canvas-only charts or external libraries.

- [ ] **Step 5: Render truthful metric hierarchy**

Top row: equity, exact realized P&L, unrealized P&L, maximum drawdown. Second row: actual executed count/win rate/average win/loss/fee-incomplete. Decision evaluation appears in a separately titled section containing `非现金盈亏` copy.

- [ ] **Step 6: Run tests and commit**

Run: `python -m pytest tests/test_dashboard_read.py tests/test_dashboard_assets.py tests/test_reporting.py -q`

Expected: PASS.

```powershell
git add trader/dashboard_read.py trader/dashboard_static/app.js trader/dashboard_static/styles.css tests/test_dashboard_read.py tests/test_dashboard_assets.py
git commit -m "feat: add assets and performance dashboard"
```

### Task 6: Page C — diagnostics and recovery history

**Files:**
- Modify: `trader/dashboard_read.py`
- Modify: `trader/dashboard_static/app.js`
- Modify: `trader/dashboard_static/styles.css`
- Modify: `tests/test_dashboard_read.py`
- Modify: `tests/test_dashboard_assets.py`

**Interfaces:**
- Consumes: `/api/diagnostics`, `/api/orders/{id}/timeline`.
- Produces: health matrix, automation history, reconciliation table, diagnostic evidence drawer, and immutable order timeline.

- [ ] **Step 1: Write failing diagnostics tests**

```python
def test_diagnostics_exposes_evidence_and_approval_requirement(store):
    row = store.diagnostics(NOW).open_items[0]
    assert row.code == "remote_order_detail_unavailable"
    assert row.severity == "blocker"
    assert row.approval_required is True
    assert row.recommendation
    assert row.evidence["remote_order_id"] == "order-1"


def test_order_timeline_is_chronological_and_immutable(store):
    events = store.order_timeline(1, NOW).events
    assert [event.occurred_at for event in events] == sorted(
        event.occurred_at for event in events
    )
    assert {event.kind for event in events} >= {"submitted", "remote_unknown"}
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_dashboard_read.py -q`

Expected: FAIL until diagnostic evidence and timelines are projected.

- [ ] **Step 3: Complete diagnostic queries**

Build health rows for public API, authenticated reads, account/funder match, geography, database schema, latest sync, base automation, and T-2 one-shot. Join `diagnostics` to immutable `diagnostic_events`; construct order timelines from orders, fills, approvals, and diagnostic events without updating them.

- [ ] **Step 4: Render diagnostic UI without actions**

```javascript
async function renderDiagnostics() {
  const data = await api("/api/diagnostics");
  app.replaceChildren(
    healthMatrix(data.health),
    automationHistory(data.automation_runs),
    diagnosticTable(data.open_items),
    resolvedHistory(data.recently_resolved),
  );
  scheduleRefresh(renderDiagnostics, 30_000);
}
```

Evidence drawers may expand/collapse locally. They contain copyable workflow/order/market ids and the instruction “返回 Codex 对话处理”; they contain no submit/cancel/repair button.

- [ ] **Step 5: Run tests and commit**

Run: `python -m pytest tests/test_dashboard_read.py tests/test_dashboard_assets.py -q`

Expected: PASS.

```powershell
git add trader/dashboard_read.py trader/dashboard_static/app.js trader/dashboard_static/styles.css tests/test_dashboard_read.py tests/test_dashboard_assets.py
git commit -m "feat: add diagnostics dashboard"
```

### Task 7: Dashboard CLI, package resources, and Skill integration

**Files:**
- Modify: `trader/cli.py`
- Modify: `pyproject.toml`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_packaging.py`
- Modify: `.agents/skills/run-polymarket-daily/SKILL.md`
- Modify: `.agents/skills/run-polymarket-daily/references/workflow.md`
- Modify: `README.md`
- Modify: `AGENTS.md`

**Interfaces:**
- Produces: `dashboard --host 127.0.0.1 --port 8765` command.
- Preserves: dashboard command path does not instantiate `CodexTraderApp` or load credentials.

- [ ] **Step 1: Write failing CLI isolation test**

```python
def test_dashboard_command_does_not_construct_trading_app(monkeypatch):
    monkeypatch.setattr(cli, "CodexTraderApp", forbidden_constructor)
    monkeypatch.setattr(cli, "serve_dashboard", fake_serve)
    assert main(["dashboard", "--db", "data/trader.db", "--port", "8765"]) == 0
    assert fake_serve.calls == [(Path("data/trader.db"), "127.0.0.1", 8765)]
```

- [ ] **Step 2: Run and verify failure**

Run: `python -m pytest tests/test_cli.py tests/test_packaging.py -q`

Expected: FAIL because dashboard dispatch/resources are not wired.

- [ ] **Step 3: Intercept dashboard before app construction**

```python
args = parser.parse_args(argv)
if args.command == "dashboard":
    serve_dashboard(Path(args.db), host=args.host, port=args.port)
    return 0
app = app or CodexTraderApp()
```

Parser defaults are `--db data/trader.db`, `--host 127.0.0.1`, and `--port 8765`. The server rejects any non-loopback host even if passed explicitly.

- [ ] **Step 4: Verify packaged resources**

Add a packaging test using `importlib.resources.files("trader").joinpath("dashboard_static/index.html").read_text()`. If Hatch does not include the assets by default, add the narrow `force-include` mapping for `trader/dashboard_static` only.

- [ ] **Step 5: Teach the Skill to open the panel**

When the user says “打开运营面板”, the skill checks for a healthy `http://127.0.0.1:8765/api/meta`, starts the server as a hidden background process when absent, navigates the in-app browser to the URL, and reports the data timestamp. It never asks the user to type the command.

- [ ] **Step 6: Run tests and commit**

Run:

```powershell
python -m pytest tests/test_cli.py tests/test_packaging.py tests/test_skill_contract.py -q
python -m ruff check trader tests
```

Expected: PASS and Ruff exits 0.

```powershell
git add trader/cli.py pyproject.toml tests/test_cli.py tests/test_packaging.py .agents/skills/run-polymarket-daily README.md AGENTS.md
git commit -m "feat: integrate local operations dashboard"
```

### Task 8: Visual, responsive, security, and full regression verification

**Files:**
- Modify only when verification exposes a defect: `trader/dashboard_*`, `trader/dashboard_static/*`, matching tests, `README.md`, and `AGENTS.md`.

**Interfaces:**
- Verifies all dashboard interfaces against a seeded read-only database and the approved visual direction.

- [ ] **Step 1: Run complete automated checks**

Run:

```powershell
python -m pytest -q
python -m ruff check trader tests
python -m compileall -q trader
git diff --check
```

Expected: complete suite PASS, Ruff/compileall/diff checks exit 0.

- [ ] **Step 2: Seed representative dashboard states**

Create a temporary database through normal storage APIs containing: fresh account data, one upcoming match with all three strategy modes, one approval request, one partial fill, one `unknown_remote` blocker, one resolved strategy, one non-cash decision result, and base/T-2 automation rows. Do not copy or expose live secrets.

- [ ] **Step 3: Run local server and verify all pages**

Start the dashboard against the seeded database, then use the in-app browser at desktop width and a narrow mobile width. Verify:

```text
Overview: first viewport shows account, next match, stage, next action, blockers.
Performance: actual and non-cash sections are visually and numerically separate.
Diagnostics: evidence expands, ids are readable, and no mutation action exists.
Responsive: navigation, tables, charts, and empty states remain usable.
```

Capture screenshots for review artifacts only; do not commit temporary screenshots unless the user requests them.

- [ ] **Step 4: Verify HTTP and process security**

Confirm non-loopback bind fails, POST/PUT/PATCH/DELETE return 405, path traversal returns 404, CSP is present, a SQLite insert through the read-store connection fails, and the process environment does not require any `POLYMARKET_*` secret variable.

- [ ] **Step 5: Verify live data read-only behavior**

Open the dashboard against the real local SQLite database. Confirm it reads existing rows only and does not change table counts, `PRAGMA data_version`, order timestamps, audit events, or workflow stages while refreshing for at least 60 seconds.

- [ ] **Step 6: Commit verification fixes, if any**

```powershell
git add trader tests README.md AGENTS.md pyproject.toml .agents/skills/run-polymarket-daily
git commit -m "test: verify read-only operations dashboard"
```

If no files changed, record exact commands, browser dimensions, and results in the task handoff without creating an empty commit.
