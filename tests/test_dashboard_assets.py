import json
import subprocess
from importlib import resources


def asset(name: str) -> str:
    return (
        resources.files("trader")
        .joinpath("dashboard_static", name)
        .read_text(encoding="utf-8")
    )


def css_rule(styles: str, selector: str) -> str:
    marker = f"{selector} {{"
    if marker not in styles:
        return ""
    return styles.split(marker, 1)[1].split("}", 1)[0]


def execute_js_segment(start: str, end: str, expression: str):
    script = asset("app.js")
    segment = script[script.index(start) : script.index(end)]
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "--eval",
            f"{segment}\nconsole.log(JSON.stringify({expression}));",
        ],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return json.loads(result.stdout)


def test_dashboard_shell_has_three_pages_and_accessible_landmarks():
    html = asset("index.html")

    assert '<nav aria-label="主导航">' in html
    assert 'data-route="overview"' in html
    assert 'data-route="performance"' in html
    assert 'data-route="system"' in html
    assert '<main id="app"' in html
    assert 'aria-label="Polymarket 运营台首页"' in html


def test_dashboard_assets_have_no_external_dependencies_or_unsafe_html():
    combined = asset("index.html") + asset("styles.css") + asset("app.js")

    assert "https://" not in combined
    assert "http://" not in combined
    assert "cdn" not in combined.lower()
    assert "gradient" not in combined.lower()
    assert "innerHTML" not in combined
    assert "outerHTML" not in combined


def test_dynamic_styles_use_cssom_not_inline_attributes():
    """CSP default-src 'self' blocks the inline style attribute, so dynamic
    styles must go through the CSSOM (.style.setProperty) instead of a
    ``style`` content attribute set via setAttribute."""
    script = asset("app.js")

    assert "element.style.setProperty" in script
    assert "style: `width:" not in script
    for segment in (
        "style: `",
        'style: "',
    ):
        assert segment not in script


def test_shell_has_match_clock_and_accessible_live_regions():
    html = asset("index.html")

    assert 'class="operations-strip"' in html
    assert 'id="beijing-clock"' in html
    assert 'id="data-freshness"' in html
    assert 'id="next-automation"' in html
    assert "自动运行计划" in html
    assert 'aria-live="polite"' in html
    assert 'class="skip-link"' in html


def test_app_defines_safe_primitives_and_all_route_endpoints():
    script = asset("app.js")

    for token in (
        'overview: renderOverview',
        'performance: renderPerformance',
        'diagnostics: renderDiagnostics',
        '"/api/overview"',
        '"/api/performance"',
        '"/api/diagnostics"',
        "replaceChildren",
        "textContent",
        "Asia/Shanghai",
    ):
        assert token in script


def test_styles_define_semantic_tokens_mobile_nav_and_reduced_motion():
    styles = asset("styles.css")

    for token in (
        "#e60023",
        "#f6f6f3",
        "#fbfbf9",
        "#33332e",
        "#62625b",
        "#0f7a3d",
        "#9a6200",
        "#9e0a0a",
        "#435ee5",
        "@media (max-width: 768px)",
        "@media (max-width: 480px)",
        "@media (prefers-reduced-motion: reduce)",
        ":focus-visible",
        "overflow-x: auto",
    ):
        assert token in styles.lower()


def test_overview_renderer_exposes_decision_first_states_and_get_only_refresh():
    script = asset("app.js")

    for token in (
        "function accountStrip",
        "function matchTimeline",
        "function strategyComparison",
        "function actionRail",
        "等待 T-24 研究",
        "等待 T-2 复核",
        "等待交易批准（Discord 频道）",
        "暂无符合条件的比赛",
        "账户快照不可用",
        "行情已过期",
        "策略执行预览",
        "当前 live 策略 · 仅展示只读执行预览",
        "该模式未启用，不参与预检、批准或下单。",
        "只读预览，不代表批准或已下单。",
        'method: "GET"',
        "30_000",
    ):
        assert token in script

    assert "批准当前策略" not in script


