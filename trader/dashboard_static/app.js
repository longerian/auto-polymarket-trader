const app = document.querySelector("#app");
const pageTitle = document.querySelector("#page-title");
const pageKicker = document.querySelector("#page-kicker");
const pageSummary = document.querySelector("#page-summary");
const beijingClock = document.querySelector("#beijing-clock");
const dataFreshness = document.querySelector("#data-freshness");
const nextAutomation = document.querySelector("#next-automation");
const navigation = [...document.querySelectorAll("[data-route]")];

const routeCopy = {
  overview: {
    title: "比赛日",
    kicker: "赛事运营 / MATCH OPS",
    summary: "下一场比赛、当前阶段与阻断一目了然。",
    endpoint: "/api/overview",
  },
  performance: {
    title: "资产与表现",
    kicker: "账本复盘 / LEDGER REVIEW",
    summary: "现金损益与非现金决策评估独立呈现。",
    endpoint: "/api/performance",
  },
  diagnostics: {
    title: "诊断与恢复",
    kicker: "运行健康 / SYSTEM HEALTH",
    summary: "检查自动运行、对账状态与需要回到 Codex 处理的阻断。",
    endpoint: "/api/diagnostics",
  },
};

const freshnessCopy = {
  fresh: "最新",
  stale: "已过期",
  unknown: "未知",
  unavailable: "不可用",
};

let activeRequest = null;
let refreshTimer = null;

async function api(path, signal) {
  const response = await fetch(path, { method: "GET", cache: "no-store", signal });
  if (!response.ok) {
    throw new Error(`${response.status}:${path}`);
  }
  return response.json();
}

function beijingTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    dateStyle: "medium",
    timeStyle: "short",
    hour12: false,
  }).format(date);
}

function currentBeijingTime(value = new Date()) {
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(value);
}

function node(tag, options = {}) {
  const element = document.createElement(tag);
  if (options.className) element.className = options.className;
  if (options.text !== undefined) element.textContent = String(options.text);
  if (options.attrs) {
    for (const [name, value] of Object.entries(options.attrs)) {
      element.setAttribute(name, String(value));
    }
  }
  if (options.children) element.append(...options.children.filter(Boolean));
  return element;
}

function statusBadge(label, status = "unknown") {
  return node("span", {
    className: "status-badge",
    text: label || "未知",
    attrs: { "data-status": status },
  });
}

function metric(label, value, meta = "", status = "unknown") {
  const children = [
    node("p", { className: "metric__label", text: label }),
    node("p", {
      className: "metric__value",
      text: value ?? "—",
      attrs: { "data-status": status },
    }),
  ];
  if (meta) children.push(node("p", { className: "metric__meta", text: meta }));
  return node("article", { className: "metric", children });
}

function sectionHeading(title, note = "", options = {}) {
  const children = [node("h2", {
    text: title,
    attrs: options.id ? { id: options.id } : {},
  })];
  if (note) children.push(node("p", { text: note }));
  return node("header", { className: "section-heading", children });
}

function dataTable(columns, rows, caption) {
  const table = node("table", { className: "data-table" });
  table.append(node("caption", { className: "visually-hidden", text: caption }));
  const headerRow = node("tr");
  for (const column of columns) {
    headerRow.append(node("th", { text: column.label, attrs: { scope: "col" } }));
  }
  table.append(node("thead", { children: [headerRow] }));
  const body = node("tbody");
  for (const row of rows) {
    const tableRow = node("tr");
    for (const column of columns) {
      tableRow.append(node("td", { text: row[column.key] ?? "—" }));
    }
    body.append(tableRow);
  }
  table.append(body);
  return node("div", { className: "table-scroll", children: [table] });
}