def test_overview_styles_use_a_match_sheet_grid_not_generic_cards():
    styles = asset("styles.css")
    script = asset("app.js")

    for token in (
        ".command-grid",
        ".next-action-band",
        ".strategy-board",
        ".strategy-cell--primary",
        ".match-ledger",
        ".manual-refresh",
    ):
        assert token in styles

    primary_rule = styles.split(".strategy-cell--primary {", 1)[1].split("}", 1)[0]
    assert "var(--ready)" not in primary_rule
    preference_rule = styles.split(".strategy-cell__preference {", 1)[1].split(
        "}", 1
    )[0]
    assert "var(--ready)" not in preference_rule
    board_rule = css_rule(styles, ".strategy-board")
    assert "repeat(4, minmax(0, 1fr))" in board_rule
    assert "grid-column: span 2" in primary_rule
    assert "function shares" in script


def test_command_grid_owns_consistent_spacing_around_empty_match_state():
    styles = asset("styles.css")

    command_grid_rule = css_rule(styles, ".command-grid")
    command_children_rule = css_rule(styles, ".command-grid > *")

    assert "margin-top: var(--space-section)" in command_grid_rule
    assert "gap: var(--space-6)" in command_grid_rule
    assert "margin-top: 0" in command_children_rule


def test_overview_command_area_uses_wide_compact_workflow_layout():
    styles = asset("styles.css")
    script = asset("app.js")

    command_grid_rule = css_rule(styles, ".command-grid")
    action_rail_rule = css_rule(styles, ".action-rail")
    workflow_rule = css_rule(styles, ".next-action-band")
    compact_empty_rule = css_rule(styles, ".command-grid > .empty-state")

    assert "grid-template-columns: minmax(0, 1fr)" in command_grid_rule
    assert "order: -1" in action_rail_rule
    assert "minmax(180px, 0.8fr)" in workflow_rule
    assert "minmax(138px, 0.55fr)" in workflow_rule
    assert "min-height: clamp(220px, 30vh, 320px)" in compact_empty_rule
    assert 'className: "next-action-band__meta"' in script
    assert 'className: "action-rail__alerts"' in script
    # i551 比赛视角首页：卡片列表 + 系统动态折叠条替代 commandGrid 双栏。
    # 原 commandGrid 顺序断言随旧版布局移除；新结构由
    # test_overview_matchday 断言覆盖。
    overview_segment = script.split("async function renderOverview()", 1)[1].split(
        "async function renderPerformance()", 1
    )[0]
    assert overview_segment.index("matchdayHeader(") < overview_segment.index(
        "accountStrip(data.account)"
    )
    assert overview_segment.index("matchdayCards(") < overview_segment.index(
        "accountStrip(data.account)"
    )


def test_dashboard_follows_design_system_spacing_type_and_touch_targets():
    styles = asset("styles.css")

    section_rule = css_rule(styles, ".section-block")
    action_heading_rule = css_rule(styles, ".action-rail .section-heading")
    refresh_rule = css_rule(styles, ".manual-refresh")
    chart_summary_rule = css_rule(styles, ".chart-table-fallback summary")
    evidence_summary_rule = css_rule(styles, ".event-evidence summary")
    strip_value_rule = css_rule(styles, ".strip-value,\n#beijing-clock")

    assert "--space-section: 64px" in styles
    assert "--space-section: 48px" in styles
    assert "--space-section: 32px" in styles
    assert "margin-top: var(--space-section)" in section_rule
    assert "margin-top: 0" in action_heading_rule
    # i551: 对齐 DESIGN.md button 高度 40px（原 44px 触控目标断言）
    assert "min-height: 40px" in refresh_rule
    assert "min-height: 44px" in chart_summary_rule
    assert "min-height: 44px" in evidence_summary_rule
    assert "min-width: 0" in strip_value_rule
    assert "text-overflow: ellipsis" in strip_value_rule
    assert "font-size: 13px" not in styles
    assert "font-size: 19px" not in styles
    assert "linear-gradient" not in styles
    assert "radial-gradient" not in styles


def test_wide_tables_are_contained_by_local_scrollers_on_narrow_viewports():
    styles = asset("styles.css")

    section_rule = css_rule(styles, ".section-block")
    command_children_rule = css_rule(styles, ".command-grid > *")
    scroller_rule = css_rule(styles, ".table-scroll")

    assert "min-width: 0" in section_rule
    assert "min-width: 0" in command_children_rule
    assert "width: 100%" in scroller_rule
    assert "min-width: 0" in scroller_rule
    assert "overflow-x: auto" in scroller_rule


def test_overview_keeps_global_workflow_separate_and_labels_sections():
    script = asset("app.js")

    assert "全局最近工作流 · 未与比赛绑定" in script
    assert "matchTimeline(data.upcoming_matches || [], workflow)" not in script
    # i551: workflow/alerts collapsed into systemActivityPanel details
    assert (
        "actionRail(data.alerts || [], data.next_automation_at, workflow)"
        not in script
    )
    assert "systemActivityPanel(data, workflow)" in script
    assert '"aria-labelledby": "system-activity-heading"' in script
    assert 'id: "system-activity-heading"' in script
    # 770b52d (#556): base cadence copy 6h -> 12h (data-verified)
    assert 'nextRun ? beijingTime(nextRun) : "每 12 小时"' in script
    assert "基础巡检每 12 小时 · 暂无比赛专属运行" in script
    assert "尚未安排自动运行" not in script


def test_performance_renderer_keeps_cash_and_decision_ledgers_visibly_separate():
    script = asset("app.js")

    for token in (
        "function lineChart",
        "function scaledPath",
        "function actualPerformance",
        "function decisionPerformance",
        "function tradeDistribution",
        "function groupActualResult",
        "账户真实结果",
        "策略决策评估",
        "非现金盈亏",
        "手续费不完整",
        "样本少于 30 场",
        'role: "img"',
        '"aria-label": label',
        'dataTable(columns, rows, `${label}数据表`)',
        "annualized_return",
        "单笔盈亏分布",
    ):
        assert token in script

    assert "canvas" not in script.lower()
    assert "chart.js" not in script.lower()
    assert "annualized_return ||" not in script
    assert "group.sample_count || 0" not in script
    assert "actual: groupActualResult(group)" in script


def test_performance_renderer_uses_exact_series_and_truthful_missing_values():
    script = asset("app.js")

    for token in (
        "latestEquity",
        "maximumDrawdown",
        "actualWinRate",
        "averagePnl",
        'metric("未实现盈亏", "—"',
        "data.actual_points || []",
        "data.equity_points || []",
        'method: "GET"',
    ):
        assert token in script


def test_performance_styles_define_a_ledger_plot_and_responsive_group_table():
    styles = asset("styles.css")

    for token in (
        ".performance-ledger",
        ".ledger-rule",
        ".chart-panel",
        ".chart-plot",
        ".chart-axis",
        ".chart-table-fallback",
        ".performance-groups",
        ".ledger-note",
        ".trade-distribution",
        ".trade-distribution__bar",
    ):
        assert token in styles


def test_chart_geometry_executes_for_single_point_and_flat_series():
    result = execute_js_segment(
        "function finiteValues",
        "function lineChart",
        "({one: typeof scaledPoints === 'function' ? scaledPoints([5]) : null, "
        "flat: typeof scaledPoints === 'function' ? scaledPoints([5, 5]) : null})",
    )

    assert result["one"] == [{"x": 372, "y": 103}]
    assert result["flat"] == [{"x": 42, "y": 103}, {"x": 702, "y": 103}]
    assert 'svgElement("circle"' in asset("app.js")


def test_distribution_width_executes_zero_as_zero_magnitude():
    result = execute_js_segment(
        "function distributionBarWidth",
        "function tradeDistribution",
        "({zero: distributionBarWidth(0, 10), half: distributionBarWidth(5, 10)})",
    )

    assert result == {"zero": 0, "half": 50}