function timeline(items, label = "运营时间线") {
  const list = node("ol", { className: "timeline", attrs: { "aria-label": label } });
  for (const item of items) {
    list.append(node("li", {
      className: "timeline__item",
      children: [
        node("time", {
          className: "timeline__time",
          text: beijingTime(item.occurred_at),
          attrs: item.occurred_at ? { datetime: item.occurred_at } : {},
        }),
        node("span", { className: "timeline__marker", attrs: { "aria-hidden": "true" } }),
        node("div", {
          children: [
            node("p", { className: "timeline__title", text: item.title || "未命名事件" }),
            item.detail ? node("p", { className: "timeline__detail", text: item.detail }) : null,
          ],
        }),
      ],
    }));
  }
  return list;
}

function alertItem(title, detail, severity = "review") {
  return node("article", {
    className: "alert",
    attrs: { "data-severity": severity },
    children: [node("div", {
      className: "alert__body",
      children: [
        node("h3", { text: title }),
        detail ? node("p", { text: detail }) : null,
      ],
    })],
  });
}

function emptyState(title, detail, options = {}) {
  return node("section", {
    className: "empty-state",
    attrs: {
      "aria-label": title,
      "data-state": options.state || "empty",
    },
    children: [
      node("p", { className: "empty-state__code", text: options.code || "READ ONLY" }),
      node("h2", { text: title }),
      node("p", { text: detail }),
    ],
  });
}

const stageCopy = {
  created: "准备开始",
  syncing: "同步账户",
  health_checked: "健康检查完成",
  scanned: "扫描完成",
  awaiting_t24_research: "等待 T-24 研究",
  t24_finalized: "T-24 研究完成",
  awaiting_t2_window: "等待 T-2 复核窗口",
  awaiting_t2_research: "等待 T-2 复核",
  t2_finalized: "T-2 复核完成",
  preflight_ready: "只读预检完成",
  awaiting_trade_approval: "需要在 Codex 中批准",
  executing: "执行中",
  monitoring: "订单监控",
  reporting: "生成报告",
  completed: "流程完成",
};

const actionCopy = {
  research_t24: "返回 Codex 完成 T-24 研究",
  wait_t2: "等待 T-2 复核窗口",
  research_t2: "返回 Codex 完成 T-2 复核",
  approve_trade: "需要在 Codex 中批准",
  investigate: "返回 Codex 查看阻断原因",
  none: "无需操作",
};

const modeCopy = {
  conservative: "保守",
  balanced: "平衡",
  aggressive: "激进",
};

const outcomeCopy = {
  home: "主胜",
  draw: "平局",
  away: "客胜",
};

function money(value) {
  if (value === null || value === undefined || value === "") return "—";
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return `${numeric.toFixed(2)} USDC`;
}

function price(value) {
  if (value === null || value === undefined || value === "") return "—";
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric.toFixed(3) : "—";
}

function actionLabel(workflow) {
  if (!workflow) return "等待下一次扫描";
  if (workflow.status === "blocked" || workflow.status === "failed") {
    return actionCopy.investigate;
  }
  if (workflow.stage === "awaiting_trade_approval") {
    return stageCopy.awaiting_trade_approval;
  }
  return actionCopy[workflow.next_action] || stageCopy[workflow.stage] || "查看流程状态";
}

function accountStrip(account) {
  const state = account?.freshness || "unavailable";
  const asOf = account?.equity?.as_of ? `更新于 ${beijingTime(account.equity.as_of)}` : "没有账户快照";
  const section = node("section", {
    className: "account-strip section-block",
    attrs: { "aria-labelledby": "account-heading", "data-state": state },
    children: [
      sectionHeading(
        "账户状态",
        state === "unavailable" ? "账户快照不可用" : asOf,
        { id: "account-heading" },
      ),
      node("div", {
        className: "metric-grid",
        children: [
          metric("账户权益", money(account?.equity?.value), asOf, state),
          metric("可用资金", money(account?.cash?.value), "可用于风险预算", state),
          metric("持仓价值", money(account?.position_value?.value), "按最近一次同步", state),
          metric("当前敞口", money(account?.open_risk?.value), "已占用最大亏损", state),
        ],
      }),
    ],
  });
  return section;
}

function workflowCommand(workflow) {
  const stage = workflow ? stageCopy[workflow.stage] || workflow.stage : "尚未创建流程";
  const status = workflow?.status || "waiting";
  return node("div", {
    className: "next-action-band",
    attrs: { "data-status": status },
    children: [
      node("div", {
        children: [
          node("p", { className: "command-label", text: "全局最近工作流 · 未与比赛绑定" }),
          node("p", { className: "command-stage", text: stage }),
        ],
      }),
      node("div", {
        className: "next-action-band__action",
        children: [
          node("p", { className: "command-label", text: "下一步" }),
          node("p", { className: "command-action", text: actionLabel(workflow) }),
          workflow?.updated_at
            ? node("time", {
              className: "command-updated",
              text: `流程更新 ${beijingTime(workflow.updated_at)}`,
              attrs: { datetime: workflow.updated_at },
            })
            : null,
        ],
      }),
    ],
  });
}

function matchTimeline(matches) {
  if (!matches.length) {
    return emptyState(
      "暂无符合条件的比赛",
      "当前扫描范围内没有已验证的 90 分钟胜平负盘口。下一次自动扫描后这里会更新。",
      { code: "MATCH / EMPTY" },
    );
  }
  const nextMatch = matches[0];
  const kickoff = new Date(nextMatch.kickoff_at);
  const t24 = new Date(kickoff.valueOf() - 24 * 60 * 60 * 1000).toISOString();
  const t2 = new Date(kickoff.valueOf() - 2 * 60 * 60 * 1000).toISOString();
  const quoteNote = nextMatch.freshness === "stale"
    ? "行情已过期"
    : `行情 ${freshnessCopy[nextMatch.freshness] || freshnessCopy.unknown}`;
  const rows = matches.map((match) => ({
    match: match.title,
    league: match.league,
    kickoff: beijingTime(match.kickoff_at),
    quote: match.freshness === "stale" ? "行情已过期" : (freshnessCopy[match.freshness] || "未知"),
  }));
  return node("section", {
    className: "match-ledger section-block",
    attrs: { "aria-labelledby": "next-match-heading" },
    children: [
      node("header", {
        className: "match-ledger__header",
        children: [
          node("div", {
            children: [
              node("p", { className: "command-label", text: `下一场 · ${nextMatch.league}` }),
              node("h2", { text: nextMatch.title, attrs: { id: "next-match-heading" } }),
            ],
          }),
          node("div", {
            className: "kickoff-lockup",
            children: [
              node("span", { text: "北京时间开赛" }),
              node("time", { text: beijingTime(nextMatch.kickoff_at), attrs: { datetime: nextMatch.kickoff_at } }),
              statusBadge(quoteNote, nextMatch.freshness === "fresh" ? "ready" : "stop"),
            ],
          }),
        ],
      }),
      timeline([
        { occurred_at: t24, title: "T-24 研究", detail: "赛前资料研究与三策略生成" },
        { occurred_at: t2, title: "T-2 复核", detail: "刷新行情、阵容与只读预检" },
        { occurred_at: nextMatch.kickoff_at, title: "90 分钟赛果", detail: "主胜 / 平局 / 客胜" },
      ], "比赛研究时间线"),
      node("div", {
        className: "match-ledger__table",
        children: [dataTable([
          { key: "match", label: "比赛" },
          { key: "league", label: "赛事" },
          { key: "kickoff", label: "开赛" },
          { key: "quote", label: "行情" },
        ], rows, "未来符合条件的比赛" )],
      }),
    ],
  });
}