def test_drawdown_executes_non_positive_histories_as_unavailable():
    result = execute_js_segment(
        "function maximumDrawdown",
        "function actualWinRate",
        "({negative: maximumDrawdown([{equity:-10},{equity:-20}]), "
        "zero: maximumDrawdown([{equity:0},{equity:-1}]), "
        "positive: maximumDrawdown([{equity:100},{equity:90},"
        "{equity:95},{equity:80}])})",
    )

    assert result["negative"] is None
    assert result["zero"] is None
    assert result["positive"] == 0.2


def test_diagnostics_renderer_is_read_only_and_exposes_durable_evidence():
    script = asset("app.js")
    start = script.index("function healthMatrix")
    end = script.index("const routes =", start)
    diagnostics = script[start:end]

    for token in (
        "function healthMatrix",
        "function automationHistory",
        "function reconciliationTable",
        "function cashReconciliationTable",
        "function diagnosticTable",
        "function resolvedHistory",
        "function orderTimelinePanel",
        "data.health",
        "data.reconciliation",
        "data.cash_reconciliation",
        'api(`/api/orders/${encodeURIComponent(orderId)}/timeline`',
        "通过批准渠道处理",
        "approval_required",
        "recommendation",
        "30_000",
        'node("details"',
        'node("code"',
    ):
        assert token in diagnostics

    for forbidden in (
        'method: "POST"',
        'method: "PUT"',
        'method: "PATCH"',
        'method: "DELETE"',
        "提交订单",
        "取消订单",
        "修复订单",
    ):
        assert forbidden not in diagnostics


def test_diagnostics_renderer_exposes_external_platform_trades():
    script = asset("app.js")

    assert "function externalActivity" in script
    assert "externalActivity(data.external_activity)" in script
    assert "平台直接交易" in script
    # external trades are displayed honestly (side/price/size) without
    # synthesizing a per-trade realized P&L
    assert "realized_pnl" not in script.split("function externalActivity")[1].split(
        "async function renderDiagnostics"
    )[0]
    styles = asset("styles.css")

    for token in (
        ".health-matrix",
        ".health-row",
        ".incident-tape",
        ".evidence-drawer",
        ".evidence-grid",
        ".order-timeline",
        ".reconciliation-table",
    ):
        assert token in styles


def test_schedule_refresh_executes_for_each_route_and_stops_after_navigation():
    script = asset("app.js")
    segment = script[
        script.index("function scheduleRefresh") : script.index(
            "function commandGrid"
        )
    ]
    program = f"""
let refreshTimer = null;
let route = "diagnostics";
let count = 0;
const timers = [];
const window = {{
  clearTimeout: () => {{}},
  setTimeout: (callback, delay) => {{
    timers.push({{callback, delay}});
    return timers.length;
  }},
}};
function activeRoute() {{ return route; }}
{segment}
scheduleRefresh(() => count += 1, 30000);
timers.shift().callback();
route = "performance";
scheduleRefresh(() => count += 10, 30000);
timers.shift().callback();
scheduleRefresh(() => count += 100, 30000);
route = "overview";
timers.shift().callback();
console.log(JSON.stringify({{count, delays: timers.map((item) => item.delay)}}));
"""
    result = subprocess.run(
        ["node", "--input-type=module", "--eval", program],
        check=True,
        capture_output=True,
        text=True,
    )

    assert json.loads(result.stdout)["count"] == 11
    performance = script[
        script.index("async function renderPerformance") : script.index(
            "function healthMatrix"
        )
    ]
    assert "scheduleRefresh(renderPerformance, 30_000)" in performance


def test_stale_ready_health_is_rendered_as_review_with_visible_freshness():
    result = execute_js_segment(
        "function healthDisplayState",
        "function automationHistory",
        "({state: healthDisplayState({status:'ready', freshness:'stale'}), "
        "label: healthDisplayLabel({status:'ready', freshness:'stale'})})",
    )

    assert result == {"state": "review", "label": "ready · 已过期"}
    script = asset("app.js")
    health = script[
        script.index("function healthDisplayState") : script.index(
            "function automationHistory"
        )
    ]
    assert 'className: "health-row__freshness"' in health
    assert 'attrs: { "data-state": row.freshness || "unknown" }' in health