function actionRail(alerts, nextAutomationAt, workflow) {
  const railAlerts = alerts.length
    ? alerts
    : [{ title: "当前没有阻断", message: "继续等待自动扫描或下一研究窗口。", severity: "info" }];
  return node("aside", {
    className: "action-rail section-block",
    attrs: { "aria-labelledby": "alerts-heading" },
    children: [
      workflowCommand(workflow),
      sectionHeading(
        "行动与阻断",
        nextAutomationAt ? `下次运行 ${beijingTime(nextAutomationAt)}` : "尚未安排自动运行",
        { id: "alerts-heading" },
      ),
      node("div", {
        className: "alert-list",
        children: railAlerts.map((item) => alertItem(
          item.title,
          item.message,
          item.severity === "blocker" ? "blocker" : item.severity,
        )),
      }),
    ],
  });
}

function strategyCell(strategy) {
  const isPrimary = strategy.mode === "conservative";
  const hasPlan = strategy.status !== "unavailable";
  const coverage = strategy.covered_outcomes?.length
    ? strategy.covered_outcomes.map((item) => outcomeCopy[item] || item).join(" + ")
    : "尚未生成";
  const status = hasPlan ? strategy.status : "unavailable";
  return node("article", {
    className: `strategy-cell${isPrimary ? " strategy-cell--primary" : ""}`,
    attrs: { "data-mode": strategy.mode, "data-status": status },
    children: [
      node("header", {
        className: "strategy-cell__header",
        children: [
          node("div", {
            children: [
              node("p", { className: "strategy-cell__mode", text: modeCopy[strategy.mode] || strategy.mode }),
              node("p", { className: "strategy-cell__coverage", text: coverage }),
            ],
          }),
          statusBadge(hasPlan ? status : "未生成", hasPlan ? "review" : "stop"),
        ],
      }),
      isPrimary ? node("p", { className: "strategy-cell__preference", text: "默认首选 · 不代表可交易" }) : null,
      node("dl", {
        className: "strategy-cell__figures",
        children: [
          node("div", { children: [node("dt", { text: "目标限价" }), node("dd", { text: price(strategy.limit_price) })] }),
          node("div", { children: [node("dt", { text: "当前卖价" }), node("dd", { text: price(strategy.current_ask) })] }),
          node("div", { children: [node("dt", { text: "最大成本" }), node("dd", { text: money(strategy.maximum_cost) })] }),
          node("div", { children: [node("dt", { text: "最大亏损" }), node("dd", { text: money(strategy.max_loss) })] }),
        ],
      }),
      !hasPlan ? node("p", { className: "strategy-cell__note", text: "该模式没有最新策略，所有价格与成本保持为空。" }) : null,
    ],
  });
}

function strategyComparison(matches) {
  const first = matches[0];
  if (!first) return null;
  return node("section", {
    className: "strategy-comparison section-block",
    attrs: { "aria-labelledby": "strategy-heading" },
    children: [
      node("div", {
        children: [
          sectionHeading(
            "三种策略对照",
            `${first.title} · 只展示最新保存方案`,
            { id: "strategy-heading" },
          ),
          node("p", {
            className: "strategy-disclaimer",
            text: "模式决定结果覆盖与资金暴露；状态仍由预检、阻断和人工批准共同决定。",
          }),
        ],
      }),
      node("div", {
        className: "strategy-board",
        children: first.strategies.map(strategyCell),
      }),
    ],
  });
}

function manualRefreshControl(callback) {
  const button = node("button", {
    className: "manual-refresh",
    text: "刷新只读数据",
    attrs: { type: "button" },
  });
  button.addEventListener("click", callback);
  return button;
}

function scheduleRefresh(callback, delay) {
  if (refreshTimer) window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    if (activeRoute() === "overview") callback();
  }, delay);
}

function commandGrid(main, rail) {
  return node("div", { className: "command-grid", children: [main, rail] });
}

function updateClock() {
  const now = new Date();
  beijingClock.dateTime = now.toISOString();
  beijingClock.textContent = currentBeijingTime(now);
}

function updateOperationsStrip(data) {
  const state = freshnessState(data);
  dataFreshness.dataset.state = state;
  const generated = data.generated_at ? ` · ${beijingTime(data.generated_at)}` : "";
  dataFreshness.textContent = `${freshnessCopy[state] || freshnessCopy.unknown}${generated}`;

  const nextRun = data.next_automation_at || null;
  nextAutomation.dateTime = nextRun || "";
  nextAutomation.textContent = beijingTime(nextRun);
}

function freshnessState(data) {
  const direct = data.freshness;
  if (Object.hasOwn(freshnessCopy, direct)) return direct;
  const accountState = data.account?.equity?.freshness;
  if (Object.hasOwn(freshnessCopy, accountState)) return accountState;
  return "unknown";
}

function setRouteHeader(route) {
  const copy = routeCopy[route];
  pageTitle.textContent = copy.title;
  pageKicker.textContent = copy.kicker;
  pageSummary.textContent = copy.summary;
  document.title = `${copy.title} · Polymarket 赛事运营台`;
  for (const link of navigation) {
    if (link.dataset.route === route) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }
}

async function renderRoutePlaceholder(route) {
  const copy = routeCopy[route];
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    `正在读取${copy.title}`,
    "正在从本地只读账本加载最新状态。",
    { code: "GET / LOCAL" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api(copy.endpoint, activeRequest.signal);
    updateOperationsStrip(data);
    app.replaceChildren(emptyState(
      `${copy.title}数据已就绪`,
      "当前为安全的页面骨架，后续视图将只读呈现该账本。",
      { code: "READ / READY" },
    ));
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "本地数据暂时不可用",
      "可返回 Codex 对话查看服务或 SQLite 诊断；本页不会尝试修复。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

async function renderOverview() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取比赛日状态",
    "从本地只读账本加载账户、比赛、研究阶段与阻断。",
    { code: "GET / OVERVIEW" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api("/api/overview", activeRequest.signal);
    updateOperationsStrip(data);
    const workflow = data.workflows?.[0] || null;
    const refresh = manualRefreshControl(() => renderOverview());
    const page = [
      node("div", {
        className: "command-toolbar",
        children: [
          node("p", { text: "本页只读；批准与交易仍需返回 Codex。" }),
          refresh,
        ],
      }),
      accountStrip(data.account),
      commandGrid(
        matchTimeline(data.upcoming_matches || []),
        actionRail(data.alerts || [], data.next_automation_at, workflow),
      ),
    ];
    const comparison = strategyComparison(data.upcoming_matches || []);
    if (comparison) page.push(comparison);
    app.replaceChildren(...page);
    scheduleRefresh(renderOverview, 30_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "本地数据暂时不可用",
      "返回 Codex 查看服务或 SQLite 诊断；本页不会尝试修复。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

async function renderPerformance() {
  await renderRoutePlaceholder("performance");
}

async function renderDiagnostics() {
  await renderRoutePlaceholder("diagnostics");
}

const routes = {
  overview: renderOverview,
  performance: renderPerformance,
  diagnostics: renderDiagnostics,
};

function activeRoute() {
  const route = window.location.hash.replace(/^#\//, "");
  return Object.hasOwn(routes, route) ? route : "overview";
}

async function renderCurrentRoute({ moveFocus = false } = {}) {
  const route = activeRoute();
  if (refreshTimer) {
    window.clearTimeout(refreshTimer);
    refreshTimer = null;
  }
  if (window.location.hash !== `#/${route}`) {
    window.history.replaceState(null, "", `#/${route}`);
  }
  setRouteHeader(route);
  await routes[route]();
  if (moveFocus) app.focus({ preventScroll: true });
}

window.addEventListener("hashchange", () => renderCurrentRoute({ moveFocus: true }));
updateClock();
window.setInterval(updateClock, 1_000);
renderCurrentRoute();

// Reusable, safe DOM primitives used by the page renderers added in later tasks.
export {
  alertItem,
  api,
  beijingTime,
  dataTable,
  emptyState,
  metric,
  node,
  sectionHeading,
  statusBadge,
  timeline,
};
