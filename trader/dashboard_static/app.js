const app = document.querySelector("#app");
const pageTitle = document.querySelector("#page-title");
const pageKicker = document.querySelector("#page-kicker");
const pageSummary = document.querySelector("#page-summary");
const beijingClock = document.querySelector("#beijing-clock");
const dataFreshness = document.querySelector("#data-freshness");
const nextAutomation = document.querySelector("#next-automation");
const navigation = [...document.querySelectorAll("[data-route]")];

// 移动端侧边抽屉导航（i551 responsive UI）：顶栏汉堡按钮从左侧滑出 .rail，
// 遮罩点击 / 选项点击 / Esc 均关闭；桌面宽度下抽屉控件隐藏，逻辑保持无害。
const drawerToggle = document.querySelector("#drawer-toggle");
const rail = document.querySelector("#rail");
const navScrim = document.querySelector("#nav-scrim");
const DESKTOP_QUERY = window.matchMedia("(min-width: 769px)");

function openNavDrawer() {
  if (!rail || !drawerToggle) return;
  rail.classList.add("rail--open");
  rail.setAttribute("aria-hidden", "false");
  if (navScrim) navScrim.hidden = false;
  drawerToggle.setAttribute("aria-expanded", "true");
  drawerToggle.classList.add("drawer-toggle--active");
  document.body.classList.add("nav-drawer-open");
}

function closeNavDrawer() {
  if (!rail || !drawerToggle) return;
  if (!rail.classList.contains("rail--open")) return;
  rail.classList.remove("rail--open");
  rail.setAttribute("aria-hidden", "true");
  if (navScrim) navScrim.hidden = true;
  drawerToggle.setAttribute("aria-expanded", "false");
  drawerToggle.classList.remove("drawer-toggle--active");
  document.body.classList.remove("nav-drawer-open");
}

function resetDrawerForDesktop() {
  if (!rail || !drawerToggle) return;
  rail.classList.remove("rail--open");
  rail.setAttribute("aria-hidden", "false");
  if (navScrim) navScrim.hidden = true;
  drawerToggle.setAttribute("aria-expanded", "false");
  drawerToggle.classList.remove("drawer-toggle--active");
  document.body.classList.remove("nav-drawer-open");
}

if (drawerToggle) {
  drawerToggle.addEventListener("click", () => {
    if (drawerToggle.getAttribute("aria-expanded") === "true") closeNavDrawer();
    else openNavDrawer();
  });
}

if (navScrim) {
  navScrim.addEventListener("click", closeNavDrawer);
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeNavDrawer();
});

if (DESKTOP_QUERY.addEventListener) {
  DESKTOP_QUERY.addEventListener("change", (event) => {
    // 回到桌面宽度时收起抽屉并复位 aria 状态；进入窄屏则恢复隐藏
    if (event.matches) resetDrawerForDesktop();
    else if (rail) rail.setAttribute("aria-hidden", "true");
  });
}

// 初始状态：窄屏下抽屉关闭（rail 对辅助技术隐藏，直到展开）
if (rail && !DESKTOP_QUERY.matches) {
  rail.setAttribute("aria-hidden", "true");
}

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
    summary: "检查自动运行、对账状态与需要人工处理的阻断。",
    endpoint: "/api/diagnostics",
  },
  research: {
    title: "研究采集质量",
    kicker: "数据抽查 / RESEARCH QA",
    summary: "按场次审查研究证据、来源与置信度，红黄灯标记质量问题。",
    endpoint: "/api/research",
  },
  matchLifecycle: {
    title: "比赛生命周期",
    kicker: "生命周期 / MATCH LIFECYCLE",
    summary: "单场比赛从扫描、研究、决策、交易到复盘归档的全流程节点视图。",
  },
  researchDetail: {
    title: "研究采集质量",
    kicker: "数据抽查 / RESEARCH QA",
    summary: "按场次审查研究证据、来源与置信度，红黄灯标记质量问题。",
    endpoint: "/api/research",
  },
  delegationDetail: {
    title: "委派详情",
    kicker: "SYSTEM / DELEGATION DETAIL",
    summary: "单次委派全量记录：模型调用、降级、研究输出原文。",
    endpoint: "/api/delegations",
  },
  automationRunDetail: {
    title: "自动化运行详情",
    kicker: "SYSTEM / RUN DETAIL",
    summary: "单次运行完整属性与结果。",
    endpoint: "/api/automation",
  },
  cronJobDetail: {
    title: "定时任务详情",
    kicker: "SYSTEM / CRON DETAIL",
    summary: "任务运行态、最近实例与属性。",
    endpoint: "/api/cron-gateway",
  },
  predictions: {
    title: "预测 vs 结果",
    kicker: "命中复盘 / PREDICTION REVIEW",
    summary: "预测首位对照实际赛果，按阶段与联赛统计命中率。",
    endpoint: "/api/predictions",
  },
  system: {
    title: "系统运行",
    kicker: "透明化 / SYSTEM OPS",
    summary: "自动化运行时间线、模型委派轨迹与 cron 定时任务全景。",
    endpoint: "/api/automation",
  },
  evolution: {
    title: "实验与评测",
    kicker: "进化复盘 / EVOLUTION & EVAL",
    summary: "实验生命周期、参数 diff、eval 报告卡片与 production 失败用例。",
    endpoint: "/api/experiments",
  },
  experimentDetail: {
    title: "实验详情",
    kicker: "EVOLUTION / EXPERIMENT DETAIL",
    summary: "假设全文、promotion gate 检查明细、配对评测与参数。",
    endpoint: "/api/experiment",
  },
  evalReportDetail: {
    title: "评测报告详情",
    kicker: "EVOLUTION / EVAL REPORT DETAIL",
    summary: "逐用例结果（评测轨迹）与报告全文。",
    endpoint: "/api/eval-report",
  },
  lessons: {
    title: "经验沉淀",
    kicker: "经验注册表 / LESSON REGISTRY",
    summary: "lesson 假设参数、验证状态灯、新鲜度与策略参数快照。",
    endpoint: "/api/lessons",
  },
  sportsdata: {
    title: "体育数据资产",
    kicker: "数据仓库 / SPORTS DATA ASSETS",
    summary: "football.db 各数据源观测沉淀、断供警示与赛程抽样。",
    endpoint: "/api/football/summary",
  },
};

const freshnessCopy = {
  fresh: "最新",
  stale: "已过期",
  unknown: "未知",
  unavailable: "不可用",
};

let activeRequest = null;
// #551 judge：声明提前避免 TDZ（renderCurrentRoute 启动调用早于原声明位置）
let judgeIndexCache = { at: 0, byMarket: null };
let researchPageState = { phase: "", date: "", offset: 0, limit: 50 };
let predictionPageState = { offset: 0, limit: 50 };
let sportsFixturesPage = { offset: 0, limit: 20 };
let sportsObservationsPage = { offset: 0, limit: 50 };
let sportsProviderFilter = null; // SPORTS-PROVIDER-FILTER: 点数据源卡片过滤采集明细
let sportsPlayedOnly = true; // FIXTURE-PLAYED-FILTER: 赛程默认只看已完赛（kickoff 已过），可切回全部
let predictionLeagueFilter = null; // 联赛下钻过滤（null = 全部）
// #588-P3: TDZ 声明提前（system 页冷启动直链曾 ReferenceError）
let systemPageState = { kind: "", status: "", offset: 0, limit: 50 };
let systemPageTab = "jobs";
let cronJobReceiptsState = { offset: 0 };
let delegationsPageState = { offset: 0, limit: 50 }; // i556-systabs: runs | delegations | jobs | manifest
let _sysDrawerEl = null;
function _openSysDrawer(titleText, bodyNode) {
  let drawer = document.getElementById("sys-drawer");
  let scrim = document.getElementById("sys-drawer-scrim");
  if (!drawer) {
    drawer = document.createElement("div");
    drawer.id = "sys-drawer";
    drawer.className = "sports-drawer";
    scrim = document.createElement("div");
    scrim.id = "sys-drawer-scrim";
    scrim.className = "sports-drawer-scrim";
    scrim.addEventListener("click", () => { drawer.classList.remove("open"); scrim.classList.remove("open"); });
    const closeBtn = document.createElement("button");
    closeBtn.textContent = "×";
    closeBtn.className = "sports-drawer-close";
    closeBtn.addEventListener("click", () => { drawer.classList.remove("open"); scrim.classList.remove("open"); });
    drawer.append(closeBtn);
    document.body.append(scrim, drawer);
  }
  drawer.replaceChildren(drawer.querySelector(".sports-drawer-close"));
  const h = document.createElement("h3");
  h.textContent = titleText;
  const body = document.createElement("div");
  body.className = "sports-drawer-body";
  body.append(bodyNode);
  drawer.append(h, body);
  drawer.classList.add("open");
  scrim.classList.add("open");
}


function _showAutomationRunDetail(row) {
  const wrap = document.createElement("div");
  const meta = document.createElement("p");
  meta.className = "ledger-note";
  meta.textContent = row.id + " | kind " + row.kind + " | " + row.status;
  wrap.append(meta);
  const kv = document.createElement("pre");
  kv.style.whiteSpace = "pre-wrap";
  kv.style.fontSize = "12px";
  kv.textContent = [
    "workflow: " + row.workflow_id,
    "scope: " + row.scope_key,
    "scheduled_for: " + (row.scheduled_for || "-"),
    "started: " + (row.started_at || "-") + "  completed: " + (row.completed_at || "-"),
    "elapsed: " + (row.elapsed_seconds != null ? row.elapsed_seconds.toFixed(1) + "s" : "-"),
    "failures: " + row.failure_count + "  claims: " + row.claim_count,
  ].join("\n");
  wrap.append(kv);
  if (row.finding) {
    const hdr = document.createElement("h4");
    hdr.textContent = "finding (per-run structured result)";
    wrap.append(hdr);
    const pre = document.createElement("pre");
    pre.style.whiteSpace = "pre-wrap";
    pre.style.fontSize = "11px";
    pre.textContent = JSON.stringify(row.finding, null, 2);
    wrap.append(pre);
  } else {
    const note = document.createElement("p");
    note.className = "ledger-note";
    note.textContent = "finding: (none recorded)";
    wrap.append(note);
  }
  _openSysDrawer("automation run detail", wrap);
}

const AUTOMATION_STATUS_COPY = {
  scheduled: "已排期",
  running: "运行中",
  completed: "已完成",
  failed: "失败",
  missed: "未执行(闭合)",
};

const AUTOMATION_STATUS_DATA = {
  scheduled: "unknown",
  running: "review",
  completed: "completed",
  failed: "blocked",
  missed: "blocked",
};

const DELEGATION_STATUS_COPY = {
  completed_valid: "有效完成",
  completed_invalid: "完成(无效)",
  failed_provider: "供应商失败",
  timed_out: "超时",
  spawned: "已派发",
};



let refreshTimer = null;
// i551：overview 载入的完整 workflow 列表，供告警卡片关联上下文（只读展示）。
let overviewWorkflows = [];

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
      // undefined/null 表示「不设置该属性」：此前 String(undefined)="undefined"
      // 会让 disabled 等布尔属性永远生效（翻页按钮全灭的根因）
      if (value === undefined || value === null) continue;
      element.setAttribute(name, String(value));
    }
  }
  if (options.style) {
    for (const [property, value] of Object.entries(options.style)) {
      element.style.setProperty(property, String(value));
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
      const value = row[column.key];
      // Cell values may be pre-built DOM nodes (badges, lamps, buttons, links)
      // or plain strings/numbers; only non-node values go through textContent
      // so structured cells keep their semantics (PR #557 P0-1).
      const cell = node("td");
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value === null || value === undefined ? "—" : String(value);
      tableRow.append(cell);
    }
    body.append(tableRow);
  }
  table.append(body);
  return node("div", { className: "table-scroll", children: [table] });
}

const SAFE_URL_RE = /^https?:\/\//i;

// source_url comes from research-run assessments persisted from operator
// research material — treat it as semi-trusted input (PR #557 P2-3): only
// http(s) URLs become links; anything else (javascript:, data:, malformed
// text) degrades to plain source text.
function safeLink(text, url) {
  if (!url || !SAFE_URL_RE.test(url)) return text || "—";
  return node("a", { text, attrs: { href: url, target: "_blank", rel: "noopener noreferrer" } });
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

// i551 展示层中性化：后端 message 若含 Codex 措辞，渲染时替换为中性文案（不修改后端数据）。
const CODEX_MESSAGE_REPLACEMENTS = [
  [/只能在 Codex 对话中/g, "需要在批准频道中"],
  [/在 Codex 对话中/g, "在批准频道中"],
  [/Codex 对话/g, "批准频道"],
  [/Codex/g, "批准频道"],
];

function neutralizeAlertMessage(message) {
  let text = String(message || "");
  for (const [pattern, replacement] of CODEX_MESSAGE_REPLACEMENTS) {
    text = text.replace(pattern, replacement);
  }
  return text;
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

// i551 告警上下文：workflow 型告警通过 scope_id 关联 workflow 列表，
// 补出「阶段 + 日期」上下文（workflow 未与单场比赛绑定，不冒充单场关联）。
function workflowAlertContext(alert, workflows) {
  const workflow = (workflows || []).find((item) => item.id === alert.scope_id);
  if (!workflow) return null;
  const date = workflow.updated_at ? beijingTime(workflow.updated_at) : null;
  const stage = stageCopy[workflow.stage] || workflow.stage;
  return { stage, date };
}

const RECENT_ALERT_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;

function alertTimestamp(item) {
  if (!item.updated_at) return 0;
  const time = new Date(item.updated_at).valueOf();
  return Number.isNaN(time) ? 0 : time;
}

function alertWithWorkflowContext(item, workflows) {
  if (item.scope_type !== "workflow") {
    return { ...item, message: neutralizeAlertMessage(item.message) };
  }
  const context = workflowAlertContext(item, workflows);
  const suffix = context
    ? [context.stage, context.date].filter(Boolean).join(" · ")
    : "流程 " + String(item.scope_id || "未知");
  return {
    ...item,
    message: [neutralizeAlertMessage(item.message), suffix].filter(Boolean).join(" — "),
  };
}

// i551 僵尸告警折叠：超过 7 天的告警默认折叠为「历史告警（N 条）」可展开区块。
function alertListItems(alerts, workflows) {
  const recent = [];
  const historical = [];
  const now = Date.now();
  for (const item of alerts) {
    const enriched = alertWithWorkflowContext(item, workflows);
    if (alertTimestamp(item) && now - alertTimestamp(item) > RECENT_ALERT_WINDOW_MS) {
      historical.push(enriched);
    } else {
      recent.push(enriched);
    }
  }
  return { recent, historical };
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
  awaiting_trade_approval: "等待交易批准（Discord 频道）",
  executing: "执行中",
  monitoring: "订单监控",
  reporting: "生成报告",
  completed: "流程完成",
};

const actionCopy = {
  research_t24: "等待系统完成 T-24 研究",
  wait_t2: "等待 T-2 复核窗口",
  research_t2: "等待系统完成 T-2 复核",
  approve_trade: "在 Discord 频道批准交易",
  investigate: "查看阻断详情（诊断页）",
  none: "无需操作",
};

const strategyNameCopy = {
  football_1x2_bounded_loss: "足球胜平负·有界亏损（主策略）",
  football_1x2_edge_sized: "足球胜平负·边际仓位",
};

function strategyLabel(key) {
  return strategyNameCopy[key] || key;
}

// 中英双标：宽处「中文（english_key）」，紧凑处直接 strategyLabel
function strategyLabelFull(key) {
  return strategyNameCopy[key] ? strategyNameCopy[key] + "（" + key + "）" : key;
}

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

function shares(value) {
  if (value === null || value === undefined || value === "") return "—";
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${numeric.toFixed(2)} 份` : "—";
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
        ],
      }),
      node("div", {
        className: "next-action-band__meta",
        children: [
          node("p", { className: "command-label", text: "更新时间" }),
          workflow?.updated_at
            ? node("time", {
              className: "command-updated",
              text: beijingTime(workflow.updated_at),
              attrs: { datetime: workflow.updated_at },
            })
            : node("p", { className: "command-updated", text: "尚无记录" }),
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
              node("p", { className: "command-label", text: `下一场 · ${leagueLabel(nextMatch.league)}` }),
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

// Reusable, safe DOM primitives used by the page renderers added in later tasks.
const OUTCOME_LABELS = { home: "主胜", draw: "平局", away: "客胜" };
const LEAGUE_LABELS = {
  epl: "英超", lal: "西甲", sea: "意甲", bun: "德甲", fl1: "法甲",
  ucl: "欧冠", uel: "欧联", mls: "美职联", bra: "巴甲", kor: "K联赛",
  mex: "墨超",
};
function strategyShort(id) {
  // daily-20260814T120042Z-m005-t2-507cc26f28d0-1_1_1-conservative -> t2·507cc26f·conservative
  const parts = String(id).split("-");
  if (parts.length < 4) return String(id);
  const short = parts.slice(2, 5).join("·");
  return short;
}

function leagueLabel(code) {
  if (!code) return "—";
  const zh = LEAGUE_LABELS[String(code).toLowerCase()];
  return zh ? zh + " " + code : String(code);
}

const CONFIDENCE_LABELS = { high: "高", medium: "中", low: "低" };
const PHASE_LABELS = { T24: "T-24", T2: "T-2" };

// ---- i551 比赛视角首页 ----

const SYSTEM_STATUS_COPY = {
  green: { label: "系统正常", state: "ready" },
  yellow: { label: "系统关注", state: "review" },
  red: { label: "系统异常", state: "stop" },
  unknown: { label: "系统未知", state: "unknown" },
};

function matchdayHeader(matches, systemStatus) {
  // 今日比赛按北京时间开球日聚合；下一场取最近 kickoff 倒计时。
  const next = matches[0] || null;
  const count = matches.length;
  const status = SYSTEM_STATUS_COPY[systemStatus] || SYSTEM_STATUS_COPY.unknown;
  const countdown = next
    ? `下一场开球 ${beijingTime(next.kickoff_at)}`
    : "暂无待开球比赛";
  const children = [
    node("div", {
      children: [
        node("p", { className: "command-label", text: "比赛日" }),
        node("h1", { className: "matchday-title", text: `今日比赛 ${count} 场` }),
        node("p", { className: "matchday-countdown", text: countdown }),
      ],
    }),
    node("div", {
      className: "matchday-status",
      attrs: { "data-status": status.state },
      children: [
        node("span", { className: "matchday-status__dot", text: "●", attrs: { "aria-hidden": "true" } }),
        node("span", { className: "matchday-status__label", text: status.label }),
      ],
    }),
  ];
  return node("header", {
    className: "matchday-header section-block",
    attrs: { "aria-labelledby": "matchday-heading" },
    children: [
      node("h2", {
        className: "visually-hidden",
        text: "比赛日概览",
        attrs: { id: "matchday-heading" },
      }),
      ...children,
    ],
  });
}

function matchPhaseBadge(phase, done) {
  return statusBadge(
    done ? `${phase} 已完成` : `${phase} 未开始`,
    done ? "ready" : "stop",
  );
}

function matchResearchRow(research) {
  // 无 research 或两阶段全无记录 → 红色「研究缺失」。
  const noResearch = !research || (!research.t24_done && !research.t2_done);
  if (noResearch) {
    return node("p", {
      className: "match-card__research-missing",
      text: "研究缺失",
      attrs: { "data-state": "stop" },
    });
  }
  const t24 = matchPhaseBadge("T-24", research.t24_done);
  const t2 = matchPhaseBadge("T-2", research.t2_done);
  return node("div", {
    className: "match-card__research",
    attrs: { "data-state": "ready" },
    children: [t24, t2],
  });
}

function matchPrediction(research) {
  if (!research || !research.predicted_top) {
    return node("p", {
      className: "match-card__prediction match-card__prediction--missing",
      text: "预测缺失",
      attrs: { "data-state": "stop" },
    });
  }
  const outcome = OUTCOME_LABELS[research.predicted_top] || research.predicted_top;
  const confidence = CONFIDENCE_LABELS[research.predicted_confidence]
    || research.predicted_confidence || "未知";
  const phase = PHASE_LABELS[research.predicted_phase] || research.predicted_phase || "";
  return node("p", {
    className: "match-card__prediction",
    attrs: { "data-state": "ready" },
    text: `${phase} 预测：${outcome} · 置信${confidence}`,
  });
}

function matchStrategyBadges(badges) {
  if (!badges?.length) {
    return node("p", {
      className: "match-card__strategies match-card__strategies--empty",
      text: "无策略/实验",
    });
  }
  return node("div", {
    className: "match-card__strategies",
    children: badges.map((badge) => node("span", {
      className: "strategy-chip",
      text: modeCopy[badge.mode] ? `${modeCopy[badge.mode]}${badge.decision_phase ? " " + PHASE_LABELS[badge.decision_phase] : ""}${badge.is_experiment ? " 实验" : ""}` : badge.label || badge.mode,
      attrs: {
        "data-mode": badge.mode,
        "data-experiment": badge.is_experiment ? "true" : "false",
      },
    })),
  });
}

function matchdayCards(matches) {
  if (!matches.length) {
    return emptyState(
      "暂无符合条件的比赛",
      "当前扫描范围内没有已验证的 90 分钟胜平负盘口。下一次自动扫描后这里会更新。",
      { code: "MATCH / EMPTY" },
    );
  }
  return node("section", {
    className: "matchday-list section-block",
    attrs: { "aria-labelledby": "matchday-list-heading" },
    children: [
      node("h2", {
        className: "visually-hidden",
        text: "比赛卡片列表",
        attrs: { id: "matchday-list-heading" },
      }),
      node("div", {
        className: "matchday-cards",
        children: matches.map((match) => node("article", {
          className: "match-card",
          attrs: {
            "data-match-card": match.market_id,
            tabindex: "0",
            role: "button",
            "aria-label": `查看 ${match.title} 比赛详情`,
          },
          children: [
            node("header", {
              className: "match-card__header",
              children: [
                node("div", {
                  children: [
                    node("p", { className: "match-card__league", text: leagueLabel(match.league) }),
                    node("h3", { className: "match-card__title", text: match.title }),
                  ],
                }),
                node("div", {
                  className: "match-card__kickoff",
                  children: [
                    node("span", { className: "command-label", text: "开球倒计时" }),
                    node("time", {
                      text: beijingTime(match.kickoff_at),
                      attrs: { datetime: match.kickoff_at },
                    }),
                  ],
                }),
              ],
            }),
            matchResearchRow(match.research),
            matchPrediction(match.research),
            matchStrategyBadges(match.strategy_badges),
            node("p", {
              className: "match-card__hint",
              text: "点击查看研究详情",
            }),
          ],
        })),
      }),
    ],
  });
}

function systemActivityPanel(data, workflow) {
  // i551：系统动态折叠条——现有 workflow 状态 + 告警 + 行动收编为
  // 默认收起的 <details>，一行摘要供快速扫视。
  const alerts = data.alerts || [];
  const groups = alertListItems(alerts, overviewWorkflows);
  const blockerCount = alerts.filter((item) => item.severity === "blocker").length;
  const workflowNote = workflow
    ? `${stageCopy[workflow.stage] || workflow.stage} · ${beijingTime(workflow.updated_at)}`
    : "尚无工作流";
  const summaryText = `系统动态 · ${workflowNote} · 告警 ${alerts.length} 条（阻断 ${blockerCount}）`;
  const children = [
    workflowCommand(workflow),
    node("div", {
      className: "alert-list",
      children: (groups.recent.length ? groups.recent : [{
        title: "当前没有阻断",
        message: "继续等待自动扫描或下一研究窗口。",
        severity: "info",
      }]).map((item) => alertItem(
        item.title,
        item.message,
        item.severity === "blocker" ? "blocker" : item.severity,
      )),
    }),
  ];
  if (groups.historical.length) {
    children.push(node("details", {
      className: "alert-history",
      children: [
        node("summary", { text: `历史告警（${groups.historical.length} 条）` }),
        node("div", {
          className: "alert-list alert-list--historical",
          children: groups.historical.map((item) => alertItem(
            item.title,
            item.message,
            item.severity === "blocker" ? "blocker" : item.severity,
          )),
        }),
      ],
    }));
  }
  return node("details", {
    className: "system-activity section-block",
    attrs: { "aria-labelledby": "system-activity-heading" },
    children: [
      node("summary", { text: summaryText, attrs: { id: "system-activity-heading" } }),
      ...children,
    ],
  });
}

async function renderMatchDetail(marketId) {
  // i551：卡片点击 → 比赛详情，复用研究详情渲染（模块2）；
  // 顶部追加该场策略/实验徽标，实验徽标可点跳 #/evolution。
  await renderResearchDetail(marketId, () => renderOverview());
  try {
    const data = await api("/api/overview");
    const match = (data.upcoming_matches || []).find(
      (item) => item.market_id === marketId,
    );
    const badges = match?.strategy_badges || [];
    if (!badges.length) return;
    const toolbar = app.querySelector(".command-toolbar");
    if (!toolbar) return;
    const badgeRow = node("div", {
      className: "match-detail-badges",
      children: badges.map((badge) => {
        const chip = node("button", {
          className: "strategy-chip strategy-chip--link",
          text: (modeCopy[badge.mode] || badge.mode)
            + (badge.decision_phase ? " " + (PHASE_LABELS[badge.decision_phase] || badge.decision_phase) : "")
            + (badge.is_experiment ? " 实验" : ""),
          attrs: {
            type: "button",
            "data-mode": badge.mode,
            "data-experiment": badge.is_experiment ? "true" : "false",
            title: badge.strategy_id,
          },
        });
        if (badge.is_experiment) {
          chip.addEventListener("click", () => {
            window.location.hash = "#/evolution";
          });
        }
        return chip;
      }),
    });
    toolbar.after(badgeRow);
  } catch {
    // 徽标为增强信息，失败不阻塞详情。
  }
}

function actionRail(alerts, nextAutomationAt, workflow) {
  // i551：workflow 告警补比赛/阶段上下文；>7 天的陈旧告警折叠为历史区块。
  const groups = alertListItems(alerts, overviewWorkflows);
  const railAlerts = groups.recent.length
    ? groups.recent
    : [{ title: "当前没有阻断", message: "继续等待自动扫描或下一研究窗口。", severity: "info" }];
  const children = [
    node("div", {
      className: "alert-list",
      children: railAlerts.map((item) => alertItem(
        item.title,
        item.message,
        item.severity === "blocker" ? "blocker" : item.severity,
      )),
    }),
  ];
  if (groups.historical.length) {
    children.push(node("details", {
      className: "alert-history",
      children: [
        node("summary", { text: `历史告警（${groups.historical.length} 条）` }),
        node("div", {
          className: "alert-list alert-list--historical",
          children: groups.historical.map((item) => alertItem(
            item.title,
            item.message,
            item.severity === "blocker" ? "blocker" : item.severity,
          )),
        }),
      ],
    }));
  }
  return node("aside", {
    className: "action-rail section-block",
    attrs: { "aria-labelledby": "alerts-heading" },
    children: [
      workflowCommand(workflow),
      node("div", {
        className: "action-rail__alerts",
        children: [
          sectionHeading(
            "行动与阻断",
            nextAutomationAt
              ? `已登记运行 ${beijingTime(nextAutomationAt)}`
              : "基础巡检每 12 小时 · 暂无比赛专属运行",
            { id: "alerts-heading" },
          ),
          ...children,
        ],
      }),
    ],
  });
}

function strategyCell(strategy) {
  const hasPlan = strategy.status !== "unavailable";
  const hasPreview = Boolean(strategy.preview_as_of);
  const isPrimary = strategy.active_strategy === true
    || (strategy.mode === "conservative" && hasPlan);
  const coverage = strategy.covered_outcomes?.length
    ? strategy.covered_outcomes.map((item) => outcomeCopy[item] || item).join(" + ")
    : "未启用";
  let badgeLabel = "未启用";
  let badgeState = "stop";
  if (hasPlan && !hasPreview) {
    badgeLabel = "待预检";
    badgeState = "review";
  } else if (strategy.preview_ready === true && strategy.preview_freshness === "fresh") {
    badgeLabel = "只读就绪";
    badgeState = "ready";
  } else if (strategy.preview_ready === true) {
    badgeLabel = "预览过期";
    badgeState = "review";
  } else if (hasPreview) {
    badgeLabel = "预检阻断";
    badgeState = "stop";
  }
  const snapshotNote = hasPreview
    ? `预览于 ${beijingTime(strategy.preview_as_of)} · ${freshnessCopy[strategy.preview_freshness] || "未知"}`
    : "尚无只读预检快照";
  const blockerNote = strategy.blockers?.length
    ? `阻断：${strategy.blockers[0]}`
    : "只读预览，不代表批准或已下单。";
  return node("article", {
    className: `strategy-cell${isPrimary ? " strategy-cell--primary" : ""}`,
    attrs: { "data-mode": strategy.mode, "data-status": badgeState },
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
          statusBadge(badgeLabel, badgeState),
        ],
      }),
      isPrimary ? node("p", { className: "strategy-cell__preference", text: "当前 live 策略 · 仅展示只读执行预览" }) : null,
      hasPlan ? node("dl", {
        className: "strategy-cell__figures",
        children: [
          node("div", { children: [node("dt", { text: "目标限价" }), node("dd", { text: price(strategy.limit_price) })] }),
          node("div", { children: [node("dt", { text: "当前卖价" }), node("dd", { text: price(strategy.current_ask) })] }),
          node("div", { children: [node("dt", { text: "目标份额" }), node("dd", { text: shares(strategy.target_size) })] }),
          node("div", { children: [node("dt", { text: "合约本金" }), node("dd", { text: money(strategy.principal) })] }),
          node("div", { children: [node("dt", { text: "最坏手续费" }), node("dd", { text: money(strategy.worst_case_fee) })] }),
          node("div", { children: [node("dt", { text: "最大成本" }), node("dd", { text: money(strategy.maximum_cost) })] }),
          node("div", { children: [node("dt", { text: "最大亏损" }), node("dd", { text: money(strategy.max_loss) })] }),
          node("div", { children: [node("dt", { text: "命中盈利" }), node("dd", { text: money(strategy.profit_if_hit) })] }),
          node("div", { children: [node("dt", { text: "损失上限" }), node("dd", { text: strategy.max_loss_fraction == null ? "—" : `${(Number(strategy.max_loss_fraction) * 100).toFixed(0)}%` })] }),
        ],
      }) : null,
      hasPlan ? node("p", { className: "strategy-cell__snapshot", text: snapshotNote }) : null,
      hasPlan ? node("p", {
        className: "strategy-cell__note",
        text: blockerNote,
        attrs: { "data-state": strategy.blockers?.length ? "stop" : "neutral" },
      }) : node("p", {
        className: "strategy-cell__note",
        text: "该模式未启用，不参与预检、批准或下单。",
      }),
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
            "策略执行预览",
            `${first.title} · 当前 live 策略与未启用模式`,
            { id: "strategy-heading" },
          ),
          node("p", {
            className: "strategy-disclaimer",
            text: "只有标记为当前 live 的策略能够进入审批；其他模式仅说明未启用状态。所有数据均为只读快照，最终仍须通过 T-2 复核和人工批准。",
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
  const scheduledRoute = activeRoute();
  refreshTimer = window.setTimeout(() => {
    if (activeRoute() === scheduledRoute) callback();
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
  nextAutomation.textContent = nextRun ? beijingTime(nextRun) : "每 12 小时";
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
  // 路由切换视为一次导航选择：移动端抽屉自动收起
  closeNavDrawer();
}

function svgElement(tag, attributes = {}) {
  const namespace = ["http:", "//www.w3.org/2000/svg"].join("");
  const element = document.createElementNS(namespace, tag);
  for (const [name, value] of Object.entries(attributes)) {
    element.setAttribute(name, String(value));
  }
  return element;
}

function finiteValues(values) {
  return values.map(Number).filter(Number.isFinite);
}

function scaledPoints(values, width = 720, height = 220) {
  const numeric = finiteValues(values);
  if (!numeric.length) return [];
  const left = 42;
  const right = width - 18;
  const top = 18;
  const bottom = height - 32;
  const minimum = Math.min(...numeric);
  const maximum = Math.max(...numeric);
  const span = maximum - minimum;
  return numeric.map((value, index) => {
    const x = numeric.length === 1
      ? (left + right) / 2
      : left + (index / (numeric.length - 1)) * (right - left);
    const y = span === 0
      ? (top + bottom) / 2
      : bottom - ((value - minimum) / span) * (bottom - top);
    return { x, y };
  });
}

function scaledPath(values, width = 720, height = 220) {
  return scaledPoints(values, width, height).map(({ x, y }, index) => (
    `${index ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`
  )).join(" ");
}

function lineChart(points, { label, valueKey, valueLabel, formatter = money }) {
  if (!points.length) return emptyState(`${label}暂无数据`, "账本还没有可绘制的精确观测值。", { code: "LEDGER / EMPTY" });
  const values = points.map((point) => Number(point[valueKey]));
  if (values.some((value) => !Number.isFinite(value))) {
    return emptyState(`${label}不可用`, "观测值不完整，图表不会用 0 代替缺失数据。", { code: "LEDGER / UNKNOWN" });
  }
  const minimum = Math.min(...values);
  const maximum = Math.max(...values);
  const svg = svgElement("svg", { viewBox: "0 0 720 220", role: "img", "aria-label": label });
  svg.classList.add("chart-plot");
  svg.append(
    svgElement("line", { x1: 42, y1: 188, x2: 702, y2: 188, class: "chart-axis" }),
    svgElement("line", { x1: 42, y1: 18, x2: 42, y2: 188, class: "chart-axis" }),
  );
  const maximumLabel = svgElement("text", { x: 42, y: 13, class: "chart-axis-label" });
  maximumLabel.textContent = formatter(maximum);
  const minimumLabel = svgElement("text", { x: 42, y: 211, class: "chart-axis-label" });
  minimumLabel.textContent = formatter(minimum);
  const path = svgElement("path", {
    d: scaledPath(values, 720, 220),
    class: "chart-line",
    fill: "none",
    "vector-effect": "non-scaling-stroke",
  });
  svg.append(maximumLabel, minimumLabel, path);
  for (const point of scaledPoints(values, 720, 220)) {
    svg.append(svgElement("circle", {
      cx: point.x.toFixed(2),
      cy: point.y.toFixed(2),
      r: values.length === 1 ? 4 : 2.5,
      class: "chart-point",
    }));
  }

  const rows = points.map((point) => ({
    observed: beijingTime(point.occurred_at),
    value: formatter(point[valueKey]),
  }));
  const columns = [
    { key: "observed", label: "观测时间" },
    { key: "value", label: valueLabel },
  ];
  return node("figure", {
    className: "chart-panel",
    children: [
      node("figcaption", {
        children: [
          node("strong", { text: label }),
          node("span", { text: `${points.length} 个精确观测` }),
        ],
      }),
      svg,
      node("details", {
        className: "chart-table-fallback",
        children: [
          node("summary", { text: "查看图表数据表" }),
          dataTable(columns, rows, `${label}数据表`),
        ],
      }),
    ],
  });
}

function latestEquity(points) {
  return points.length ? points[points.length - 1].equity : null;
}

function maximumDrawdown(points) {
  const values = points.map((point) => Number(point.equity));
  if (!values.length || values.some((value) => !Number.isFinite(value))) return null;
  let peak = null;
  let worst = 0;
  for (const value of values) {
    if (peak === null && value <= 0) continue;
    peak = peak === null ? value : Math.max(peak, value);
    worst = Math.max(worst, (peak - value) / peak);
  }
  return peak === null ? null : worst;
}

function actualWinRate(points) {
  if (!points.length) return null;
  return points.filter((point) => Number(point.realized_pnl) > 0).length / points.length;
}

function averagePnl(points, direction) {
  const values = points
    .map((point) => Number(point.realized_pnl))
    .filter((value) => Number.isFinite(value) && (direction === "win" ? value > 0 : value < 0));
  if (!values.length) return null;
  return values.reduce((total, value) => total + value, 0) / values.length;
}

function percentage(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${(numeric * 100).toFixed(1)}%` : "—";
}

function cumulativeActualPoints(points) {
  let cumulative = 0;
  return points.map((point) => {
    cumulative += Number(point.realized_pnl);
    return { occurred_at: point.occurred_at, cumulative };
  });
}

function distributionBarWidth(value, maximum) {
  const numeric = Number(value);
  const scale = Number(maximum);
  if (!Number.isFinite(numeric) || !Number.isFinite(scale) || scale <= 0) return null;
  return (Math.abs(numeric) / scale) * 100;
}

function tradeDistribution(points) {
  if (!points.length) {
    return node("section", {
      className: "trade-distribution",
      attrs: { "aria-labelledby": "distribution-heading" },
      children: [
        sectionHeading("单笔盈亏分布", "暂无费用完整的已执行交易", { id: "distribution-heading" }),
      ],
    });
  }
  const values = points.map((point) => Number(point.realized_pnl));
  if (values.some((value) => !Number.isFinite(value))) {
    return emptyState("单笔盈亏分布不可用", "交易结果存在缺失值，不会按 0 绘制。", { code: "TRADES / UNKNOWN" });
  }
  const maximum = Math.max(...values.map(Math.abs), 1);
  const list = node("ol", {
    className: "trade-distribution__list",
    attrs: { "aria-label": "费用完整的已执行交易盈亏" },
  });
  points.forEach((point, index) => {
    const value = values[index];
    const state = value > 0 ? "positive" : value < 0 ? "negative" : "flat";
    const width = distributionBarWidth(value, maximum);
    const bar = node("span", {
      className: "trade-distribution__bar",
      attrs: {
        "aria-hidden": "true",
        "data-result": state,
      },
      style: { width: `${width.toFixed(2)}%` },
    });
    list.append(node("li", {
      children: [
        node("time", {
          text: beijingTime(point.occurred_at),
          attrs: { datetime: point.occurred_at },
        }),
        node("span", { className: "trade-distribution__track", children: [bar] }),
        node("strong", { text: money(value), attrs: { "data-result": state } }),
      ],
    }));
  });
  return node("section", {
    className: "trade-distribution",
    attrs: { "aria-labelledby": "distribution-heading" },
    children: [
      sectionHeading("单笔盈亏分布", "每条仅代表费用完整的真实已执行结果", { id: "distribution-heading" }),
      list,
    ],
  });
}

function actualPerformance(data) {
  const equity = data.equity_points || [];
  const actual = data.actual_points || [];
  const drawdown = maximumDrawdown(equity);
  const asOf = equity.length ? `截至 ${beijingTime(equity[equity.length - 1].occurred_at)}` : "没有账户快照";
  const realized = data.actual_realized_pnl?.value;
  const wins = actual.filter((point) => Number(point.realized_pnl) > 0).length;
  const losses = actual.filter((point) => Number(point.realized_pnl) < 0).length;
  const flat = actual.length - wins - losses;
  return node("section", {
    className: "performance-ledger section-block",
    attrs: { "aria-labelledby": "actual-performance-heading" },
    children: [
      sectionHeading("账户真实结果", "仅统计有完整成交与费用证据的现金账本", { id: "actual-performance-heading" }),
      node("div", {
        className: "metric-grid ledger-rule",
        children: [
          metric("账户权益", money(latestEquity(equity)), asOf, equity.length ? "fresh" : "unavailable"),
          metric("已实现盈亏", money(realized), "仅 execution_status = executed", realized === null || realized === undefined ? "unavailable" : "fresh"),
          metric("未实现盈亏", "—", "没有单独且完整的成本基础，保持不可用", "unavailable"),
          metric("最大回撤", drawdown === null ? "—" : percentage(drawdown), "按账户权益高水位计算", drawdown === null ? "unavailable" : "fresh"),
        ],
      }),
      node("div", {
        className: "metric-grid metric-grid--five",
        children: [
          metric("已执行笔数", String(data.actual_executed_count ?? actual.length), "真实执行且费用完整"),
          metric("胜率", percentage(actualWinRate(actual)), `${wins} 胜 / ${losses} 负 / ${flat} 持平`),
          metric("平均盈利", money(averagePnl(actual, "win")), "仅盈利的已执行交易"),
          metric("平均亏损", money(averagePnl(actual, "loss")), "仅亏损的已执行交易"),
          metric("手续费不完整", String(data.fee_incomplete_count ?? "—"), "排除在真实盈亏之外", data.fee_incomplete_count ? "stop" : "ready"),
        ],
      }),
      node("div", {
        className: "chart-grid",
        children: [
          lineChart(equity, { label: "账户权益曲线", valueKey: "equity", valueLabel: "权益" }),
          lineChart(cumulativeActualPoints(actual), {
            label: "累计已实现盈亏",
            valueKey: "cumulative",
            valueLabel: "累计已实现盈亏",
          }),
        ],
      }),
      tradeDistribution(actual),
      node("p", {
        className: "ledger-note",
        text: `交易分布：盈利 ${wins} · 亏损 ${losses} · 持平 ${flat}。手续费不完整记录不会进入已实现盈亏、胜率或平均盈亏。`,
      }),
    ],
  });
}

function readableGroupValue(value) {
  if (value === null || value === undefined || value === "" || value === "unknown") return "未知";
  return modeCopy[value] || value;
}

function groupActualResult(group) {
  const count = Number(group.actual_executed_count);
  if (!Number.isFinite(count)) return "— / —";
  const pnl = count > 0 ? money(group.actual_realized_pnl) : "—";
  return `${count} / ${pnl}`;
}

function decisionPerformance(groups) {
  const valuesFor = (key) => groups.map((group) => Number(group[key]));
  const exactSum = (key) => {
    const values = valuesFor(key);
    return values.every(Number.isFinite)
      ? values.reduce((total, value) => total + value, 0)
      : null;
  };
  const sampleCount = exactSum("sample_count");
  const hitCount = exactSum("hit_count");
  const decisionReturn = exactSum("decision_return");
  const smallSample = groups.some((group) => group.sample_label === "<30 observation only");
  const rows = groups.map((group) => ({
    version: `${readableGroupValue(group.strategy_key)} / ${readableGroupValue(group.strategy_version)}`,
    lifecycle: readableGroupValue(group.creation_lifecycle),
    mode: readableGroupValue(group.mode),
    phase: readableGroupValue(group.phase),
    league: leagueLabel(readableGroupValue(group.league)),
    coverage: group.coverage === "single" ? "单结果" : group.coverage === "double" ? "双结果" : "未知",
    sample: {
      "<30 observation only": `${group.sample_count}（<30，仅观察）`,
      "30-100 preliminary": `${group.sample_count}（初步）`,
      ">100 parameter review allowed": `${group.sample_count}（可评审参数）`,
    }[group.sample_label] || "未知",
    hitRate: percentage(group.hit_rate),
    decisionReturn: Number.isFinite(Number(group.decision_return)) ? Number(group.decision_return).toFixed(3) : "—",
    actual: groupActualResult(group),
    feeIncomplete: group.fee_incomplete_count === null || group.fee_incomplete_count === undefined
      ? "—"
      : String(group.fee_incomplete_count),
    extrapolation: group.annualized_return === null || group.annualized_return === undefined
      ? "不提供"
      : percentage(group.annualized_return),
  }));
  const columns = [
    { key: "version", label: "策略 / 版本" },
    { key: "lifecycle", label: "创建状态" },
    { key: "mode", label: "模式" },
    { key: "phase", label: "阶段" },
    { key: "league", label: "赛事" },
    { key: "coverage", label: "覆盖" },
    { key: "sample", label: "样本" },
    { key: "hitRate", label: "命中率" },
    { key: "decisionReturn", label: "每份累计回报" },
    { key: "actual", label: "真实执行 / 盈亏" },
    { key: "feeIncomplete", label: "费用不完整" },
    { key: "extrapolation", label: "年化 / 外推" },
  ];
  return node("section", {
    className: "performance-groups section-block",
    attrs: { "aria-labelledby": "decision-performance-heading" },
    children: [
      sectionHeading("策略决策评估", "非现金盈亏；用于验证选择规则，不等于账户收益", { id: "decision-performance-heading" }),
      node("div", {
        className: "metric-grid",
        children: [
          metric("决策样本", sampleCount === null ? "—" : String(sampleCount), smallSample ? "样本少于 30 场，仅观察" : "按实际版本与策略字段分组"),
          metric(
            "决策命中率",
            sampleCount && hitCount !== null ? percentage(hitCount / sampleCount) : "—",
            hitCount === null ? "命中数据不可用" : `${hitCount} 次命中`,
          ),
          metric(
            "非现金盈亏",
            sampleCount && decisionReturn !== null ? decisionReturn.toFixed(3) : "—",
            "每份合约决策回报累计",
          ),
          metric("年化 / 外推", "不提供", "小样本不年化、不推断未来收益"),
        ],
      }),
      groups.length
        ? dataTable(columns, rows, "策略版本、模式、赛事、阶段与覆盖表现")
        : emptyState("暂无策略评估", "保存并结算策略后，这里会显示非现金决策评估。", { code: "DECISION / EMPTY" }),
      node("p", {
        className: "ledger-note",
        text: "真实现金结果与决策评估不可相加。未知版本、阶段、赛事或覆盖会明确显示为“未知”，不会归零。",
      }),
    ],
  });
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
      "可在诊断页查看服务或 SQLite 诊断；本页不会尝试修复。",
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
    overviewWorkflows = data.workflows || [];
    const refresh = manualRefreshControl(() => renderOverview());
    // i551 比赛视角首页：页头（今日 N 场 + 下一场倒计时 + 系统状态灯）
    // → 比赛卡片列表 → 系统动态折叠条。原 matchTimeline/策略对比
    // 保留为卡片点击后的比赛详情入口；本页只读。
    const matches = data.upcoming_matches || [];
    const page = [
      node("div", {
        className: "command-toolbar",
        children: [
          node("p", { text: "本页只读；批准与交易在 Discord 频道进行。" }),
          refresh,
        ],
      }),
      matchdayHeader(matches, data.system_status),
      matchdayCards(matches),
      systemActivityPanel(data, workflow),
      accountStrip(data.account),
    ];
    app.replaceChildren(...page);
    for (const card of app.querySelectorAll("[data-match-card]")) {
      card.addEventListener("click", () => renderMatchDetail(card.dataset.matchCard));
    }
    scheduleRefresh(renderOverview, 30_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "本地数据暂时不可用",
      "在诊断页查看服务或 SQLite 诊断；本页不会尝试修复。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

async function renderPerformance() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取资产与表现",
    "从本地只读账本加载真实账户结果与策略决策评估。",
    { code: "GET / PERFORMANCE" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api("/api/performance", activeRequest.signal);
    updateOperationsStrip(data);
    let paperData = null;
    if (paperTabState === "paper") {
      try {
        paperData = await fetchPaperData();
      } catch (error) {
        if (error.name === "AbortError") return;
        paperData = null;
      }
    }
    app.replaceChildren(
      node("div", {
        className: "command-toolbar",
        children: [node("p", { text: "只读复盘；现金账本与策略评估使用不同口径。" })],
      }),
      paperTabstrip(),
      paperTabState === "paper" && paperData
        ? renderPaperTab(paperData)
        : renderLiveTab(data),
    );
    scheduleRefresh(renderPerformance, 30_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "资产数据暂时不可用",
      "请稍后重试或检查本地账本；本页不会用 0 填补缺失结果。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

function healthDisplayState(row) {
  const status = row.status || "unknown";
  if (status === "ready" && row.freshness === "stale") return "review";
  if (status === "ready" && ["unknown", "unavailable"].includes(row.freshness)) {
    return "unknown";
  }
  return status;
}

function healthDisplayLabel(row) {
  const labels = {
    fresh: "最新",
    stale: "已过期",
    unknown: "新鲜度未知",
    unavailable: "新鲜度不可用",
  };
  return `${row.status || "unknown"} · ${labels[row.freshness] || "新鲜度未知"}`;
}

function healthMatrix(rows) {
  const matrix = node("div", { className: "health-matrix" });
  for (const row of rows) {
    const displayState = healthDisplayState(row);
    matrix.append(node("article", {
      className: "health-row",
      attrs: { "data-status": displayState },
      children: [
        node("div", {
          children: [
            node("p", { className: "health-row__label", text: row.label || row.key || "未知检查" }),
            node("p", { className: "health-row__detail", text: row.detail || "暂无持久化证据" }),
          ],
        }),
        node("div", {
          className: "health-row__state",
          children: [
            statusBadge(healthDisplayLabel(row), displayState),
            node("span", {
              className: "health-row__freshness",
              text: row.freshness === "stale" ? "已过期" : "",
              attrs: { "data-state": row.freshness || "unknown" },
            }),
            node("time", {
              text: beijingTime(row.observed_at),
              attrs: row.observed_at ? { datetime: row.observed_at } : {},
            }),
          ],
        }),
      ],
    }));
  }
  return node("section", {
    className: "health-section section-block",
    attrs: { "aria-labelledby": "health-heading" },
    children: [
      sectionHeading("系统健康矩阵", "仅显示 SQLite 中已有的检查证据", { id: "health-heading" }),
      rows.length
        ? matrix
        : emptyState("暂无健康证据", "运行只读日常流程后，这里会出现公共接口、认证读取和预检结果。", { code: "HEALTH / EMPTY" }),
    ],
  });
}

function automationHistory(runs) {
  const rows = runs.map((run) => ({
    id: run.id,
    kind: run.kind === "t2" ? "T-2 单次复核" : "六小时基础巡检",
    workflow: run.workflow_id,
    scheduled: beijingTime(run.scheduled_for),
    started: beijingTime(run.started_at),
    completed: beijingTime(run.completed_at),
    status: run.status,
    freshness: freshnessCopy[run.freshness] || run.freshness || "未知",
  }));
  const columns = [
    { key: "kind", label: "运行类型" },
    { key: "id", label: "运行 ID" },
    { key: "workflow", label: "工作流 ID" },
    { key: "scheduled", label: "计划时间（北京）" },
    { key: "started", label: "开始" },
    { key: "completed", label: "完成" },
    { key: "status", label: "状态" },
    { key: "freshness", label: "新鲜度" },
  ];
  return node("section", {
    className: "automation-history section-block",
    attrs: { "aria-labelledby": "automation-heading" },
    children: [
      sectionHeading("自动化运行史", "基础巡检与每场 T-2 单次复核分开记录", { id: "automation-heading" }),
      runs.length
        ? dataTable(columns, rows, "自动化运行历史")
        : emptyState("暂无自动化记录", "尚未生成基础巡检或 T-2 复核运行。", { code: "AUTOMATION / EMPTY" }),
    ],
  });
}

function evidenceCode(value) {
  const serialized = JSON.stringify(value ?? {}, null, 2);
  return node("pre", {
    className: "evidence-code",
    children: [node("code", { text: serialized })],
  });
}

function orderTimelinePanel(view) {
  if (!view) return null;
  const events = (view.events || []).map((event) => ({
    occurred_at: event.occurred_at,
    title: event.summary || event.kind,
    detail: event.kind,
  }));
  return node("section", {
    className: "order-timeline",
    attrs: { "aria-label": `订单 ${view.order_id} 的不可变时间线` },
    children: [
      node("p", {
        className: "incident-tape__meta",
        text: `本地订单 ${view.order_id} · 远端 ${view.remote_order_id || "未记录"} · ${view.status}`,
      }),
      timeline(events, `订单 ${view.order_id} 时间线`),
      ...(view.events || []).map((event) => node("details", {
        className: "event-evidence",
        children: [
          node("summary", { text: `${beijingTime(event.occurred_at)} · ${event.kind} 证据` }),
          evidenceCode(event.evidence),
        ],
      })),
    ],
  });
}

function reconciliationTable(rows, timelines = new Map()) {
  const values = rows.map((row) => ({
    local: String(row.local_order_id),
    remote: row.remote_order_id || "—",
    strategy: row.strategy_id,
    localStatus: row.local_status,
    remoteStatus: row.remote_status || "不可确认",
    fills: `${row.confirmed_fill_count} / ${row.confirmed_fill_size}`,
    updated: beijingTime(row.updated_at),
    state: row.state,
  }));
  const columns = [
    { key: "local", label: "本地订单" },
    { key: "remote", label: "远端订单" },
    { key: "strategy", label: "策略" },
    { key: "localStatus", label: "本地状态" },
    { key: "remoteStatus", label: "远端证据" },
    { key: "fills", label: "确认成交 笔 / 份" },
    { key: "updated", label: "最近更新（北京）" },
    { key: "state", label: "核对结论" },
  ];
  const panels = rows
    .map((row) => orderTimelinePanel(timelines.get(String(row.local_order_id))))
    .filter(Boolean);
  return node("section", {
    className: "reconciliation-table section-block",
    attrs: { "aria-labelledby": "reconciliation-heading" },
    children: [
      sectionHeading("订单与成交核对", "远端状态缺失时明确显示不可确认，不推断为已撤销或已成交", { id: "reconciliation-heading" }),
      rows.length
        ? dataTable(columns, values, "本地与远端订单成交核对")
        : emptyState("暂无订单记录", "当前账本没有可核对的订单。", { code: "RECONCILIATION / EMPTY" }),
      ...panels,
    ],
  });
}

function cashReconciliationTable(rows) {
  const values = rows.map((row) => ({
    condition: String(row.condition_id || "").slice(0, 10),
    token: String(row.token_id || "").slice(0, 10),
    project: row.project_shares,
    external: row.external_shares,
    remote: row.remote_shares,
    expected: row.expected_payout ?? "—",
    redeemed: row.observed_redemption,
    status: row.status,
    updated: beijingTime(row.captured_at),
  }));
  const columns = [
    { key: "condition", label: "Condition" },
    { key: "token", label: "Token" },
    { key: "project", label: "项目份额" },
    { key: "external", label: "平台直接份额" },
    { key: "remote", label: "当前持仓" },
    { key: "expected", label: "预期兑付" },
    { key: "redeemed", label: "已观测兑付" },
    { key: "status", label: "对账结论" },
    { key: "updated", label: "更新时间（北京）" },
  ];
  return node("section", {
    className: "reconciliation-table section-block",
    attrs: { "aria-labelledby": "cash-reconciliation-heading" },
    children: [
      sectionHeading("Token 现金对账", "按 condition 隔离机器人交易与平台直接交易；混合归属不会猜测", { id: "cash-reconciliation-heading" }),
      rows.length
        ? dataTable(columns, values, "Token 现金对账数据表")
        : emptyState("暂无 Token 对账记录", "完成账户同步和结算后，这里会显示预期兑付与实际赎回。", { code: "CASH RECONCILIATION / EMPTY" }),
    ],
  });
}

function incidentItem(item, timelines) {
  const orderId = item.scope_type === "order" ? String(item.scope_id || "") : "";
  const identifiers = [
    ["诊断 ID", item.id],
    ["范围", item.scope_type],
    ["范围 ID", item.scope_id],
    ["远端订单 ID", item.evidence?.remote_order_id],
    ["工作流 ID", item.evidence?.workflow_id],
    ["市场 ID", item.evidence?.market_id],
  ].filter(([, value]) => value !== null && value !== undefined && value !== "");
  return node("details", {
    className: "evidence-drawer incident-tape",
    attrs: {
      "data-severity": item.severity || "info",
      "data-status": item.status || "unknown",
    },
    children: [
      node("summary", {
        children: [
          node("span", { className: "incident-tape__code", text: item.code }),
          statusBadge(item.severity, item.severity),
          node("time", {
            text: beijingTime(item.last_seen_at),
            attrs: item.last_seen_at ? { datetime: item.last_seen_at } : {},
          }),
        ],
      }),
      node("div", {
        className: "evidence-grid",
        children: [
          node("div", {
            children: [
              node("p", { className: "command-label", text: "影响与建议" }),
              node("p", { text: item.recommendation || "暂无建议" }),
              node("p", {
                className: "incident-tape__approval",
                text: item.approval_required
                  ? "涉及远端操作时必须重新确认；请通过批准渠道处理"
                  : "无需在本页操作；请通过批准渠道处理",
              }),
              node("dl", {
                className: "identifier-list",
                children: identifiers.flatMap(([label, value]) => [
                  node("dt", { text: label }),
                  node("dd", { children: [node("code", { text: value })] }),
                ]),
              }),
            ],
          }),
          node("div", {
            children: [
              node("p", { className: "command-label", text: "当前证据（已净化）" }),
              evidenceCode(item.evidence),
            ],
          }),
        ],
      }),
      (item.events || []).length
        ? node("div", {
            className: "diagnostic-history",
            children: [
              node("p", { className: "command-label", text: "不可变诊断事件" }),
              timeline((item.events || []).map((event) => ({
                occurred_at: event.occurred_at,
                title: event.event_type,
                detail: `事件 ${event.id}`,
              })), `${item.code} 诊断历史`),
            ],
          })
        : null,
      orderId ? orderTimelinePanel(timelines.get(orderId)) : null,
    ],
  });
}

function diagnosticTable(items, timelines = new Map()) {
  return node("section", {
    className: "diagnostic-incidents section-block",
    attrs: { "aria-labelledby": "open-diagnostics-heading" },
    children: [
      sectionHeading("当前阻断与诊断", "展开查看净化证据；本页不提供任何远端操作控件", { id: "open-diagnostics-heading" }),
      items.length
        ? node("div", { className: "incident-list", children: items.map((item) => incidentItem(item, timelines)) })
        : emptyState("当前没有未解决诊断", "健康状态仍以最近证据与新鲜度为准。", { code: "DIAGNOSTICS / CLEAR" }),
    ],
  });
}

function resolvedHistory(items, timelines = new Map()) {
  return node("section", {
    className: "resolved-history section-block",
    attrs: { "aria-labelledby": "resolved-heading" },
    children: [
      sectionHeading("最近已解决", "保留原始事件与解决时间，不删除历史证据", { id: "resolved-heading" }),
      items.length
        ? node("div", { className: "incident-list", children: items.map((item) => incidentItem(item, timelines)) })
        : emptyState("暂无已解决记录", "解决后的诊断会保留在不可变历史中。", { code: "RESOLVED / EMPTY" }),
    ],
  });
}

function externalActivity(activity) {
  const count = Number(activity?.count ?? 0);
  const recent = Array.isArray(activity?.recent) ? activity.recent : [];
  const children = [
    sectionHeading(
      "平台直接交易",
      count
        ? `共 ${count} 笔未由本系统提交的外部成交`
        : "未由本系统提交的平台交易",
      { id: "external-heading" },
    ),
  ];
  if (!count) {
    children.push(node("p", {
      className: "strategy-disclaimer",
      text: "暂无外部成交。在 Polymarket 平台直接下单后，下次同步会在此处只读记录，不计入策略盈亏。",
    }));
  } else {
    children.push(dataTable(
      [
        { label: "时间", key: "time" },
        { label: "方向", key: "side" },
        { label: "价格", key: "price" },
        { label: "数量", key: "size" },
        { label: "手续费", key: "fee" },
        { label: "成交号", key: "trade" },
      ],
      recent.map((trade) => ({
        time: beijingTime(trade.matched_at),
        side: trade.side,
        price: trade.price,
        size: trade.size,
        fee: trade.fee_amount === null || trade.fee_amount === undefined ? "—" : trade.fee_amount,
        trade: String(trade.remote_trade_id || "").slice(0, 8),
      })),
      "外部成交数据表",
    ));
  }
  return node("section", {
    className: "external-activity section-block",
    attrs: { "aria-labelledby": "external-heading" },
    children,
  });
}

async function renderDiagnostics() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取诊断与恢复状态",
    "从本地只读账本加载健康、自动化、核对与不可变事件。",
    { code: "GET / DIAGNOSTICS" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api("/api/diagnostics", activeRequest.signal);
    const orderIds = [...new Set([
      ...(data.reconciliation || []).map((row) => String(row.local_order_id)),
      ...(data.open_items || [])
        .filter((item) => item.scope_type === "order")
        .map((item) => String(item.scope_id)),
      ...(data.recently_resolved || [])
        .filter((item) => item.scope_type === "order")
        .map((item) => String(item.scope_id)),
    ].filter((value) => /^[1-9][0-9]*$/.test(value)))];
    const timelinePairs = await Promise.all(orderIds.map(async (orderId) => {
      try {
        return [orderId, await api(`/api/orders/${encodeURIComponent(orderId)}/timeline`, activeRequest.signal)];
      } catch (error) {
        if (error.name === "AbortError") throw error;
        return [orderId, null];
      }
    }));
    const timelines = new Map(timelinePairs);
    updateOperationsStrip(data);
    app.replaceChildren(
      node("div", {
        className: "command-toolbar",
        children: [node("p", { text: "只读证据台 · 所有远端操作均通过批准渠道处理" })],
      }),
      healthMatrix(data.health || []),
      automationHistory(data.automation_runs || []),
      cashReconciliationTable(data.cash_reconciliation || []),
      reconciliationTable(data.reconciliation || [], timelines),
      diagnosticTable(data.open_items || [], timelines),
      resolvedHistory(data.recently_resolved || [], timelines),
      externalActivity(data.external_activity),
    );
    scheduleRefresh(renderDiagnostics, 30_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "诊断数据暂时不可用",
      "请通过批准渠道处理；本页不会执行任何远端写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}


// ---- P3 module 4: 实验与评测 ----

function experimentStatusBadge(status) {
  if (status === "retired") return statusBadge("已退役", "review");
  if (status && status.startsWith("active")) return statusBadge(status, "ready");
  return statusBadge(status || "未知", "unknown");
}

function experimentsTable(experiments) {
  const columns = [
    { label: "实验", key: "experiment_id" },
    { label: "状态", key: "status" },
    { label: "创建", key: "created_at" },
    { label: "关闭", key: "closed_at" },
    { label: "版本", key: "versions" },
    { label: "参数 diff", key: "parameter_diff" },
    { label: "摘要", key: "summary" },
    { label: "结论", key: "conclusion" },
  ];
  const rows = (experiments || []).map((experiment) => ({
    experiment_id: experiment.experiment_id,
    status: experimentStatusBadge(experiment.status),
    created_at: beijingTime(experiment.created_at),
    closed_at: beijingTime(experiment.closed_at),
    versions: (experiment.base_version || "—") + " → " + (experiment.shadow_version || "—"),
    parameter_diff: Object.entries(experiment.parameter_diff || {})
      .map(([key, diff]) => key + ": " + diff.from + "→" + diff.to)
      .join("；") || "—",
    summary: experiment.summary,
    conclusion: experiment.conclusion || "—",
  }));
  return dataTable(columns, rows, "实验生命周期表");
}

function evalCards(reports) {
  return (reports || []).map((report) => {
    // P2 fix: trajectory reports have no per-case 'cases' array (its schema
    // is trace_count/supported_count/unsupported_count), so render those
    // fields directly instead of a misleading "0 cases · 0 失败" card.
    const isTrajectory = report.trace_count != null && report.case_count === 0;
    const subline = isTrajectory
      ? report.trace_count + " traces · " + report.supported_count + " supported · " + report.unsupported_count + " unsupported"
      : report.case_count + " cases · " + report.failed_case_count + " 失败";
    return metric(
      report.report_id,
      isTrajectory ? (report.supported_count + "/" + report.trace_count) : (report.pass_rate == null ? "—" : ((report.pass_rate * 100).toFixed(0) + "%")),
      subline,
      report.passed === true ? "ready" : report.passed === false ? "blocked" : "review",
    );
  });
}

function failedCasesTable(cases) {
  const columns = [
    { label: "用例", key: "case_id" },
    { label: "类别", key: "category" },
    { label: "失败原因", key: "reason" },
  ];
  const rows = (cases || []).map((item) => ({
    case_id: item.case_id,
    category: item.category || "—",
    reason: item.reason || "—",
  }));
  return dataTable(columns, rows, "production-latest 失败用例明细");
}

async function renderEvolution() {
  app.setAttribute("aria-busy", "true");
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const [experimentsData, evalData] = await Promise.all([
      api("/api/experiments", activeRequest.signal),
      api("/api/eval", activeRequest.signal),
    ]);
    const sections = [];
    sections.push(
      sectionHeading("实验生命周期", "共 " + experimentsData.experiments.length + " 个实验 · 只读聚合 data/evolution"),
      experimentsTable(experimentsData.experiments),
    );
    if (experimentsData.proposals && experimentsData.proposals.length) {
      sections.push(
        sectionHeading("进化提案", experimentsData.proposals.length + " 条 proposals"),
        dataTable(
          [
            { label: "提案", key: "proposal_id" },
            { label: "创建", key: "created_at" },
            { label: "状态", key: "status" },
            { label: "标题", key: "title" },
          ],
          experimentsData.proposals.map((proposal) => ({
            proposal_id: proposal.proposal_id,
            created_at: beijingTime(proposal.created_at),
            status: proposal.status || "—",
            title: proposal.title || "—",
          })),
          "进化提案列表",
        ),
      );
    }
    sections.push(
      sectionHeading("评测报告", "data/eval-reports 各版本 pass_rate 与用例规模"),
      node("div", { className: "metric-grid", children: evalCards(evalData.reports) }),
    );
    if (evalData.production_failed_cases && evalData.production_failed_cases.length) {
      sections.push(
        sectionHeading("production-latest 失败用例", evalData.production_failed_cases.length + " 个未通过用例"),
        failedCasesTable(evalData.production_failed_cases),
      );
    } else {
      sections.push(node("p", { className: "ledger-note", text: "production-latest 无失败用例（或报告缺失）。" }));
    }
    app.replaceChildren(
      node("div", { className: "page-stack", children: sections }),
    );
    scheduleRefresh(renderEvolution, 60_000);
    // i556-eval: experiment rows clickable
    {
      for (const t of app.querySelectorAll("table")) {
        if ((t.querySelector("caption") || {}).textContent !== "实验生命周期表") continue;
        const trs = [...t.querySelectorAll("tbody tr")];
        const exps = experimentsData.experiments || [];
        trs.forEach((tr, i) => {
          const exp = exps[i];
          if (!exp) return;
          tr.classList.add("row-link");
          tr.addEventListener("click", (event) => {
            if (event.target.closest("button, a, select")) return;
            window.location.hash = "#/experiment/" + encodeURIComponent(exp.experiment_id);
          });
        });
      }
    }
    // i556-eval: eval report cards clickable
    for (const card of app.querySelectorAll(".metric")) {
      const label = (card.querySelector("h3.metric__label") || {textContent: ""}).textContent;
      const rid = (evalData.reports || []).find((r) => String(r.report_id) === (label || "").trim());
      if (!rid) continue;
      card.classList.add("row-link");
      card.addEventListener("click", () => {
        window.location.hash = "#/eval-report/" + encodeURIComponent(rid.report_id);
      });
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    window.__evolutionDebug = error.name + ": " + error.message;
    app.replaceChildren(emptyState(
      "实验与评测数据暂时不可用",
      "本页仅读取 data/evolution 与 data/eval-reports，不执行任何写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

// ---- P3 module 5: 经验沉淀 ----

function lessonLamp(lesson) {
  if (lesson.expired) return statusBadge("已过期", "blocked");
  if (lesson.last_validation_gate === "SUPPORTED") return statusBadge("已验证", "ready");
  if (lesson.last_validation_gate === "REJECTED") return statusBadge("被否决", "blocked");
  if (lesson.last_validation_gate === "INCONCLUSIVE") return statusBadge("无结论", "review");
  return statusBadge("未验证", "unknown");
}

function lessonsTable(lessons) {
  const columns = [
    { label: "ID", key: "lesson_id" },
    { label: "状态灯", key: "lamp" },
    { label: "陈述", key: "statement" },
    { label: "指标", key: "metric" },
    { label: "方向", key: "direction" },
    { label: "种群", key: "population" },
    { label: "新鲜度", key: "freshness" },
    { label: "创建", key: "created_at" },
  ];
  const rows = (lessons || []).map((lesson) => {
    const hypothesis = lesson.hypothesis || {};
    return {
      lesson_id: lesson.lesson_id,
      lamp: lessonLamp(lesson),
      statement: lesson.statement,
      metric: (hypothesis.metric || "—") + "（n≥" + (hypothesis.n_min ?? "—") + "，效应≥" + (hypothesis.min_effect ?? "—") + "）",
      direction: hypothesis.direction || "—",
      population: hypothesis.population_league
        || (hypothesis.probability_bucket ? ("p∈[" + hypothesis.probability_bucket.join(", ") + "]") : "—"),
      freshness: lesson.freshness_status || "—",
      created_at: beijingTime(lesson.created_at),
    };
  });
  return dataTable(columns, rows, "lesson 注册表");
}

function lessonDetailRow(lesson) {
  // 展开行：完整假设参数 + 验证状态（列内联详情，i603-lessons）
  const hypothesis = lesson.hypothesis || {};
  const lines = [
    "fingerprint: " + (lesson.fingerprint || "—"),
    "指标: " + (hypothesis.metric || "—") + " 方向: " + (hypothesis.direction || "—") + " n_min: " + (hypothesis.n_min ?? "—") + " min_effect: " + (hypothesis.min_effect ?? "—"),
    "种群: " + (hypothesis.population_league || (hypothesis.probability_bucket ? "p∈[" + hypothesis.probability_bucket.join(", ") + "]" : "—")),
    "复验周期: 每 " + (hypothesis.revalidate_every_days ?? "—") + " 天 · 下次重试: " + beijingTime(lesson.next_retry_at),
    "最近验证: " + (lesson.last_validation_gate || "—") + " @ " + beijingTime(lesson.last_validation_at) + "（无结论连击 " + (lesson.inconclusive_attempt_streak ?? "—") + "）",
    "可作进化证据: " + (lesson.usable_as_evolution_evidence == null ? "—" : lesson.usable_as_evolution_evidence ? "是" : "否"),
  ];
  return node("tr", { className: "lesson-detail-row", attrs: { hidden: "" }, children: [
    node("td", { attrs: { colspan: "8" }, children: [
      node("pre", { className: "ledger-note", text: lines.join("\n") }),
    ] }),
  ] });
}

function lessonEventsTable(events) {
  const table = dataTable(
    [
      { label: 'ID', key: 'eid' },
      { label: '类型', key: 'etype' },
      { label: 'lesson', key: 'lid' },
      { label: '时间', key: 'at' },
      { label: '证据', key: 'payload' },
    ],
    (events || []).map((e) => ({
      eid: String(e.event_id ?? '-'),
      etype: e.event_type || '-',
      lid: e.lesson_id || '-',
      at: e.at ? beijingTime(e.at) : '-',
      payload: (function () {
        try { return JSON.stringify(e.payload).slice(0, 120); } catch (err) { return '-'; }
      })(),
    })),
    'lesson 事件流表',
  );
  // i603-lessons: 事件行点击原地展开完整 payload（JSON 全文）
  const rows = (events || []);
  const trs = [...table.querySelectorAll("tbody tr")];
  trs.forEach((tr, i) => {
    const ev = rows[i];
    if (!ev) return;
    tr.classList.add("row-link");
    tr.setAttribute("tabindex", "0");
    const detail = node("tr", { className: "lesson-detail-row", attrs: { hidden: "" }, children: [
      node("td", { attrs: { colspan: "5" }, children: [
        node("pre", { className: "ledger-note", text: (function () {
          try { return JSON.stringify(ev.payload, null, 2); } catch (err) { return "—"; }
        })() }),
      ] }),
    ] });
    tr.after(detail);
    const toggle = () => { detail.hidden = !detail.hidden; };
    tr.addEventListener("click", toggle);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  });
  return table;
}

function lineageTable(lineage) {
  return dataTable(
    [
      { label: '提案', key: 'pid' },
      { label: '类型', key: 'rtype' },
      { label: '关联 lesson', key: 'refs' },
      { label: '时间', key: 'at' },
    ],
    (lineage || []).map((l) => ({
      pid: l.proposal_id || '-',
      rtype: l.record_type || '-',
      refs: (l.lesson_refs || []).map((r) => (r && typeof r === "object") ? ((r.lesson_id || "?") + (r.citation_kind ? "（" + r.citation_kind + "）" : "")) : String(r)).join(', ') || '-',
      at: l.at ? beijingTime(l.at) : '-',
    })),
    '进化血缘表',
  );
}
function snapshotCard(snapshot, source, note) {
  const entries = Object.entries(snapshot || {});
  if (!entries.length) {
    return node("p", { className: "ledger-note", text: "参数快照不可用：" + note });
  }
  return node("article", {
    className: "section-block",
    children: [
      sectionHeading("策略参数快照", "来源：" + source + " · " + note),
      dataTable(
        [
          { label: "参数", key: "name" },
          { label: "当前值", key: "value" },
        ],
        entries.map(([name, value]) => ({ name, value })),
        "config.toml 参数快照",
      ),
    ],
  });
}

async function renderLessons() {
  app.setAttribute("aria-busy", "true");
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const [data, eventData] = await Promise.all([
      api("/api/lessons", activeRequest.signal),
      api("/api/lesson-events", activeRequest.signal).catch(() => null),
    ]);
    app.replaceChildren(
      node("div", {
        className: "page-stack",
        children: [
          sectionHeading(
            "lesson 注册表",
            "共 " + data.total + " 条 · 事件流 " + data.event_count + " 条 · 验证批次 " + data.validations.length + " 个",
          ),
          lessonsTable(data.lessons),
          sectionHeading("事件流（lesson 轨迹）", (eventData && eventData.events || []).length + " 条 · 按时间倒序（含验证证据）"),
          lessonEventsTable((eventData && eventData.events) || []),
          sectionHeading("进化血缘", (eventData && eventData.lineage || []).length + " 条提案↔lesson 关联"),
          lineageTable((eventData && eventData.lineage) || []),
          snapshotCard(data.parameter_snapshot, data.snapshot_source, data.snapshot_note),
        ],
      }),
    );
    scheduleRefresh(renderLessons, 60_000);
    // i603-lessons: lesson 行点击原地展开/收起详情行（不再跳下方块）
    {
      const t = [...app.querySelectorAll("table")].find((x) => (x.querySelector("caption") || {}).textContent === "lesson 注册表");
      if (t) {
        const trs = [...t.querySelectorAll("tbody tr")].filter((x) => !x.classList.contains("lesson-detail-row"));
        const lessons = data.lessons || [];
        trs.forEach((tr, i) => {
          const lesson = lessons[i];
          if (!lesson) return;
          tr.classList.add("row-link");
          tr.setAttribute("tabindex", "0");
          const detail = lessonDetailRow(lesson);
          tr.after(detail);
          const toggle = () => { detail.hidden = !detail.hidden; };
          tr.addEventListener("click", toggle);
          tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
        });
      }
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    app.replaceChildren(emptyState(
      "经验沉淀数据暂时不可用",
      "本页仅读取 data/lesson-registry 与 config.toml，不执行任何写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}


// ── i551 模拟盘 Tab：策略对比表 + 三 gate 卡 + 双口径曲线 ─────────────
let paperSelected = null; // 当前选中的策略（null = 第一条）

function ratioText(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${(numeric * 100).toFixed(1)}%` : "—";
}

function decimalText(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric.toFixed(2) : "—";
}

function paperVersionBadge(strategy) {
  return statusBadge(
    `${strategy.strategy_key === "unknown" ? "未知" : strategyLabel(strategy.strategy_key)} v${strategy.strategy_version} · ${strategy.mode} · ${strategy.phase}`,
    "live",
  );
}

const paperGateExplain = {
  brier: "研究概率的 Brier 分数要显著跑赢市场隐含概率——证明判断比市场准",
  hit_vs_favorite: "扣费后 ROI 为正且跑赢「无脑买热门」基准——证明赚的是判断的钱",
  calibration: "说 60% 把握的事实际发生率要接近 60%（偏差<5pp）——证明概率输出可信",
};

function paperGateCard(gate) {
  const children = [
    node("h3", { text: gate.label }),
    node("p", { className: "paper-gate__explain", text: paperGateExplain[gate.gate_id] || "" }),
  ];
  if (gate.available) {
    children.push(
      node("p", {
        className: "paper-gate__value",
        text: `我方 ${ratioText(gate.value)} vs 基准 ${ratioText(gate.reference)}`,
      }),
      node("p", { className: "paper-gate__note", text: gate.note }),
    );
  } else {
    children.push(
      node("p", { className: "paper-gate__value paper-gate__value--na", text: "数据不足" }),
      node("p", { className: "paper-gate__note", text: gate.note }),
    );
  }
  return node("article", {
    className: "paper-gate",
    attrs: { "data-gate": gate.gate_id, "data-available": gate.available ? "true" : "false" },
    children,
  });
}

function paperGatesSection(gates) {
  return node("section", {
    className: "paper-gates section-block",
    attrs: { "aria-labelledby": "paper-gates-heading" },
    children: [
      sectionHeading("KPI 三 gate 对照", "Brier vs 市场隐含 · 扣费 ROI vs 热门基准 · 校准偏差（缺数据如实标注）", { id: "paper-gates-heading" }),
      node("div", {
        className: "paper-gate-grid",
        children: gates.map(paperGateCard),
      }),
    ],
  });
}

function paperStrategyTable(strategies) {
  const rows = strategies.map((strategy) => ({
    version: paperVersionBadge(strategy),
    sample: String(strategy.sample_count),
    hitRate: ratioText(strategy.hit_rate),
    decisionRoi: ratioText(strategy.decision_roi),
    settledPnl: decimalText(strategy.settled_pnl),
    capitalRoi: ratioText(strategy.capital_roi),
  }));
  const columns = [
    { key: "version", label: "策略 / 版本" },
    { key: "sample", label: "样本数" },
    { key: "hitRate", label: "命中率" },
    { key: "decisionRoi", label: "累计决策收益率（名义投入口径）" },
    { key: "settledPnl", label: "累计已结算 PnL（USD）" },
    { key: "capitalRoi", label: "资金收益率（PnL / 期初资金）" },
  ];
  return node("section", {
    className: "paper-strategies section-block",
    attrs: { "aria-labelledby": "paper-strategies-heading" },
    children: [
      sectionHeading("策略对比", "每个策略/实验一行 —— SCOPE_PAPER canonical 口径（#92/#296 去重）", { id: "paper-strategies-heading" }),
      strategies.length
        ? dataTable(columns, rows, "模拟盘策略对比：版本、样本、命中率与双口径收益")
        : emptyState("暂无模拟盘数据", "保存并结算 paper_settled 策略后，这里会显示策略对比。", { code: "PAPER / EMPTY" }),
    ],
  });
}

// 多条折线 SVG 图（纯前端、无依赖）。series: { label, values, axis }
function paperLineChart(seriesList, { title, note }) {
  const series = seriesList.filter((item) => item.values.length);
  if (!series.length) return emptyState(`${title}暂无数据`, "模拟盘账本没有可绘制的观测值。", { code: "PAPER / EMPTY" });
  const height = 220;
  const width = 720;
  const allValues = series.flatMap((item) => item.values);
  const minimum = Math.min(...allValues);
  const maximum = Math.max(...allValues);
  const range = maximum - minimum || 1;
  const maxPoints = Math.max(...series.map((item) => item.values.length));
  // 时间轴对齐：全序列共享时间窗，按 resolved_at 映射 x（而非各序列按索引拉伸）
  const allTimes = series.flatMap((item) => (item.times || []).map((t) => new Date(t).getTime()).filter(Number.isFinite));
  const minT = allTimes.length ? Math.min(...allTimes) : null;
  const maxT = allTimes.length ? Math.max(...allTimes) : null;
  const timeSpan = maxT !== null && maxT - minT > 0 ? maxT - minT : null;
  const xForIndex = (item, index) => {
    if (timeSpan !== null && item.times && item.times[index]) {
      const t = new Date(item.times[index]).getTime();
      if (Number.isFinite(t)) return 42 + ((t - minT) / timeSpan) * 660;
    }
    return 42 + (maxPoints === 1 ? 0 : (660 * index) / (maxPoints - 1));
  };
  const svg = svgElement("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title });
  svg.classList.add("chart-plot", "paper-chart-plot");
  svg.append(
    svgElement("line", { x1: 42, y1: 188, x2: 702, y2: 188, class: "chart-axis" }),
    svgElement("line", { x1: 42, y1: 18, x2: 42, y2: 188, class: "chart-axis" }),
  );
  const maximumLabel = svgElement("text", { x: 42, y: 13, class: "chart-axis-label" });
  maximumLabel.textContent = maximum.toFixed(2);
  const minimumLabel = svgElement("text", { x: 42, y: 211, class: "chart-axis-label" });
  minimumLabel.textContent = minimum.toFixed(2);
  // x 轴首末时间标注（横轴时间）
  const firstTime = minT !== null ? new Date(minT).toISOString() : series[0].times?.[0];
  const lastTime = maxT !== null ? new Date(maxT).toISOString() : series[0].times?.[series[0].times.length - 1];
  svg.append(maximumLabel, minimumLabel);
  if (firstTime) {
    const startLabel = svgElement("text", { x: 52, y: 205, class: "chart-axis-label" });
    startLabel.textContent = beijingTime(firstTime).slice(0, 10);
    const endLabel = svgElement("text", { x: 640, y: 205, class: "chart-axis-label" });
    endLabel.textContent = lastTime ? beijingTime(lastTime).slice(0, 10) : "";
    svg.append(startLabel, endLabel);
  }
  series.forEach((item, seriesIndex) => {
    const points = item.values.map((value, index) => {
      const x = xForIndex(item, index);
      const y = 188 - ((value - minimum) / range) * 150;
      return { x, y };
    });
    const d = points.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");
    const path = svgElement("path", {
      d,
      class: "chart-line paper-chart-line",
      "data-series": item.kind || "strategy",
      fill: "none",
      "vector-effect": "non-scaling-stroke",
    });
    if (item.kind === "baseline") path.classList.add("paper-chart-line--baseline");
    if (seriesIndex > 0) path.classList.add(`paper-chart-line--alt${seriesIndex}`);
    svg.append(path);
  });
  const legend = node("ul", {
    className: "paper-chart-legend",
    attrs: { "aria-label": "图例" },
    children: series.map((item) => node("li", {
      children: [
        node("span", {
          className: "paper-chart-legend__swatch",
          attrs: {
            "aria-hidden": "true",
            "data-series": item.kind || "strategy",
            "data-alt": item.kind === "strategy" && seriesList.indexOf(item) > 0 ? String(seriesList.indexOf(item)) : null,
          },
        }),
        node("span", { text: item.label }),
      ],
    })),
  });
  return node("figure", {
    className: "chart-panel paper-chart-panel",
    children: [
      node("figcaption", {
        children: [
          node("strong", { text: title }),
          node("span", { text: note }),
        ],
      }),
      svg,
      legend,
    ],
  });
}

// 策略存活区间条：共享时间轴上每策略一条起止横线，短命实验一眼读出存活期
function paperLifespanStrip(strategies, baselinePoints) {
  const allTimes = [];
  strategies.forEach((s) => (s.points || []).forEach((p) => allTimes.push(new Date(p.resolved_at).getTime())));
  (baselinePoints || []).forEach((p) => allTimes.push(new Date(p.resolved_at).getTime()));
  if (!allTimes.length) return null;
  const minT = Math.min(...allTimes);
  const maxT = Math.max(...allTimes);
  const span = maxT - minT || 1;
  const rows = strategies.map((s) => {
    const pts = s.points || [];
    if (!pts.length) return null;
    const first = new Date(pts[0].resolved_at).getTime();
    const last = new Date(pts[pts.length - 1].resolved_at).getTime();
    const left = ((first - minT) / span) * 100;
    const width = Math.max(((last - first) / span) * 100, 1.5);
    return node("div", {
      className: "paper-lifespan-row",
      children: [
        node("span", { className: "paper-lifespan-label", text: strategyLabel(s.strategy_key) + " v" + s.strategy_version }),
        node("div", {
          className: "paper-lifespan-track",
          children: (() => {
            const bar = node("div", { className: "paper-lifespan-bar" });
            bar.style.setProperty("left", left.toFixed(1) + "%");
            bar.style.setProperty("width", width.toFixed(1) + "%");
            return [bar];
          })(),
        }),
        node("span", { className: "paper-lifespan-dates", text: pts[0].resolved_at.slice(0, 10) + " ~ " + pts[pts.length - 1].resolved_at.slice(0, 10) }),
      ],
    });
  }).filter(Boolean);
  if (!rows.length) return null;
  return node("div", { className: "paper-lifespan", children: [
    node("p", { className: "paper-lifespan-title", text: "策略存活区间（横轴为全量时间窗，非系统上线日对齐）" }),
    ...rows,
  ] });
}

function paperCurvesSection(strategies, baselinePoints, baselineNote) {
  const strategy = paperSelected && strategies.some((s) => s.strategy_key === paperSelected.strategy_key && s.strategy_version === paperSelected.strategy_version && s.phase === paperSelected.phase)
    ? paperSelected
    : strategies[0] || null;
  paperSelected = strategy;
  // 策略切换 chips（filter-chip 样式）
  const chips = node("div", {
    className: "paper-strategy-chips",
    attrs: { role: "tablist", "aria-label": "策略切换" },
    children: strategies.map((s) => {
      const chip = node("button", {
        className: "strategy-chip paper-strategy-chip",
        text: `${strategyLabel(s.strategy_key)} v${s.strategy_version} · ${s.phase}`,
        attrs: {
          type: "button",
          role: "tab",
          "aria-selected": strategy && s === strategy ? "true" : "false",
        },
      });
      chip.addEventListener("click", () => {
        paperSelected = s;
        renderPerformancePaper();
      });
      return chip;
    }),
  });
  if (!strategy) {
    return node("section", {
      className: "paper-curves section-block",
      attrs: { "aria-labelledby": "paper-curves-heading" },
      children: [
        sectionHeading("双口径收益率曲线", "决策收益率（名义投入口径）与资金收益率（已结算 PnL USD）", { id: "paper-curves-heading" }),
        emptyState("暂无策略曲线", "保存并结算 paper_settled 策略后，这里会显示双口径曲线。", { code: "PAPER / EMPTY" }),
      ],
    });
  }
  const times = strategy.points.map((p) => p.resolved_at);
  const decisionSeries = {
    label: "决策收益率（累计决策收益 / 名义投入）",
    values: strategy.points.map((p) => Number(p.decision_roi)),
    times,
    kind: "decision",
  };
  const pnlSeries = {
    label: "资金收益率（累计已结算 PnL USD）",
    values: strategy.points.map((p) => Number(p.realized_pnl)),
    times,
    kind: "pnl",
  };
  const baselineSeries = baselinePoints.length
    ? [{
        label: "市场热门基准（累计命中率）",
        values: baselinePoints.map((p) => Number(p.decision_roi)),
        times: baselinePoints.map((p) => p.resolved_at),
        kind: "baseline",
      }]
    : [];
  return node("section", {
    className: "paper-curves section-block",
    attrs: { "aria-labelledby": "paper-curves-heading" },
    children: [
      sectionHeading("双口径收益率曲线", `口径 A：决策收益率 = 累计决策收益（decision_return_per_share 累计）/ 累计名义投入；口径 B：资金收益率 = 累计已结算 PnL（USD）。对照：市场热门基准。`, { id: "paper-curves-heading" }),
      chips,
      node("h3", {
        className: "paper-chart-title",
        text: `${strategyLabelFull(strategy.strategy_key)} v${strategy.strategy_version} · ${strategy.mode} · ${strategy.phase}`,
      }),
      node("div", {
        className: "chart-grid",
        children: [
          paperLineChart([decisionSeries, ...baselineSeries], {
            title: "决策收益率曲线（名义投入口径）",
            note: `口径 A：累计决策收益 / 名义投入；${strategy.points.length} 个观测`,
          }),
          paperLineChart([pnlSeries], {
            title: "资金收益率曲线（已结算 PnL USD）",
            note: `口径 B：累计已结算 PnL（USD）；${strategy.points.filter((p) => Number(p.realized_pnl) !== 0).length || strategy.points.length} 个观测`,
          }),
        ],
      }),
      paperLifespanStrip(strategies, baselinePoints),
      baselineNote ? node("p", { className: "ledger-note", text: baselineNote }) : null,
    ].filter(Boolean),
  });
}

function renderPaperTab(data) {
  return node("div", {
    className: "paper-tab",
    attrs: { role: "tabpanel", id: "paper-panel", "aria-labelledby": "paper-tab" },
    children: [
      paperGatesSection(data.gates || []),
      paperStrategyTable(data.strategies || []),
      paperCurvesSection(data.strategies || [], data.baseline_points || [], data.baseline_note),
      node("p", {
        className: "ledger-note",
        text: "模拟盘口径：SCOPE_PAPER canonical rows（paper_settled 最早结算行，#296 指纹变体去重）；决策收益率与资金收益率是两套不可相加的口径。",
      }),
    ],
  });
}

function renderLiveTab(data) {
  return node("div", {
    className: "live-tab",
    attrs: { role: "tabpanel", id: "live-panel", "aria-labelledby": "live-tab" },
    children: [
      actualPerformance(data),
      decisionPerformance(data.groups || []),
    ],
  });
}

// 支持 ?tab=paper（search）与 #/performance?tab=paper（hash 内参数）两种深链
const paperTabParam = new URLSearchParams(window.location.search).get("tab")
  || new URLSearchParams(window.location.hash.split("?")[1] || "").get("tab");
let paperTabState = paperTabParam === "paper" ? "paper" : "live"; // "live" | "paper"
let paperDataCache = null;

async function fetchPaperData() {
  if (paperDataCache) return paperDataCache;
  paperDataCache = await api("/api/performance/paper");
  return paperDataCache;
}

function paperTabstrip() {
  const liveTab = node("button", {
    className: "filter-chip perf-tab",
    text: "实盘",
    attrs: {
      type: "button",
      role: "tab",
      id: "live-tab",
      "aria-selected": paperTabState === "live" ? "true" : "false",
      "aria-controls": "live-panel",
    },
  });
  const paperTab = node("button", {
    className: "filter-chip perf-tab",
    text: "模拟盘",
    attrs: {
      type: "button",
      role: "tab",
      id: "paper-tab",
      "aria-selected": paperTabState === "paper" ? "true" : "false",
      "aria-controls": "paper-panel",
    },
  });
  liveTab.addEventListener("click", () => {
    if (paperTabState === "live") return;
    paperTabState = "live";
    renderPerformance();
  });
  paperTab.addEventListener("click", () => {
    if (paperTabState === "paper") return;
    paperTabState = "paper";
    renderPerformance();
  });
  return node("div", {
    className: "perf-tabstrip",
    attrs: { role: "tablist", "aria-label": "资产与表现视图切换" },
    children: [liveTab, paperTab],
  });
}

async function renderPerformancePaper() {
  // 只重绘模拟盘面板（切策略 chip 时复用缓存的 paper 数据）
  const panel = document.querySelector("#paper-panel");
  if (!panel) return;
  const data = await fetchPaperData();
  const parent = panel.parentElement;
  parent.replaceChild(renderPaperTab(data), panel);
}


// ---- i556-sysdetail: delegation FULL-PAGE detail (#/delegation/<task_id>) ----

async function renderDelegationDetailRoute() {
  const taskId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('delegation/'.length),
  );
  if (!taskId) {
    renderSystem();
    return;
  }
  await renderDelegationDetailPage(taskId);
}

async function renderDelegationDetailPage(taskId) {
  app.setAttribute('aria-busy', 'true');
  app.replaceChildren(
    emptyState(
      '委派详情',
      'task ' + taskId,
      { code: 'GET / DELEGATION' },
    ),
  );
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api(
      '/api/delegations?limit=200',
      activeRequest.signal,
    );
    const row = (data.rows || []).find((r) => r.task_id === taskId);
    if (!row) {
      app.replaceChildren(
        emptyState(
          '未找到委派',
          'task ' + taskId + ' is not present in the trace window (only the newest ~500 records are aggregated). Go back to the system page and open it from the table.',
          { code: 'DELEGATE / NOT_FOUND', state: 'error' },
        ),
      );
      return;
    }
const wrap = node('div', { className: 'page-stack' });
    const backRow = node('div', {
      className: 'command-toolbar',
      children: [
        node('button', {
          className: 'command-action',
          text: '返回系统运行',
          attrs: { type: 'button' },
        }),
      ],
    });
    const [backBtn] = [...backRow.children];
    backBtn.addEventListener('click', () => {
      window.location.hash = '#/system';
    });
    wrap.append(backRow);

    const meta = node('p', {
      className: 'ledger-note',
      text:
        row.task_id +
        ' | phase ' +
        row.phase +
        ' | subject ' +
        (row.subject_id || '-') +
        ' | ' +
        row.status,
    });
    wrap.append(meta);

    const cards = node('div', {
      className: 'metric-grid',
      children: [
        metric('状态', row.status, row.validation_result || '无验证结果'),
        metric(
          '模型',
          (row.effective_model || '-') + (row.fallback_used ? ' (JIANG ji)' : ''),
          'requested ' + (row.requested_model || '-'),
          row.fallback_used ? 'review' : 'fresh',
        ),
        metric('耗时', row.elapsed_seconds != null ? row.elapsed_seconds.toFixed(1) + ' s' : '-', 'started ' + (row.started_at || '-')),
        metric('实验臂', row.experiment_arm || '-', row.research_regime || 'regime -'),
      ],
    });
    wrap.append(cards);

    const kv = node('pre', {
      attrs: {},
      text: [
        'requested_model: ' + (row.requested_model || '-'),
        'effective_model: ' + (row.effective_model || '-'),
        'fallback: ' + (row.fallback_layer || 'none') + (row.fallback_reason ? ' (' + row.fallback_reason + ')' : ''),
        'validation: ' + (row.validation_result || '-'),
        'started_at: ' + (row.started_at || '-'),
        'elapsed: ' + (row.elapsed_seconds != null ? row.elapsed_seconds.toFixed(1) + 's' : '-'),
        'run_id: ' + (row.run_id || '-'),
        'workflow_id: ' + (row.workflow_id || '-'),
        'experiment_arm: ' + (row.experiment_arm || '-'),
        'research_regime: ' + (row.research_regime || '-'),
        'error_class: ' + (row.error_class || 'none'),
        'output_artifact: ' + (row.output_artifact || '(none)'),
      ].join("\n"),
    });
    kv.style.whiteSpace = 'pre-wrap';
    kv.style.fontSize = '12px';
    const section1 = node('section', {
      className: 'section-block',
      children: [
        sectionHeading('委派属性', 'delegation trace record (delegations.jsonl)'),
        kv,
      ],
    });
    wrap.append(section1);

    if (row.output_artifact) {
      const section2 = node('section', {
        className: 'section-block',
        children: [
          sectionHeading('研究输出（模型 output artifact）', row.output_artifact),
          node('p', { className: 'ledger-note', text: 'loading...' }),
        ],
      });
      wrap.append(section2);
      fetch(
        '/api/delegation-artifact?path=' + encodeURIComponent(row.output_artifact),
      )
        .then((res) => (res.ok ? res.json() : Promise.reject(new Error('HTTP ' + res.status))))
        .then((d) => {
          let pretty = d.content || '';
          try { pretty = JSON.stringify(JSON.parse(d.content), null, 2); } catch (e) {}
          const pre = node('pre', { text: pretty.slice(0, 12000) });
          pre.style.whiteSpace = 'pre-wrap';
          pre.style.fontSize = '11px';
          section2.replaceChildren(
            sectionHeading('研究输出（模型 output artifact）', row.output_artifact),
            pre,
          );
        })
        .catch((e) => {
          section2.replaceChildren(
            sectionHeading('研究输出（模型 output artifact）', row.output_artifact),
            node('p', { className: 'ledger-note', text: '不可用: ' + e.message }),
          );
        });
    }

    // i556: delegation INPUT - the envelope prompt (from the attempt file)
    (async () => {
      try {
        const att = await fetch('/api/delegation-input?task=' + encodeURIComponent(row.task_id)).then((r) => r.json());
        if (att.found && att.message_path_rel) {
          const d = await fetch('/api/delegation-artifact?path=' + encodeURIComponent(att.message_path_rel)).then((r) => r.json());
          const pre = node('pre', { text: rawInput });
          pre.style.whiteSpace = 'pre-wrap';
          pre.style.fontSize = '11px';
          wrap.append(node('section', {
            className: 'section-block',
            children: [
              sectionHeading('INPUT 委托输入 (envelope prompt)', att.message_path_rel),
              pre,
            ],
          }));
        }
      } catch (e) { /* fail-soft */ }
    })();

    // i556: session transcript (assistant messages + reasoning if persisted)
    (async () => {
      try {
        const t = await fetch('/api/delegation-transcript?task=' + encodeURIComponent(row.task_id)).then((r) => r.json());
        if (t.found && t.messages && t.messages.length) {
          const list = node('div');
          for (const m of t.messages) {
            const body = node('pre', { text: (m.content || '').slice(0, 6000) });
            body.style.whiteSpace = 'pre-wrap';
            body.style.fontSize = '11px';
            const item = node('details', {
              children: [
                node('summary', { text: (m.role || '?') + ' - ' + (m.timestamp || '') }),
                body,
              ],
            });
            if (m.reasoning) {
              const rpre = node('pre', { text: '[reasoning]' + String.fromCharCode(10) + (m.reasoning || '').slice(0, 6000) });
              rpre.style.whiteSpace = 'pre-wrap';
              rpre.style.fontSize = '11px';
              item.append(rpre);
            }
            list.append(item);
          }
          wrap.append(node('section', {
            className: 'section-block',
            children: [
              sectionHeading('SESSION 会话轨迹 (transcript)', 'session: ' + (t.session_key || '-')),
              list,
            ],
          }));
        }
      } catch (e) { /* fail-soft */ }
    })();

app.replaceChildren(wrap);
    updateOperationsStrip({ freshness: 'fresh' });
    dataFreshness.dataset.state = 'fresh';
    dataFreshness.textContent = freshnessCopy.fresh;
  } catch (error) {
    if (error.name === 'AbortError') return;
    app.replaceChildren(
      emptyState(
        'delegation 数据暂时不可用',
        '请稍后重试',
        { code: 'DELEGATE / UNAVAILABLE', state: 'error' },
      ),
    );
  } finally {
    app.setAttribute('aria-busy', 'false');
  }
}



// ---- i556-sysdetail: automation run / cron job FULL pages ----

async function renderAutomationRunDetailRoute() {
  const taskId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('automation-run/'.length),
  );
  if (!runId) { renderSystem(); return; }
  await renderAutomationRunPage(runId);
}

async function renderCronJobDetailRoute() {
  const taskId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('cron-job/'.length),
  );
  if (!jobId) { renderSystem(); return; }
  await renderCronJobPage(jobId);
}

async function renderAutomationRunPage(runId) {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState("读取运行详情", runId, { code: "GET / AUTOMATION" }));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api("/api/automation?limit=200", activeRequest.signal);
    const row = (data.rows || []).find((r) => r.id === runId);
    if (!row) {
      app.replaceChildren(emptyState("未找到该运行", runId + " 不在最近 200 条窗口内。", { code: "AUTOMATION / NOT_FOUND", state: "error" }));
      return;
    }
    const wrap = node("div", { className: "page-stack" });
    const back = node("div", { className: "command-toolbar", children: [
      node("button", { className: "command-action", text: "返回系统运行", attrs: { type: "button" } }),
    ] });
    back.querySelector("button").addEventListener("click", () => { window.location.hash = "#/system"; });
    wrap.append(back);
    wrap.append(node("p", { className: "ledger-note", text: row.id + " | kind " + row.kind + " | " + row.status }));
    const cards = node("div", { className: "metric-grid", children: [
      metric("状态", row.status, row.kind + " 运行"),
      metric("耗时", row.elapsed_seconds != null ? row.elapsed_seconds.toFixed(1) + " 秒" : "未开始", "开始至完成墙钟时间"),
      metric("失败次数", String(row.failure_count), "claim " + row.claim_count + " 次"),
    ] });
    wrap.append(cards);
    const kv = node("pre", { text: [
      "run_id: " + row.id,
      "kind: " + row.kind,
      "workflow: " + row.workflow_id,
      "scope: " + row.scope_key,
      "scheduled_for: " + (row.scheduled_for || "-"),
      "started_at: " + (row.started_at || "-"),
      "completed_at: " + (row.completed_at || "-"),
      "elapsed: " + (row.elapsed_seconds != null ? row.elapsed_seconds.toFixed(1) + "s" : "-"),
      "failures: " + row.failure_count + "  claims: " + row.claim_count,
    ].join("\n") });
    kv.style.whiteSpace = "pre-wrap";
    kv.style.fontSize = "12px";
    wrap.append(node("section", { className: "section-block", children: [
      sectionHeading("运行属性", "automation_runs 行（只读）"),
      kv,
    ] }));
    if (row.finding) {
      const pre = node("pre", { text: JSON.stringify(row.finding, null, 2) });
      pre.style.whiteSpace = "pre-wrap";
      pre.style.fontSize = "11px";
      wrap.append(node("section", { className: "section-block", children: [
        sectionHeading("finding（运行结构化结果）", "每次运行写入的结构化 JSON"),
        pre,
      ] }));
    }
    app.replaceChildren(wrap);
    dataFreshness.dataset.state = "fresh";
  } catch (error) {
    if (error.name === "AbortError") return;
    app.replaceChildren(emptyState("运行数据暂时不可用", "请稍后重试。", { code: "AUTOMATION / UNAVAILABLE", state: "error" }));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

async function renderCronJobPage(jobId) {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState("读取任务详情", jobId, { code: "GET / CRON" }));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api("/api/cron-gateway?limit=30", activeRequest.signal);
    const job = (data.jobs || []).find((j) => j.job_id === jobId);
    // i556: paged receipts for THIS job
    let receiptData = null;
    try {
      receiptData = await api(
        "/api/cron-gateway?limit=10&receipts_job=" + encodeURIComponent(jobId) +
          "&receipts_limit=20&receipts_offset=" + String(cronJobReceiptsState.offset),
        activeRequest.signal,
      );
    } catch (e) { /* fail-soft */ }
    const manifest = await api("/api/cron", activeRequest.signal).catch(() => null);
    const manifestJob = manifest ? (manifest.jobs || []).find((j) => j.job_id === jobId) : null;
    if (!job && !manifestJob) {
      app.replaceChildren(emptyState("未找到该任务", jobId, { code: "CRON / NOT_FOUND", state: "error" }));
      return;
    }
    const wrap = node("div", { className: "page-stack" });
    const back = node("div", { className: "command-toolbar", children: [
      node("button", { className: "command-action", text: "返回系统运行", attrs: { type: "button" } }),
    ] });
    back.querySelector("button").addEventListener("click", () => { window.location.hash = "#/system"; });
    wrap.append(back);
    const name = job ? job.name : manifestJob.name;
    wrap.append(node("p", { className: "ledger-note", text: name + " | " + (job && job.enabled ? "已启用" : "已停用") }));
    const last = job ? job.last_run_at : null;
    const cards = node("div", { className: "metric-grid", children: [
      metric("状态", job ? (job.last_run_status || "-") : "未知", job && job.enabled ? "已启用" : "已停用", job && job.last_run_status === "error" ? "stop" : "fresh"),
      metric("上次运行", last ? beijingTime(last) : "—", job && job.consecutive_errors != null ? "连续错误 " + job.consecutive_errors : ""),
      metric("下次运行", job && job.next_run_at ? beijingTime(job.next_run_at) : "—", "网关运行态"),
      metric("上次耗时", job && job.last_duration_ms != null ? (job.last_duration_ms / 1000).toFixed(1) + " 秒" : "—", "delivery " + (job && job.last_delivery_status || "-")),
    ] });
    wrap.append(cards);
    const kv = node("pre", { text: [
      "job_id: " + jobId,
      "name: " + name,
      "schedule(manifest): " + (manifestJob ? manifestJob.schedule_expr + " (" + manifestJob.schedule_tz + ")" : "(不在仓库 manifest，仅网关)"),
      "delivery(manifest): " + (manifestJob ? manifestJob.delivery_channel + " -> " + manifestJob.delivery_target : "-"),
      "prompt_file: " + (manifestJob ? manifestJob.prompt_file : "-"),
      "timeout: " + (manifestJob ? manifestJob.timeout_seconds + "s" : "-"),
      "last_run_at: " + (last || "-"),
      "last_run_status: " + (job ? job.last_run_status : "-"),
      "next_run_at: " + (job && job.next_run_at || "-"),
    ].join("\n") });
    kv.style.whiteSpace = "pre-wrap";
    kv.style.fontSize = "12px";
    wrap.append(node("section", { className: "section-block", children: [
      sectionHeading("任务属性", "网关运行态 + 仓库 manifest 合并"),
      kv,
    ] }));
    // recent receipts for this job
    const recs = (receiptData && receiptData.receipts) || [];
    const recTotal = (receiptData && receiptData.receipts_total) || 0;
    if (recs.length) {
      wrap.append(node("section", { className: "section-block", children: [
        sectionHeading("最近运行实例", "cron_run_receipts（网关账本）"),
        dataTable(
          [
            { label: "状态", key: "st" },
            { label: "开始时间", key: "t" },
            { label: "耗时", key: "el" },
            { label: "错误", key: "err" },
          ],
          recs.map((r) => ({
            st: statusBadge(r.status, r.status === "ok" ? "completed" : (r.status === "error" ? "blocked" : "unknown")),
            t: r.started_at ? beijingTime(r.started_at) : "—",
            el: r.elapsed_seconds != null ? r.elapsed_seconds + " 秒" : "—",
            err: r.error_text ? String(r.error_text).slice(0, 80) : "—",
          })),
          "最近运行实例",
        ),
        recTotal > 20
          ? node("div", {
              className: "command-toolbar",
              children: [
                node("button", { className: "command-action", text: "上一页",
                  attrs: { type: "button", disabled: cronJobReceiptsState.offset <= 0 ? "" : undefined } }),
                node("p", { text: (Math.floor(cronJobReceiptsState.offset / 20) + 1) + " / " + Math.ceil(recTotal / 20) + " 页（" + recTotal + " 条）" }),
                node("button", { className: "command-action", text: "下一页",
                  attrs: { type: "button", disabled: cronJobReceiptsState.offset + 20 >= recTotal ? "" : undefined } }),
              ],
            })
          : null,
      ] }));
    }
    app.replaceChildren(wrap);
    // i556: receipts pager wiring
    const rbtns = [...wrap.querySelectorAll(".command-toolbar .command-action")]
      .filter((b) => b.textContent === "上一页" || b.textContent === "下一页");
    if (rbtns[0]) rbtns[0].addEventListener("click", () => {
      cronJobReceiptsState.offset = Math.max(0, cronJobReceiptsState.offset - 20);
      renderCronJobPage(jobId);
    });
    if (rbtns[1]) rbtns[1].addEventListener("click", () => {
      cronJobReceiptsState.offset += 20;
      renderCronJobPage(jobId);
    });
    dataFreshness.dataset.state = "fresh";
  } catch (error) {
if (error.name === "AbortError") return;
    app.replaceChildren(emptyState("任务数据暂时不可用", "请稍后重试。", { code: "CRON / UNAVAILABLE", state: "error" }));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}


// ---- i556-eval: experiment / eval-report detail pages ----

async function renderExperimentDetailRoute() {
  const taskId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('experiment/'.length),
  );
  if (!taskId) { renderEvolution(); return; }
  await renderExperimentPage(taskId);
}

async function renderEvalReportDetailRoute() {
  const taskId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('eval-report/'.length),
  );
  if (!taskId) { renderEvolution(); return; }
  await renderEvalReportPage(taskId);
}

function _gateBadge(ok) { return ok ? statusBadge('PASS', 'completed') : statusBadge('FAIL', 'blocked'); }

async function renderExperimentPage(experimentId) {
  app.setAttribute('aria-busy', 'true');
app.replaceChildren(emptyState('读取实验详情', experimentId, { code: 'GET / EXPERIMENT' }));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
const data = await api('/api/experiment/' + encodeURIComponent(experimentId));
    if (!data.found) {
      app.replaceChildren(emptyState('未找到该实验', data.reason || experimentId, { code: 'EXPERIMENT / NOT_FOUND', state: 'error' }));
      return;
    }
    const wrap = node('div', { className: 'page-stack' });
    const back = node('div', { className: 'command-toolbar', children: [
      node('button', { className: 'command-action', text: '返回实验与评测', attrs: { type: 'button' } }),
    ] });
    back.querySelector('button').addEventListener('click', () => { window.location.hash = '#/evolution'; });
    wrap.append(back);
    const tracker = data.tracker || {};
    wrap.append(node('p', { className: 'ledger-note', text: experimentId + ' | ' + (tracker.status || '-') + ' | 创建 ' + (tracker.created_at || '-') }));
    // hypothesis & falsification full text
    const kv = node('pre', { text: [
      '假设: ' + (tracker.hypothesis || '(未记录)'),
      '',
      '证伪条件: ' + (tracker.falsification || '(未记录)'),
      '',
      '结论: ' + (tracker.conclusion || '(尚未关闭)'),
    ].join('\n') });
    kv.style.whiteSpace = 'pre-wrap'; kv.style.fontSize = '12px';
    wrap.append(node('section', { className: 'section-block', children: [
      sectionHeading('实验假设与结论', 'tracker 全文（未截断）'), kv,
    ] }));
    // promotion gate
    const pe = data.paired_eval || {};
const gate = pe.promotion_gate || {};
    if (gate.outcome) {
      const checks = gate.checks || {};
      wrap.append(node('section', { className: 'section-block', children: [
        sectionHeading('Promotion Gate', 'outcome: ' + gate.outcome + (gate.reasons ? ' · 未通过原因: ' + gate.reasons.join(', ') : '')),
        dataTable(
          [{ label: '检查项', key: 'name' }, { label: '结果', key: 'ok' }],
          Object.entries(checks).map(([name, ok]) => ({ name, ok: _gateBadge(ok) })),
          'promotion gate 检查明细',
        ),
      ] }));
      // paired metrics
      const pm = (pe.evidence_bundle || {}).paired_metrics || {};
      if (Object.keys(pm).length) {
        const pmPre = node('pre', { text: JSON.stringify(pm, null, 2) });
        pmPre.style.whiteSpace = 'pre-wrap'; pmPre.style.fontSize = '11px';
        wrap.append(node('section', { className: 'section-block', children: [
          sectionHeading('配对评测指标', 'shadow vs baseline 对照'), pmPre,
        ] }));
      }
    } else {
      wrap.append(node('p', { className: 'ledger-note', text: '(该实验暂无 paired-eval / promotion gate 记录)' }));
    }
    // receipts parameter diff
    const rkv = node('pre', { text: JSON.stringify(data.receipts || {}, null, 2).slice(0, 8000) });
    rkv.style.whiteSpace = 'pre-wrap'; rkv.style.fontSize = '11px';
    wrap.append(node('section', { className: 'section-block', children: [
      sectionHeading('参数与 receipts', 'parameter diff / resolved parameters'), rkv,
    ] }));
    app.replaceChildren(wrap);
    dataFreshness.dataset.state = 'fresh';
  } catch (error) {
    if (error.name === 'AbortError') return;
    app.replaceChildren(emptyState('实验数据暂时不可用', '请稍后重试', { code: 'EXPERIMENT / UNAVAILABLE', state: 'error' }));
  } finally { app.setAttribute('aria-busy', 'false'); }
}

async function renderEvalReportPage(reportId) {
  app.setAttribute('aria-busy', 'true');
  app.replaceChildren(emptyState('读取评测报告', reportId, { code: 'GET / EVAL' }));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api('/api/eval-report/' + encodeURIComponent(reportId), activeRequest.signal);
    if (!data.found) {
      app.replaceChildren(emptyState('未找到该报告', data.reason || reportId, { code: 'EVAL / NOT_FOUND', state: 'error' }));
      return;
    }
    const rep = data.report || {};
    const wrap = node('div', { className: 'page-stack' });
    const back = node('div', { className: 'command-toolbar', children: [
      node('button', { className: 'command-action', text: '返回实验与评测', attrs: { type: 'button' } }),
    ] });
    back.querySelector('button').addEventListener('click', () => { window.location.hash = '#/evolution'; });
    wrap.append(back);
    wrap.append(node('p', { className: 'ledger-note', text: reportId + ' | pass_rate ' + rep.pass_rate + ' | eval_run ' + (rep.eval_run_id || '-') }));
    // case results
    const cases = rep.case_results || [];
    if (cases.length) {
      wrap.append(node('section', { className: 'section-block', children: [
        sectionHeading('用例结果', cases.length + ' 个用例（评测轨迹）'),
        dataTable(
          [
            { label: '用例', key: 'case_id' },
            { label: '类别', key: 'category' },
            { label: '期望', key: 'expected' },
            { label: '实际', key: 'actual' },
            { label: '符合', key: 'ok' },
            { label: '错误', key: 'error' },
          ],
          cases.map((c) => ({
            case_id: c.case_id,
            category: c.category || '-',
            expected: c.expected_decision || '-',
            actual: c.actual_outcome || '-',
            ok: _gateBadge(c.conformance_passed),
            error: c.error ? String(c.error).slice(0, 80) : '-',
          })),
          '评测用例明细',
        ),
      ] }));
    } else {
      wrap.append(node('p', { className: 'ledger-note', text: '(该报告无逐用例结果)' }));
    }
    // full report raw
    const raw = node('pre', { text: JSON.stringify(rep, null, 2).slice(0, 10000) });
    raw.style.whiteSpace = 'pre-wrap'; raw.style.fontSize = '11px';
    wrap.append(node('section', { className: 'section-block', children: [
      sectionHeading('报告全文', 'hashes / parameters / revisions'), raw,
    ] }));
    app.replaceChildren(wrap);
    dataFreshness.dataset.state = 'fresh';
  } catch (error) {
    if (error.name === 'AbortError') return;
    app.replaceChildren(emptyState('评测报告暂时不可用', '请稍后重试', { code: 'EVAL / UNAVAILABLE', state: 'error' }));
  } finally { app.setAttribute('aria-busy', 'false'); }
}

// ── i603-lifecycle: 单场比赛生命周期视图 ─────────────────────────────

const LIFECYCLE_STAGES = [
  { key: 'scan',     label: '扫描发现', hint: '市场入池' },
  { key: 't24',      label: 'T-24 研究', hint: '赛前24h评估' },
  { key: 't2',       label: 'T-2 复核', hint: '临场复核' },
  // #664 通用决策时点插槽：当前实例是 live gate（T-40~T-30 shadow 微决策）。
  // 节点渲染按 shadow 实验数据驱动（见 lifecycleStageList / _shadowStageInfo），
  // 数据里出现的新 decision_point 自动追加节点，无需改代码。
  { key: 'livegate', label: '临场终决', hint: 'T-40~T-30 微决策（shadow）' },
  { key: 'decision', label: '实验决策', hint: '策略臂/入场判定' },
  { key: 'execute',  label: '交易执行', hint: '下单/成交' },
  { key: 'resolve',  label: '赛果结算', hint: '市场结算' },
  { key: 'hindsight',label: '赛后复盘', hint: '归因分析' },
  { key: 'lesson',   label: '经验归档', hint: '评测/lesson 产出' },
];

// #664: shadow 决策三态 → lifecycle 节点状态色（confirm=绿 / downgrade=橙 / abstain=红）
const SHADOW_ACTION_STATE = { confirm: 'done', downgrade: 'review', abstain: 'stop' };
const SHADOW_ACTION_LABEL = { confirm: '确认', downgrade: '降级', abstain: '弃权' };

function shadowRowsForPoint(data, point) {
  return (data.shadow_decisions || []).filter((d) => d.decision_point === point);
}

function shadowDecisionPoints(data) {
  const seen = new Set();
  const points = [];
  for (const d of data.shadow_decisions || []) {
    if (!d.decision_point || seen.has(d.decision_point)) continue;
    seen.add(d.decision_point);
    points.push(d.decision_point);
  }
  return points.sort();
}

// 单个决策时点的节点信息：取该场最终 attempt（终决），三态 + reason 摘要 +
// attempt/来源/shadow|production 徽标 + 数据缺口数
function _shadowStageInfo(rows) {
  if (!rows || !rows.length) {
    return { state: 'none', detail: '无临场决策记录（窗口未触发或 shadow 未接线）' };
  }
  const final = rows.reduce((a, b) => (Number(b.attempt || 0) >= Number(a.attempt || 0) ? b : a));
  const gaps = Array.isArray(final.data_gaps) ? final.data_gaps.length : 0;
  const badges = [
    { text: 'attempt ' + (final.attempt ?? '—') },
    { text: final.source || '—' },
    { text: final.mode === 'production' ? 'production' : 'shadow', tone: final.mode === 'production' ? 'production' : 'shadow' },
  ];
  if (gaps) badges.push({ text: gaps + ' 项数据缺口', tone: 'gaps' });
  if (rows.length > 1) badges.push({ text: rows.length + ' 次尝试' });
  return {
    state: SHADOW_ACTION_STATE[final.action] || 'none',
    at: final.decided_at,
    detail: (SHADOW_ACTION_LABEL[final.action] || final.action || '—') + ' · ' + (final.reason || '—'),
    badges,
  };
}

// 数据驱动的节点清单：静态插槽之外，shadow 数据里出现的每个新
// decision_point 按字典序插到 livegate 插槽之后（多时点多节点）
function lifecycleStageList(data) {
  const staticKeys = new Set(LIFECYCLE_STAGES.map((s) => s.key));
  const extras = shadowDecisionPoints(data)
    .filter((point) => !staticKeys.has(point))
    .map((point) => ({ key: point, label: point, hint: 'shadow 实验决策时点', dynamic: true }));
  const stages = LIFECYCLE_STAGES.slice();
  const slot = stages.findIndex((s) => s.key === 'livegate');
  stages.splice(slot + 1, 0, ...extras);
  return stages;
}

// #664: 该场临场终决（livegate 时点最终 attempt）——T-24 确认条件连线的判定侧
function _finalShadowDecision(data) {
  const rows = shadowRowsForPoint(data, 'livegate');
  if (!rows.length) return null;
  return rows.reduce((a, b) => (Number(b.attempt || 0) >= Number(a.attempt || 0) ? b : a));
}

// #664 连线：一条 T-24 确认条件 × 临场终决的判定结果。
// 触发 = 终决 triggered_conditions 里出现同 condition_id；终决 confirm
// 且未触发 = 条件经复核未违反；无终决 = 无临场判定（不下结论）。
function _conditionVerdict(condition, finalShadow) {
  if (!finalShadow) return { label: '无临场判定', state: 'unknown' };
  const fired = (finalShadow.triggered_conditions || []).find(
    (t) => t && t.condition_id === condition.condition_id,
  );
  if (fired) {
    const abstained = fired.severity === 'abstain' || finalShadow.action === 'abstain';
    return {
      label: '触发 · ' + (fired.severity || finalShadow.action),
      state: abstained ? 'stop' : 'review',
    };
  }
  if (finalShadow.action === 'confirm') {
    return { label: '终决确认（未见违反）', state: 'completed' };
  }
  return {
    label: '终决 ' + (SHADOW_ACTION_LABEL[finalShadow.action] || finalShadow.action),
    state: finalShadow.action === 'abstain' ? 'stop' : 'review',
  };
}

// i603-v2: 执行节点并入 orders（paper/real 区分）
function _executeState(data) {
  const executions = data.executions || [];
  const orders = data.orders || [];
  if (!executions.length && !orders.length) {
    const strategies = data.strategies || [];
    return strategies.length ? { state: 'skipped', detail: '未下单（候选未获批执行）' } : { state: 'none' };
  }
  if (orders.length && !executions.length) {
    const paper = orders.filter(o => o.paper_trading).length;
    const real = orders.length - paper;
    const last = orders[orders.length - 1];
    return { state: 'done', at: last.created_at, detail: orders.length + ' 笔订单 · 模拟 ' + paper + (real ? ' / 真实 ' + real : '') };
  }
  const e = executions[0];
  return { state: 'done', at: e.resolved_at, detail: (e.executed_shares || 0) + ' 股 · ' + (e.decision_hit === null ? '未判定' : (e.decision_hit ? '命中' : '未命中')) };
}

function _lifecycleStageState(data, stageKey) {
  const res = data.research || {};
  const strategies = data.strategies || [];
  const executions = data.executions || [];
  const resolution = data.resolution;
  const hindsight = data.hindsight;
  const evolution = data.evolution || [];
  // #664: 决策时点插槽（livegate + 数据驱动的新时点）由 shadow 数据渲染
  const shadowRows = shadowRowsForPoint(data, stageKey);
  if (shadowRows.length) return _shadowStageInfo(shadowRows);
  switch (stageKey) {
    case 'scan':
      return { state: 'done', at: data.market && (data.market.starts_at ? null : null), detail: (data.market && data.market.event_id) || '—' };
    case 't24': {
      if (!res.T24) {
        return (data.finalize_blockers && data.finalize_blockers.t24)
          ? { state: 'skipped', detail: (data.finalize_blockers.t24.blockers || []).slice(0, 2).join('; ') }
          : { state: 'skipped', detail: '无 T-24 研究落库记录' };
      }
      const condCount = (data.confirmation_conditions || []).length;
      return {
        state: 'done',
        at: res.T24.researched_at,
        detail: _confidenceText(res.T24.confidence) + (condCount ? ' · ' + condCount + ' 项确认条件' : ''),
      };
    }
    case 't2':
      return res.T2 ? { state: 'done', at: res.T2.researched_at, detail: _confidenceText(res.T2.confidence) } : (res.T24 ? { state: 'skipped', detail: '无 T-2 复核记录' } : { state: 'none' });
    case 'livegate':
      return { state: 'none', detail: '无临场决策记录（窗口未触发或 shadow 未接线）' };
    case 'decision': {
      if (!strategies.length) {
        const vetoed = (res.T24 && res.T24.veto_reasons && res.T24.veto_reasons.length) || (res.T2 && res.T2.veto_reasons && res.T2.veto_reasons.length);
        return vetoed ? { state: 'skipped', detail: '研究判定不入场' } : { state: 'none' };
      }
      return { state: 'done', at: strategies[0].created_at, detail: strategies.length + ' 个策略臂 · ' + (strategies.map(x => x.decision || ((x.side || '—') + '@' + (x.limit_price ?? '—'))).join(' / ')) };
    }
    case 'execute': return _executeState(data);
    case 'resolve':
      return resolution ? { state: 'done', at: resolution.resolved_at, detail: '胜方 ' + (resolution.winning_outcome || '—') } : { state: 'pending', detail: '等待结算' };
    case 'hindsight':
      return hindsight ? { state: 'done', at: (hindsight.data && hindsight.data.generated_at) || null, detail: '归因报告已生成' } : (resolution ? { state: 'pending', detail: '复盘未覆盖' } : { state: 'none' });
    case 'lesson':
      return evolution.length ? { state: 'done', at: evolution[0].created_at, detail: evolution.length + ' 条进化事件' } : { state: 'none', detail: '无关联经验产出' };
  }
  return { state: 'none' };
}

function _confidenceText(c) {
  if (c == null) return '—';
  return '置信度 ' + c;
}

function lifecycleFlow(data) {
  // 流程图主体：横向节点管线（桌面）/ 纵向（移动端，CSS 切换）
  // #664: 节点清单数据驱动（静态插槽 + shadow 数据发现的新决策时点）
  const stageList = lifecycleStageList(data);
  const stages = stageList.map(st => {
    const info = _lifecycleStageState(data, st.key);
    const cls = 'lc-node lc-' + info.state;
    const dot = node('span', { className: 'lc-dot' });
    const label = node('div', { className: 'lc-label', text: st.label });
    const hint = node('div', { className: 'lc-hint', text: st.hint });
    const detail = node('div', { className: 'lc-detail', text: info.detail || st.hint });
    const at = node('div', { className: 'lc-at', text: info.at ? beijingTime(info.at) : '' });
    const badges = (info.badges || []).map((b) => node('span', {
      className: 'lc-badge',
      text: b.text,
      attrs: b.tone ? { 'data-tone': b.tone } : {},
    }));
    const head = node('div', { className: 'lc-node-head', children: [dot, label] });
    const body = node('div', { className: 'lc-node-body', children: [hint, detail, at] });
    if (badges.length) body.append(node('div', { className: 'lc-badges', children: badges }));
    const box = node('div', { className: cls, children: [head, body], attrs: { role: 'button', tabindex: '0', 'aria-label': st.label + ' ' + info.state } });
    box.addEventListener('click', () => _lifecycleToggleDetail(st.key));
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); _lifecycleToggleDetail(st.key); } });
    return box;
  });
  const arrows = stageList.slice(0, -1).map(() => node('div', { className: 'lc-arrow', children: [node('span', { className: 'lc-arrow-line' }), node('span', { className: 'lc-arrow-head' })] }));
  const flow = node('div', { className: 'lc-flow' });
  stages.forEach((s, i) => { flow.append(s); if (arrows[i]) flow.append(arrows[i]); });
  return flow;
}

function _lifecycleToggleDetail(stageKey) {
  const el = document.getElementById("lc-detail-" + stageKey);
  if (el) { el.open = !el.open; el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
}

function _lifecycleStageDetails(data) {
  // 每阶段可展开的原始数据面板
  const res = data.research || {};
  const panels = [];
  const mk = (key, title, bodyNode) => {
    const p = node('details', { className: 'section-block lc-detail-panel', attrs: { id: 'lc-detail-' + key }, children: [
      node('summary', { text: title }),
      bodyNode,
    ] });
    return p;
  };
  for (const phase of ['T24', 'T2']) {
    const r = res[phase];
    if (r) {
      const lines = [
        '时间: ' + beijingTime(r.researched_at),
        '置信度: ' + _confidenceText(r.confidence),
        '摘要: ' + (r.summary || '—'),
        '否决原因: ' + (r.veto_reasons.length ? r.veto_reasons.join('; ') : '无'),
        '预测概率: ' + (Object.entries(r.forecast_probabilities || {}).map(([o, p]) => o + ' ' + p).join(' · ') || '—'),
        '反方论据: ' + (r.contrary_case || '—'),
        '局限: ' + (r.limitations || '—'),
      ];
      panels.push(mk(phase.toLowerCase(), phase + ' 研究评估全文', node('pre', { className: 'ledger-note', text: lines.join('\n') })));
    }
  }
  // #664: T-24 确认条件 × 临场终决判定连线（#658 契约字段）
  if ((data.confirmation_conditions || []).length) {
    const finalShadow = _finalShadowDecision(data);
    panels.push(mk('t24-conditions', 'T-24 确认条件 × 临场终决连线', dataTable(
      [
        { label: '条件', key: 'cid' },
        { label: '描述', key: 'desc' },
        { label: '触发后果', key: 'sev' },
        { label: '证据通道', key: 'evk' },
        { label: '临场判定', key: 'verdict' },
      ],
      (data.confirmation_conditions || []).map((c) => {
        const verdict = _conditionVerdict(c, finalShadow);
        return {
          cid: c.condition_id || '—',
          desc: c.description || '—',
          sev: c.severity === 'abstain' ? statusBadge('违反即弃权', 'stop') : statusBadge('违反即降级', 'review'),
          evk: c.evidence_key || '—',
          verdict: statusBadge(verdict.label, verdict.state),
        };
      }),
      '确认条件连线表')));
  }
  // #664: 每个决策时点的 shadow 决策明细（含多 attempt 全量）
  for (const st of lifecycleStageList(data)) {
    const rows = shadowRowsForPoint(data, st.key);
    if (!rows.length) continue;
    const label = st.dynamic ? st.key : '临场终决';
    panels.push(mk(st.key, label + '（shadow 决策 · ' + rows.length + ' 条）', dataTable(
      [
        { label: '实验', key: 'exp' },
        { label: 'attempt', key: 'att' },
        { label: '判定', key: 'action' },
        { label: '理由', key: 'reason' },
        { label: '数据缺口', key: 'gaps' },
        { label: '来源', key: 'src' },
        { label: '模式', key: 'mode' },
        { label: '判定时间', key: 'at' },
        { label: '赛果', key: 'settled' },
      ],
      rows.map((d) => ({
        exp: d.experiment_key,
        att: String(d.attempt ?? '—'),
        action: statusBadge(
          SHADOW_ACTION_LABEL[d.action] || d.action || '—',
          d.action === 'confirm' ? 'completed' : (d.action === 'abstain' ? 'stop' : 'review'),
        ),
        reason: (d.reason || '—').slice(0, 90),
        gaps: Array.isArray(d.data_gaps) && d.data_gaps.length ? d.data_gaps.join('; ').slice(0, 80) : '无',
        src: d.source || '—',
        mode: d.mode || '—',
        at: beijingTime(d.decided_at),
        settled: d.settled_outcome || '未结算',
      })),
      label + ' shadow 决策表')));
  }
  if ((data.strategies || []).length) {
    panels.push(mk('decision', '实验决策（策略臂）', dataTable(
      [{ label: '策略', key: 'sid' }, { label: 'phase', key: 'ph' }, { label: '模式', key: 'mode' }, { label: '基线', key: 'base' }, { label: '决策', key: 'dec' }, { label: '创建', key: 'at' }],
      (data.strategies || []).map(x => ({ sid: String(x.strategy_id).slice(-16), ph: x.decision_phase || '—', mode: x.mode || '—', base: x.is_baseline ? '是' : '否', dec: x.decision || ((x.side || '—') + ' @ ' + (x.limit_price ?? '—') + (x.excluded_outcome ? ' 排除 ' + x.excluded_outcome : '')), at: beijingTime(x.created_at) })),
      '策略臂表')));
  }
  // i603-v2: 最近一次 finalize 的工作流级 blockers（错误可见性）
  if (data.finalize_blockers && (data.finalize_blockers.t24 || data.finalize_blockers.t2)) {
    const rows = Object.entries(data.finalize_blockers).map(([k, v]) => ({
      phase: k.toUpperCase(),
      status: v.research_status || '—',
      decision: v.decision || '—',
      blockers: (v.blockers || []).join('； ') || '—',
    }));
    panels.push(mk('finalize', '最近 finalize 结果（工作流级错误）', dataTable(
      [{ label: '阶段', key: 'phase' }, { label: '研究状态', key: 'status' }, { label: '决策', key: 'decision' }, { label: '阻断原因', key: 'blockers' }],
      rows,
      'finalize blockers 表')));
  }

  if ((data.orders || []).length) {
    panels.push(mk('orders', '订单（模拟/真实）', dataTable(
      [{ label: '订单', key: 'oid' }, { label: '类型', key: 'kind' }, { label: '方向', key: 'side' }, { label: '价格', key: 'px' }, { label: '数量', key: 'sz' }, { label: '状态', key: 'st' }, { label: '时间', key: 'at' }],
      (data.orders || []).map(x => ({ oid: String(x.order_id), kind: x.paper_trading ? '模拟' : '真实', side: x.side || '—', px: x.price ?? '—', sz: x.size ?? '—', st: x.status || '—', at: beijingTime(x.created_at) })),
      '订单表')));
  }

  if ((data.executions || []).length) {
    panels.push(mk('execute', '交易执行结果', dataTable(
      [{ label: '策略', key: 'sid' }, { label: '执行状态', key: 'st' }, { label: '股数', key: 'sh' }, { label: '成本', key: 'cost' }, { label: '命中', key: 'hit' }, { label: '每份收益', key: 'rps' }, { label: '已实现PnL', key: 'pnl' }],
      (data.executions || []).map(x => ({ sid: String(x.strategy_id).slice(0, 24), st: x.execution_status || '—', sh: x.executed_shares ?? '—', cost: x.executed_cost ?? '—', hit: x.decision_hit === null ? '未判定' : (x.decision_hit ? '✓' : '✗'), rps: x.decision_return_per_share ?? '—', pnl: x.realized_pnl ?? '—' })),
      '执行结果表')));
  }
  if (data.hindsight) {
    panels.push(mk('hindsight', '赛后复盘（归因报告）', node('pre', { className: 'ledger-note', text: (function () { try { return JSON.stringify(data.hindsight.data, null, 2); } catch (e) { return '—'; } })() })));
  }
  if ((data.evolution || []).length) {
    panels.push(mk('lesson', '关联进化事件', dataTable(
      [{ label: 'ID', key: 'eid' }, { label: '描述', key: 'desc' }, { label: '接受', key: 'acc' }, { label: '时间', key: 'at' }],
      (data.evolution || []).map(x => ({ eid: String(x.id), desc: (x.mutation_description || '').slice(0, 60), acc: x.accepted ? '✓' : '✗', at: beijingTime(x.created_at) })),
      '进化事件表')));
  }
  return panels;
}

function lifecycleSummaryBar(data) {
  // 顶部摘要：当前阶段 + 已完成计数（节点清单数据驱动，#664）
  const stageList = lifecycleStageList(data);
  const states = stageList.map(st => _lifecycleStageState(data, st.key).state);
  const done = states.filter(s => s === 'done').length;
  const cur = states.findIndex(s => s !== 'done');
  const curLabel = cur >= 0 ? stageList[cur].label : '全部完成';
  const bar = node('div', { className: 'lc-summary', children: [
    node('div', { className: 'lc-summary-current', children: [
      node('span', { className: 'lc-summary-label', text: '当前阶段' }),
      node('span', { className: 'lc-summary-value', text: curLabel }),
    ] }),
    node('div', { className: 'lc-summary-progress', children: [
      node('div', { className: 'lc-progress-track', children: [node('div', { className: 'lc-progress-fill', style: { width: Math.round((done / stageList.length) * 100) + '%' } })] }),
      node('span', { className: 'lc-summary-count', text: done + ' / ' + stageList.length + ' 阶段完成' }),
    ] }),
  ] });
  return bar;
}

async function renderMatchLifecyclePage(marketId) {
  app.setAttribute('aria-busy', 'true');
  app.replaceChildren(emptyState('读取比赛生命周期', marketId, { code: 'GET / LIFECYCLE' }));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api('/api/match-lifecycle/' + encodeURIComponent(marketId), activeRequest.signal);
    if (!data.found) {
      app.replaceChildren(emptyState('未找到该比赛', data.reason || marketId, { code: 'LIFECYCLE / NOT_FOUND', state: 'error' }));
      return;
    }
    const m = data.market;
    const wrap = node('div', { className: 'page-stack' });
    const back = node('div', { className: 'command-toolbar', children: [
      node('button', { className: 'command-action', text: '返回预测vs结果', attrs: { type: 'button' } }),
    ] });
    back.querySelector('button').addEventListener('click', () => { window.location.hash = '#/predictions'; });
    wrap.append(back);
    wrap.append(node('h2', { text: m.title }));
    wrap.append(node('p', { className: 'ledger-note', text: (m.league || '—') + ' · ' + beijingTime(m.starts_at) + ' · 市场 ' + m.market_id }));
    wrap.append(lifecycleSummaryBar(data));
    wrap.append(node('section', { className: 'section-block lc-flow-section', children: [
      sectionHeading('生命周期流程', '节点可点击展开该阶段原始数据'),
      lifecycleFlow(data),
    ] }));
    const details = _lifecycleStageDetails(data);
    if (details.length) {
      wrap.append(node('section', { className: 'page-stack', children: [sectionHeading('阶段数据', '点击流程节点或此处展开'), ...details] }));
    }
    app.replaceChildren(wrap);
  } catch (error) {
    if (error.name === 'AbortError') return;
    app.replaceChildren(emptyState(
      '生命周期数据暂时不可用',
      '本页只读：research / strategies / strategy_results / resolutions / hindsight / evolution。',
      { code: 'READ / UNAVAILABLE', state: 'error' },
    ));
  } finally {
    app.setAttribute('aria-busy', 'false');
  }
}

async function renderMatchLifecycleRoute() {
  const marketId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('match-lifecycle/'.length),
  );
  if (!marketId) { renderPredictions(); return; }
  await renderMatchLifecyclePage(marketId);
}

const routes = {
  overview: renderOverview,
  performance: renderPerformance,
  diagnostics: renderDiagnostics,
  research: renderResearch,
  researchDetail: renderResearchDetailRoute,
  predictions: renderPredictions,
  system: renderSystem,
  evolution: renderEvolution,
  experimentDetail: renderExperimentDetailRoute,
  evalReportDetail: renderEvalReportDetailRoute,
  matchLifecycle: renderMatchLifecycleRoute,
  lessons: renderLessons,
  sportsdata: renderSportsData,
  delegationDetail: renderDelegationDetailRoute,
  automationRunDetail: renderAutomationRunDetailRoute,
  cronJobDetail: renderCronJobDetailRoute,
};

function activeRoute() {
  const route = window.location.hash.replace(/^#\//, "").split("?")[0];
  if (Object.hasOwn(routes, route)) return route;
  // #551 judge E2E：#/research/<market_id> 直达研究详情（列表按钮与深链同路径）
  if (route.startsWith("research/")) return "researchDetail";
  // i556-sysdetail: #/delegation/<task_id> full-page detail (replaces drawer)
  if (route.startsWith("delegation/")) return "delegationDetail";
  if (route.startsWith("automation-run/")) return "automationRunDetail";
  if (route.startsWith("cron-job/")) return "cronJobDetail";
  if (route.startsWith("experiment/")) return "experimentDetail";
  if (route.startsWith("eval-report/")) return "evalReportDetail";
  if (route.startsWith("match-lifecycle/")) return "matchLifecycle";
  return "overview";
}

async function renderResearchDetailRoute() {
  const marketId = decodeURIComponent(
    window.location.hash
      .replace(/^#\//, '')
      .split('?')[0]
      .slice('research/'.length),
  );
  if (!marketId) {
    renderResearch();
    return;
  }
  await renderResearchDetail(marketId);
}

async function renderCurrentRoute({ moveFocus = false } = {}) {
  const route = activeRoute();
  if (refreshTimer) {
    window.clearTimeout(refreshTimer);
    refreshTimer = null;
  }
  const targetHash =
    route === "researchDetail" ||
      route === "delegationDetail" ||
      route === "automationRunDetail" ||
      route === "cronJobDetail" ||
      route === "experimentDetail" ||
      route === "evalReportDetail" ||
      route === "matchLifecycle"
      ? window.location.hash
      : `#/${route}`;
  if (window.location.hash !== targetHash) {
    window.history.replaceState(null, "", targetHash);
  }
  setRouteHeader(route);
  await routes[route]();
  if (moveFocus) app.focus({ preventScroll: true });
}

window.addEventListener("hashchange", () => renderCurrentRoute({ moveFocus: true }));

// 导航链接点击后（hashchange 之前）立即收起抽屉，手感与官网一致
for (const link of navigation) {
  link.addEventListener("click", () => closeNavDrawer());
}
updateClock();
window.setInterval(updateClock, 1_000);
renderCurrentRoute();


function qualityLamp(phase) {
  const flags = [
    [phase.zero_evidence, "无证据", "blocked"],
    [phase.single_source, "单一来源", "review"],
    [phase.low_confidence, "低置信", "review"],
    [
      phase.feature_snapshot_status && phase.feature_snapshot_status.startsWith("build_failed"),
      "特征快照失败",
      "review",
    ],
  ].filter(([active]) => active);
  if (!flags.length) return node("span", { className: "quality-lamp", attrs: { "data-status": "ready" }, text: "●" });
  return node("span", {
    className: "quality-lamp quality-lamp--flagged",
    attrs: { "data-status": flags.some(([, , level]) => level === "blocked") ? "blocked" : "review", title: flags.map(([, label]) => label).join(" / ") },
    text: flags.some(([, , level]) => level === "blocked") ? "●" : "◐",
  });
}

function researchEvidenceTable(evidence) {
  if (!evidence || !evidence.length) {
    return node("p", { className: "ledger-note", text: "该记录无证据条目。" });
  }
  return dataTable(
    [
      { label: "证据", key: "claim" },
      { label: "来源", key: "source" },
      { label: "发布时间", key: "published" },
      { label: "支持方向", key: "supports" },
      { label: "可靠性", key: "reliability" },
    ],
    evidence.map((item) => ({
      claim: item.claim || "—",
      // PR #557 P2-3: validate the protocol before trusting the href.
      source: safeLink(item.source_name || item.source_url, item.source_url),
      published: item.published_at ? beijingTime(item.published_at) : "—",
      supports: item.supports ? OUTCOME_LABELS[item.supports] || item.supports : "—",
      reliability: item.reliability_note || "—",
    })),
    "研究证据明细表",
  );
}

function researchPhaseDetail(phase) {
  const children = [
    node("h3", {
      text: `${PHASE_LABELS[phase.phase] || phase.phase} · ${beijingTime(phase.created_at)}`,
    }),
    node("p", {
      className: "ledger-note",
      text: `预测排序：${(phase.ranking || []).map((o) => OUTCOME_LABELS[o] || o).join(" > ") || "—"} · 置信度：${
        phase.confidence ? (CONFIDENCE_LABELS[phase.confidence] || phase.confidence) : "—"
      } · 证据 ${phase.evidence_count} 条${phase.market_consistency ? ` · 市场一致性 ${phase.market_consistency}` : ""}`,
    }),
  ];
  if (phase.limitations && phase.limitations.length) {
    children.push(node("ul", {
      className: "research-limitations",
      children: phase.limitations.map((text) => node("li", { text })),
    }));
  }
  if (phase.feature_snapshot_status) {
    children.push(node("p", {
      className: "ledger-note",
      text: `特征快照状态：${phase.feature_snapshot_status}`,
    }));
  }
  children.push(researchEvidenceTable(phase.evidence));
  return node("article", { className: "research-phase-detail section-block", children });
}

async function renderResearch() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取研究采集质量",
    "从本地只读账本加载研究记录、证据与质量标记。",
    { code: "GET / RESEARCH" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const params = new URLSearchParams();
    if (researchPageState.phase) params.set("phase", researchPageState.phase);
    if (researchPageState.date) params.set("date", researchPageState.date);
    params.set("offset", String(researchPageState.offset));
    params.set("limit", String(researchPageState.limit));
    const data = await api(`/api/research?${params}`, activeRequest.signal);
    // Issue #551: 并行拉取裁判评判索引；失败不阻塞研究列表。
    let judgeByMarket = null;
    try {
      judgeByMarket = await loadJudgeIndex(activeRequest.signal);
    } catch (error) {
      if (error.name === "AbortError") return;
    }
    // Research page payload has no freshness field; deriving one from
    // generated_at keeps the operations strip honest instead of “未知”
    // (PR #557 P3-4).
    updateOperationsStrip({
      ...data,
      freshness: "fresh",
      next_automation_at: null,
    });
    const rows = (data.markets || []).map((market) => ({
      lamp: qualityLamp((market.phases || [])[0] || {}),
      judge: judgeLamp(judgeByMarket ? judgeByMarket.get(String(market.market_id)) : null),
      kickoff: market.kickoff_at ? beijingTime(market.kickoff_at) : "—",
      league: leagueLabel(market.league),
      title: market.title,
      result: market.winning_outcome
        ? `${OUTCOME_LABELS[market.winning_outcome] || market.winning_outcome}（${beijingTime(market.resolved_at)}）`
        : "未结算",
      t24: (market.phases || []).filter((p) => p.phase === "T24").map((p) =>
        `${(p.ranking || []).map((o) => OUTCOME_LABELS[o] || o).join(">") || "—"}（${
          p.confidence ? (CONFIDENCE_LABELS[p.confidence] || p.confidence) : "—"}/${p.evidence_count}条）`).join("；") || "—",
      t2: (market.phases || []).filter((p) => p.phase === "T2").map((p) =>
        `${(p.ranking || []).map((o) => OUTCOME_LABELS[o] || o).join(">") || "—"}（${
          p.confidence ? (CONFIDENCE_LABELS[p.confidence] || p.confidence) : "—"}/${p.evidence_count}条）`).join("；") || "—",
      detail: node("button", {
        className: "command-action",
        text: "详情",
        attrs: {
          type: "button",
          "data-market-id": market.market_id,
        },
      }),
    }));
    const pager = node("div", {
      className: "command-toolbar",
      children: [
        node("button", {
          className: "command-action",
          text: "上一页",
          attrs: { type: "button", disabled: researchPageState.offset <= 0 ? "" : undefined },
        }),
        node("p", {
          text: `第 ${researchPageState.offset / researchPageState.limit + 1} 页 / 共 ${
            Math.max(1, Math.ceil(data.total_markets / researchPageState.limit))
          } 页（${data.total_markets} 场）`,
        }),
        node("button", {
          className: "command-action",
          text: "下一页",
          attrs: { type: "button", disabled: researchPageState.offset + researchPageState.limit >= data.total_markets ? "" : undefined },
        }),
      ],
    });
    const [prevButton, , nextButton] = [...pager.children];
    prevButton.addEventListener("click", () => {
      researchPageState.offset = Math.max(0, researchPageState.offset - researchPageState.limit);
      renderResearch();
    });
    nextButton.addEventListener("click", () => {
      researchPageState.offset += researchPageState.limit;
      renderResearch();
    });
    app.replaceChildren(
      node("div", {
        className: "command-toolbar",
        children: [
          node("p", { text: "红黄灯：● 红 = 无证据；◐ 黄 = 单一来源 / 低置信 / 特征快照失败。裁判灯：● 绿 = 双判一致；◐ 黄 = 双判分歧/单判；— 灰 = 未评判。日期按开球 UTC 日过滤（非北京时间口径）。" }),
          manualRefreshControl(() => renderResearch()),
        ],
      }),
      pager,
      rows.length
        ? dataTable(
            [
              { label: "质量", key: "lamp" },
              { label: "裁判", key: "judge" },
              { label: "开球（北京时间）", key: "kickoff" },
              { label: "联赛", key: "league" },
              { label: "对阵", key: "title" },
              { label: "赛果", key: "result" },
              { label: "T-24 预测（置信/证据）", key: "t24" },
              { label: "T-2 预测（置信/证据）", key: "t2" },
              { label: "操作", key: "detail" },
            ],
            rows,
            "研究采集质量列表",
          )
        : emptyState("暂无研究记录", "无匹配场次。", { code: "RESEARCH / EMPTY" }),
    );
    for (const button of app.querySelectorAll("[data-market-id]")) {
      button.addEventListener("click", () => renderResearchDetail(button.dataset.marketId));
    }
    // i551: 整行可点进详情（手机点行与「详情」按钮等效）
    for (const row of app.querySelectorAll("tr")) {
      const button = row.querySelector("[data-market-id]");
      if (!button) continue;
      row.classList.add("row-link");
      row.addEventListener("click", (event) => {
        if (event.target.closest("button, a, details")) return;
        renderResearchDetail(button.dataset.marketId);
      });
    }
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "研究数据暂时不可用",
      "请稍后重试或检查本地账本；本页不会执行任何写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}


// ---------------------------------------------------------------------------
// Issue #551: 裁判评判（Dual-Judge）渲染
// ---------------------------------------------------------------------------


function judgeLamp(judge) {
  if (!judge) {
    return node("span", {
      className: "quality-lamp",
      attrs: { "data-status": "unjudged", "data-judge": "none", title: "未评判" },
      text: "—",
    });
  }
  if (judge.status === "disagreement") {
    return node("span", {
      className: "quality-lamp",
      attrs: {
        "data-status": "review",
        "data-judge": "disagreement",
        title: "双判分歧" + (judge.human_review && !judge.adjudicated ? " · 待人工裁决" : ""),
      },
      text: "◐",
    });
  }
  if (judge.status === "single_judge") {
    return node("span", {
      className: "quality-lamp",
      attrs: { "data-status": "review", "data-judge": "single", title: "单判（缺一方）" },
      text: "◐",
    });
  }
  return node("span", {
    className: "quality-lamp",
    attrs: {
      "data-status": "ready",
      "data-judge": "consistent",
      title: "双判一致 " + (judge.label ? judge.label : ""),
    },
    text: "●",
  });
}

async function loadJudgeIndex(signal) {
  // 5 分钟内复用同一份 /api/judge 结果；列表页+详情页共享。
  if (judgeIndexCache.byMarket && Date.now() - judgeIndexCache.at < 300000) {
    return judgeIndexCache.byMarket;
  }
  const data = await api("/api/judge", signal);
  const byMarket = new Map();
  for (const row of data.markets || []) byMarket.set(String(row.market_id), row);
  judgeIndexCache = { at: Date.now(), byMarket };
  return byMarket;
}

function judgeVerdictLine(prefix, verdict) {
  const label = verdict && verdict.label ? verdict.label : "—";
  const confidence =
    verdict && verdict.confidence !== null && verdict.confidence !== undefined
      ? Number(verdict.confidence).toFixed(2)
      : "—";
  const rationale = verdict && verdict.rationale ? verdict.rationale : "";
  return node("p", {
    className: "ledger-note",
    text: prefix + "：" + label + "（置信 " + confidence + "）" + (rationale ? " — " + rationale : ""),
  });
}

function hindsightDetailBlock(hs) {
  if (!hs || !hs.found) {
    return node("section", {
      className: "event-evidence",
      children: [
        node("h3", { text: "赛后复盘" }),
        node("p", { className: "ledger-note", text: "该场次暂无赛后复盘（未进入 Hindsight 归因流程或生产停摆中，见 #595）。" }),
      ],
    });
  }
  const clsCopy = { match_variance: "比赛波动（非研究缺陷）", execution_of_known_risk: "已知风险兑现", research_gap: "研究缺口" };
  const children = [
    node("h3", { text: "赛后复盘" }),
    node("p", {
      className: "ledger-note",
      text: `${clsCopy[hs.attribution_class] || hs.attribution_class || "—"}${hs.match ? (hs.match.partial ? " · 老格式归因：比分未结构化，见赛后证据" : ` · 比分 ${hs.match.final_score || "—"} · 赛果 ${OUTCOME_LABELS[hs.match.winning_outcome] || hs.match.winning_outcome || "—"} · 预测排序 ${(hs.match.decision_ranking || []).map((o) => OUTCOME_LABELS[o] || o).join(">") || "—"}`) : ""}`,
    }),
    hs.attribution_rationale ? node("p", { className: "ledger-note", text: hs.attribution_rationale }) : null,
  ];
  for (const e of hs.post_match_evidence || []) {
    children.push(node("details", {
      className: "event-evidence",
      children: [
        node("summary", { text: `${e.source_name || "来源"}（${e.source_type || "—"}）` }),
        node("p", { className: "ledger-note", text: e.claim || "—" }),
        e.reliability_note ? node("p", { className: "ledger-note", text: `可靠性：${e.reliability_note}` }) : null,
        e.url ? node("a", { text: "查看原文", attrs: { href: e.url, target: "_blank", rel: "noopener noreferrer" } }) : null,
      ],
    }));
  }
  const gaps = hs.missing_signal_candidates || [];
  if (gaps.length) {
    children.push(node("h4", { text: "赛前缺失信号" }));
    for (const g of gaps) {
      children.push(node("p", { className: "ledger-note", text: `· ${g.signal || "—"}：${g.description || "—"}` }));
    }
  }
  return node("section", { children });
}
function judgeDetailBlock(judge) {
  if (!judge) {
    return node("article", {
      className: "section-block judge-block",
      children: [
        node("h3", { text: "裁判评判" }),
        node("p", { className: "ledger-note", text: "该场次暂无裁判评判记录（未进入 Dual-Judge 流程）。" }),
      ],
    });
  }
  const children = [
    node("h3", { text: "裁判评判" }),
    node("p", {
      className: "ledger-note",
      text:
        (judge.status === "consistent" ? "双判一致" : judge.status === "disagreement" ? "双判分歧" : "单判") +
        (judge.label ? " · " + judge.label : "") +
        " · 评判案例 " + String(judge.case_count || 1) + " 个" +
        (judge.attribution_class ? " · 事后归因：" + judge.attribution_class : "") +
        (judge.attributed_at ? "（" + beijingTime(judge.attributed_at) + "）" : ""),
    }),
  ];
  if (judge.status === "disagreement") {
    children.push(judgeVerdictLine("judge-a", judge.judge_a));
    children.push(judgeVerdictLine("judge-b", judge.judge_b));
  } else {
    children.push(judgeVerdictLine("judge-a", judge.judge_a));
    if (judge.judge_b) children.push(judgeVerdictLine("judge-b", judge.judge_b));
  }
  if (judge.human_review) {
    children.push(
      judge.adjudicated
        ? node("p", {
            className: "ledger-note",
            text: "人工裁决：已完成" + (judge.adjudication_note ? " — " + judge.adjudication_note : ""),
          })
        : node("p", {
            className: "judge-pending-note",
            text: "🧑⚖️ 待人工裁决：双判分歧或低置信案例已升级 human-review，等待人工裁定。",
          }),
    );
  }
  return node("article", { className: "section-block judge-block", children });
}

async function renderResearchDetail(marketId, backRoute = null) {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取研究详情",
    "加载该场次全部研究记录与证据原文。",
    { code: "GET / RESEARCH DETAIL" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const data = await api(
      `/api/research/${encodeURIComponent(marketId)}`,
      activeRequest.signal,
    );
    // Issue #551: 裁判评判索引；失败时降级为“暂无记录”。
    let judgeRow = null;
    try {
      const judgeByMarket = await loadJudgeIndex(activeRequest.signal);
      judgeRow = judgeByMarket ? judgeByMarket.get(String(marketId)) : null;
    } catch (error) {
      if (error.name === "AbortError") return;
    }
    // i596: 赛后复盘（hindsight attribution）——失败降级不阻塞详情
    let hindsight = null;
    try {
      hindsight = await api(`/api/hindsight/${encodeURIComponent(marketId)}`, activeRequest.signal);
    } catch (error) {
      if (error.name === "AbortError") return;
    }
    const market = data.market;
    const back = node("button", { className: "command-action", text: "← 返回列表", attrs: { type: "button" } });
    back.addEventListener("click", () => { if (backRoute) { backRoute(); } else { renderResearch(); } });
    const summary = node("p", {
      className: "ledger-note",
      text: `${leagueLabel(market.league)} · ${market.title} · 开球 ${
        market.kickoff_at ? beijingTime(market.kickoff_at) : "—"
      } · 赛果 ${market.winning_outcome ? (OUTCOME_LABELS[market.winning_outcome] || market.winning_outcome) : "未结算"}`,
    });
    const detailBlocks = (data.assessments || []).map((row) => researchPhaseDetail({
      ...row.assessment,
      phase: row.phase,
      created_at: row.created_at,
    }));
    if (!detailBlocks.length) detailBlocks.push(
      node("p", { className: "ledger-note", text: "该场次没有研究记录。" })
    );
    detailBlocks.unshift(hindsightDetailBlock(hindsight));
    detailBlocks.unshift(judgeDetailBlock(judgeRow));
    app.replaceChildren(
      node("div", { className: "command-toolbar", children: [back] }),
      summary,
      ...detailBlocks,
    );
  } catch (error) {
    if (error.name === "AbortError") return;
    app.replaceChildren(emptyState(
      "研究详情暂时不可用",
      "请稍后重试或检查本地账本。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

function _predictionRerenderKeepScroll() {
  // i595: 翻页只刷列表、保持视口位置不跳顶
  const y = window.scrollY;
  const done = () => { window.scrollTo(0, y); };
  const p = renderPredictions();
  if (p && typeof p.then === "function") p.then(done, done); else done();
}
// ── #664: shadow 实验对照（predictions 页扩展，只读） ────────────────

function shadowActionBadge(action) {
  return statusBadge(
    SHADOW_ACTION_LABEL[action] || action || "—",
    action === "confirm" ? "completed" : (action === "abstain" ? "stop" : "review"),
  );
}

// #664: 单场 drill-in——/api/shadow/fixture/<id> 全部 attempt + 主臂 T-2 对照
async function _showShadowFixtureDrawer(fixtureId) {
  const wrap = document.createElement("div");
  let payload = null;
  try {
    payload = await api("/api/shadow/fixture/" + encodeURIComponent(fixtureId));
  } catch (error) {
    const note = document.createElement("p");
    note.className = "ledger-note";
    note.textContent = "同场对照读取失败：" + (error && error.message ? error.message : "unknown");
    wrap.append(note);
    _openSysDrawer("shadow 同场对照 · " + fixtureId, wrap);
    return;
  }
  if (!payload.found) {
    const note = document.createElement("p");
    note.className = "ledger-note";
    note.textContent = "该场无 shadow 决策记录。";
    wrap.append(note);
    _openSysDrawer("shadow 同场对照 · " + fixtureId, wrap);
    return;
  }
  const meta = document.createElement("p");
  meta.className = "ledger-note";
  meta.textContent = fixtureId + " · " + payload.decisions.length + " 条 shadow 决策（跨实验全部 attempt）";
  wrap.append(meta);
  wrap.append(dataTable(
    [
      { label: "实验", key: "exp" },
      { label: "attempt", key: "att" },
      { label: "判定", key: "action" },
      { label: "理由", key: "reason" },
      { label: "主臂每份", key: "t2r" },
      { label: "shadow 每份", key: "sr" },
      { label: "增量", key: "inc" },
      { label: "赛果", key: "settled" },
    ],
    (payload.decisions || []).map((d) => ({
      exp: d.experiment_key,
      att: String(d.attempt ?? "—"),
      action: shadowActionBadge(d.action),
      reason: (d.reason || "—").slice(0, 80),
      t2r: d.comparison ? (d.comparison.t2_return_per_share ?? "—") : "—",
      sr: d.comparison ? (d.comparison.shadow_return_per_share ?? "—") : "—",
      inc: d.comparison ? (d.comparison.incremental_per_share ?? "—") : "—",
      settled: d.settled_outcome || "未结算",
    })),
    "shadow 同场对照表（" + fixtureId + "）",
  ));
  if (payload.t2 && Object.keys(payload.t2).length) {
    const pre = document.createElement("pre");
    pre.className = "ledger-note";
    pre.style.whiteSpace = "pre-wrap";
    pre.style.fontSize = "11px";
    pre.textContent = "主臂 T-2 终决（每份 USDC）:\n" + JSON.stringify(payload.t2, null, 2);
    wrap.append(pre);
  }
  _openSysDrawer("shadow 同场对照 · " + fixtureId, wrap);
}

function shadowExperimentBlock(exp, decisions) {
  const rows = (decisions || []).filter(
    (d) => d.experiment_key === exp.experiment_key,
  );
  const cmp = exp.comparison;
  const progress = exp.progress || { n: 0, target: 30 };
  const finals = exp.final_by_action || {};
  const metrics = [
    metric("决策记录", String(exp.decisions_total ?? rows.length), "本页显示最近 " + rows.length + " 条"),
    metric(
      "覆盖场次",
      String(exp.fixtures_n ?? "—"),
      "终决：确认 " + (finals.confirm ?? 0) + " / 降级 " + (finals.downgrade ?? 0) + " / 弃权 " + (finals.abstain ?? 0),
    ),
    metric(
      "转正进度",
      progress.n + " / " + progress.target,
      progress.n >= progress.target ? "已达最小样本量" : "样本 <30，仅观察",
    ),
    metric(
      "增量合计（每份）",
      cmp ? cmp.incremental_sum : "—",
      cmp ? "USDC/份 · 可对照 " + cmp.compared_n + " 条" : "暂无可对照样本",
    ),
  ];
  if (cmp) {
    metrics.push(metric("主臂命中场增量", cmp.on_t2_hit.incremental_sum, "n=" + cmp.on_t2_hit.n + " · 降级成本"));
    metrics.push(metric("主臂失误场增量", cmp.on_t2_miss.incremental_sum, "n=" + cmp.on_t2_miss.n + " · 规避损失"));
  }
  const children = [
    sectionHeading(
      "实验 " + exp.experiment_key,
      "决策时点 " + (exp.decision_point || "—") + " · 来源 " +
        Object.entries(exp.by_source || {}).map(([k, v]) => k + " ×" + v).join(" / ") +
        " · 最近判定 " + (exp.latest_decided_at ? beijingTime(exp.latest_decided_at) : "—"),
    ),
    node("div", { className: "metric-grid", children: metrics }),
  ];
  if (rows.length) {
    const table = dataTable(
      [
        { label: "场次", key: "fx" },
        { label: "attempt", key: "att" },
        { label: "判定", key: "action" },
        { label: "理由", key: "reason" },
        { label: "缺口", key: "gaps" },
        { label: "来源", key: "src" },
        { label: "主臂每份", key: "t2r" },
        { label: "shadow 每份", key: "sr" },
        { label: "增量", key: "inc" },
        { label: "判定时间", key: "at" },
      ],
      rows.map((d) => ({
        fx: String(d.fixture_id || "—"),
        att: String(d.attempt ?? "—"),
        action: shadowActionBadge(d.action),
        reason: (d.reason || "—").slice(0, 60),
        gaps: Array.isArray(d.data_gaps) ? String(d.data_gaps.length) : "0",
        src: d.source || "—",
        t2r: d.comparison ? (d.comparison.t2_return_per_share ?? "—") : "—",
        sr: d.comparison ? (d.comparison.shadow_return_per_share ?? "—") : "—",
        inc: d.comparison ? (d.comparison.incremental_per_share ?? "—") : "—",
        at: beijingTime(d.decided_at),
      })),
      "实验 " + exp.experiment_key + " shadow 决策对照表",
    );
    children.push(table);
    // 行点击 → 同场对照抽屉（全部 attempt + 主臂 T-2）
    const body = table.querySelector("tbody");
    if (body) {
      [...body.querySelectorAll("tr")].forEach((tr, i) => {
        const record = rows[i];
        if (!record || !record.fixture_id) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", () => {
          _showShadowFixtureDrawer(String(record.fixture_id));
        });
      });
    }
  } else {
    children.push(emptyState(
      "等待首个 shadow 决策",
      "该实验已写入账本元数据但暂无可展示的决策行。",
      { code: "SHADOW / EMPTY" },
    ));
  }
  return node("div", { className: "page-stack", children });
}

function renderShadowExperiments(shadowData) {
  const children = [
    sectionHeading(
      "shadow 实验对照",
      "影子实验臂假设盈亏 vs 主臂 T-2 终决 · 实验按决策账本 lineage 前缀自动发现 · 只读",
    ),
  ];
  if (!shadowData) {
    children.push(emptyState(
      "shadow 实验数据暂时不可用",
      "影子决策账本读取失败，稍后重试；本页其余数据不受影响。",
      { code: "SHADOW / UNAVAILABLE", state: "error" },
    ));
    return node("section", { className: "section-block", children });
  }
  const experiments = shadowData.experiments || [];
  if (!experiments.length) {
    children.push(emptyState(
      "等待首个 shadow 决策",
      "任何按契约写影子决策账本的实验（决策时点 + 三态判定）会自动出现在这里。",
      { code: "SHADOW / EMPTY" },
    ));
    return node("section", { className: "section-block", children });
  }
  const decisions = shadowData.decisions || [];
  for (const exp of experiments) {
    children.push(shadowExperimentBlock(exp, decisions));
  }
  return node("section", { className: "section-block", children });
}

function renderPredictions() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取预测对照",
    "从本地只读账本加载预测排序与实际赛果。",
    { code: "GET / PREDICTIONS" },
  ));

  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    return (async () => {
      // #664: 主数据与 shadow 实验对照并行读取；shadow 失败不拖垮本页
      const [data, shadowData] = await Promise.all([
        api(`/api/predictions?offset=${predictionPageState.offset}&limit=${predictionPageState.limit}${predictionLeagueFilter ? "&league=" + encodeURIComponent(predictionLeagueFilter) : ""}`, activeRequest.signal),
        api("/api/shadow/experiments?limit=50", activeRequest.signal).catch((error) => {
          if (error && error.name === "AbortError") throw error;
          return null;
        }),
      ]);
      updateOperationsStrip(data);
      // 联赛下钻改为服务端过滤（?league=），rows 已过滤+分页；totalFiltered 即 data.total_runs
      const pageRows = data.rows || [];
      const totalFiltered = data.total_runs || 0;
      const rows = pageRows.map((row) => ({
        phase: PHASE_LABELS[row.phase] || row.phase,
        created: beijingTime(row.created_at),
        league: leagueLabel(row.league),
        title: row.title,
        _market: row.market_id,
        predicted: row.predicted_top ? (OUTCOME_LABELS[row.predicted_top] || row.predicted_top) : "—",
        actual: row.winning_outcome ? (OUTCOME_LABELS[row.winning_outcome] || row.winning_outcome) : "未结算",
        strategy: row.strategy_id ? strategyShort(row.strategy_id) : "—",
        hit: row.hit === null || row.hit === undefined
          ? "—"
          : statusBadge(row.hit ? "命中" : "未命中", row.hit ? "completed" : "blocked"),
      }));
      const phaseMetrics = [
        metric("总样本（已结算）", String(data.sample_count ?? "—"), `命中 ${data.hit_count ?? "—"} 次`),
        metric("总体命中率", percentage(data.hit_rate), data.sample_count < 30 ? "样本 <30，仅观察" : ""),
        ...["T24", "T2"].map((phase) => {
          const entry = (data.by_phase || []).find((item) => item.phase === phase);
          return metric(
            `${PHASE_LABELS[phase]} 命中率`,
            entry ? percentage(entry.hit_rate) : "—",
            entry ? `样本 ${entry.sample_count} · 命中 ${entry.hit_count}` : "无样本",
          );
        }),
        metric("未结算（已预测）", String(data.unresolved_count ?? 0), "等待赛果"),
        metric("无预测排序", String(data.no_prediction_count ?? 0), "未计入命中率"),
      ];
      app.replaceChildren(
        node("div", {
          className: "command-toolbar",
          children: [node("p", { text: "只读复盘：预测首位 vs 实际赛果。" }), manualRefreshControl(() => renderPredictions())],
        }),
        node("div", { className: "metric-grid", children: phaseMetrics }),
        (data.by_league || []).length
          ? dataTable(
              [
                { label: "联赛", key: "league" },
                { label: "阶段", key: "phase" },
                { label: "样本", key: "sample" },
                { label: "命中", key: "hit" },
                { label: "命中率", key: "hitRate" },
              ],
              (data.by_league || []).map((item) => ({
                league: leagueLabel(item.league),
                phase: PHASE_LABELS[item.phase] || item.phase,
                sample: String(item.sample_count),
                hit: String(item.hit_count),
                hitRate: percentage(item.hit_rate),
              })),
              "按联赛分组命中率",
            )
          : emptyState("暂无联赛聚合", "结算后显示。", { code: "PREDICT / LEAGUE EMPTY" }),
        rows.length
          ? dataTable(
              [
                { label: "阶段", key: "phase" },
                { label: "研究时间", key: "created" },
                { label: "联赛", key: "league" },
                { label: "场次", key: "title" },
                { label: "策略", key: "strategy" },
                { label: "预测首位", key: "predicted" },
                { label: "实际结果", key: "actual" },
                { label: "命中", key: "hit" },
              ],
              rows,
              "预测 vs 结果明细表",
            )
          : emptyState("暂无预测记录", "研究记录保存后显示。", { code: "PREDICT / EMPTY" }),
        // PREDICTION-PAGER (i595): 分页控件
        node("div", {
          className: "command-toolbar",
          children: [
            node("button", {
              className: "command-action",
              text: "上一页",
              attrs: { type: "button", disabled: predictionPageState.offset <= 0 ? "" : undefined },
            }),
            node("p", {
              text: `第 ${predictionPageState.offset / predictionPageState.limit + 1} 页 / 共 ${
                Math.max(1, Math.ceil(totalFiltered / predictionPageState.limit))
              } 页（${totalFiltered} 条${predictionLeagueFilter ? " · " + leagueLabel(predictionLeagueFilter) + " 过滤" : "去重"}记录）`,
            }),
            node("button", {
              className: "command-action",
              text: "下一页",
              attrs: { type: "button", disabled: predictionPageState.offset + predictionPageState.limit >= totalFiltered ? "" : undefined },
            }),
          ],
        }),
        // #664: shadow 实验对照（predictions 页扩展；行点击开同场对照抽屉）
        renderShadowExperiments(shadowData),
      );
      // PR #557 P2-2: predictions payload is bounded now, but the data only
      // changes after settlement; a slow 5-minute auto refresh is enough.
      // i603-lifecycle: 预测明细行点击 → 比赛生命周期视图
      const detailTables = [...app.querySelectorAll("table")].filter(
        (t) => (t.querySelector("caption")?.textContent || "").includes("明细"),
      );
      for (const dt of detailTables) {
        const trs = [...dt.querySelectorAll("tbody tr")];
        trs.forEach((tr, i) => {
          const r = pageRows[i];
          if (!r || !r.market_id) return;
          tr.classList.add("row-link");
          tr.addEventListener("click", () => {
            window.location.hash = "#/match-lifecycle/" + encodeURIComponent(r.market_id);
          });
        });
      }

      // 联赛汇总行下钻——点联赛行过滤明细（再点取消过滤）
      const leagueTables = [...app.querySelectorAll("table")].filter(
        (t) => (t.querySelector("caption")?.textContent || "").includes("联赛") && !(t.querySelector("caption")?.textContent || "").includes("明细"),
      );
      for (const lt of leagueTables) {
        for (const tr of lt.querySelectorAll("tbody tr")) {
          tr.classList.add("row-link");
          const cell0 = tr.querySelector("td");
          const c0 = cell0 ? cell0.textContent.trim().split(" ").pop() : "";
          if (predictionLeagueFilter && predictionLeagueFilter === c0) tr.classList.add("row-selected");
          tr.addEventListener("click", () => {
            const leagueCell = tr.querySelector("td");
            const raw = leagueCell ? leagueCell.textContent.trim() : "";
            const code = raw.split(" ").pop();
            predictionLeagueFilter = predictionLeagueFilter === code ? null : code;
            predictionPageState.offset = 0;
            _predictionRerenderKeepScroll();
          });
        }
      }
      // PREDICTION-PAGER: 按钮与整行点击绑定
      const pagerButtons = app.querySelectorAll(".command-toolbar .command-action");
      if (pagerButtons.length >= 2) {
        pagerButtons[pagerButtons.length - 2].addEventListener("click", () => {
          predictionPageState.offset = Math.max(0, predictionPageState.offset - predictionPageState.limit);
          _predictionRerenderKeepScroll();
        });
        pagerButtons[pagerButtons.length - 1].addEventListener("click", () => {
          predictionPageState.offset += predictionPageState.limit;
          _predictionRerenderKeepScroll();
        });
      }
      // i595: 整行可点进研究详情——仅明细表行（汇总表不可点；此前全局 tbody 索引错配致汇总可点/明细后半失效）
      const detailTable = [...app.querySelectorAll("table")].find((t) =>
        (t.querySelector("caption")?.textContent || "").includes("预测 vs 结果明细表"));
      const detailTrs = detailTable ? [...detailTable.querySelectorAll("tbody tr")] : [];
      // PREDICTION-V2: 绑定用页面实际渲染的 pageRows（过滤/分页切片），此前用 data.rows 导致错位
      pageRows.forEach((row, i) => {
        const tr = detailTrs[i];
        if (!tr || !row.market_id) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button, a, details")) return;
          renderResearchDetail(String(row.market_id), renderPredictions);
        });
      });
      scheduleRefresh(renderPredictions, 300_000);
    })();
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "预测数据暂时不可用",
      "请稍后重试或检查本地账本。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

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

// ---- 系统运行 (Issue #556 module 6 P2) ----


function automationStatusBadge(status) {
  return statusBadge(
    AUTOMATION_STATUS_COPY[status] || status,
    AUTOMATION_STATUS_DATA[status] || "unknown",
  );
}

function delegationStatusBadge(status) {
  return statusBadge(
    DELEGATION_STATUS_COPY[status] || status,
    status === "completed_valid" ? "completed" : (status === "spawned" ? "unknown" : "blocked"),
  );
}

function elapsedText(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  const numeric = Number(seconds);
  if (!Number.isFinite(numeric)) return "—";
  if (numeric < 60) return `${numeric.toFixed(0)} 秒`;
  if (numeric < 3600) return `${(numeric / 60).toFixed(1)} 分`;
  return `${(numeric / 3600).toFixed(1)} 时`;
}

function scopeSummary(scopeKey) {
  if (!scopeKey) return "—";
  return scopeKey.length > 48 ? `${scopeKey.slice(0, 48)}…` : scopeKey;
}

// 降级链高亮：requested 与 effective 不一致（或 fallback_used）时整格标黄，
// 一眼看出 kimi→GLM 类降级。
function modelPairCells(row) {
  const degraded = Boolean(
    row.fallback_used
      || (row.requested_model && row.effective_model && row.requested_model !== row.effective_model),
  );
  const mark = degraded ? " ⚠" : "";
  const requested = node("span", {
    text: `${row.requested_model || "—"}${mark}`,
  });
  if (degraded) requested.className = "model-degraded";
  const effective = node("span", {
    text: row.effective_model || "—",
  });
  if (degraded) effective.className = "model-degraded";
  return { requested, effective, degraded };
}

function fallbackDetail(row) {
  if (!row.fallback_used) return "—";
  const layer = row.fallback_layer || "unknown";
  const reason = row.fallback_reason ? ` · ${row.fallback_reason}` : "";
  return `${layer}${reason}`;
}

function pagerToolbar(state, total, limit, onPrev, onNext, label) {
  const pager = node("div", {
    className: "command-toolbar",
    children: [
      node("button", {
        className: "command-action",
        text: "上一页",
        attrs: { type: "button", disabled: state.offset <= 0 ? "" : undefined },
      }),
      node("p", {
        text: `第 ${Math.floor(state.offset / limit) + 1} 页 / 共 ${
          Math.max(1, Math.ceil(total / limit))
        } 页（${label} ${total} 条）`,
      }),
      node("button", {
        className: "command-action",
        text: "下一页",
        attrs: { type: "button", disabled: state.offset + limit >= total ? "" : undefined },
      }),
    ],
  });
  const [prevButton, , nextButton] = [...pager.children];
  prevButton.addEventListener("click", onPrev);
  nextButton.addEventListener("click", onNext);
  return pager;
}

async function renderSystem() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取系统运行数据",
    "加载自动化时间线、模型委派轨迹与 cron 清单（全部只读）。",
    { code: "GET / SYSTEM" },
  ));
  await renderSystemAutomation();
}

async function renderSystemAutomation() {
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const params = new URLSearchParams();
    if (systemPageState.kind) params.set("kind", systemPageState.kind);
    if (systemPageState.status) params.set("status", systemPageState.status);
    params.set("offset", String(systemPageState.offset));
    params.set("limit", String(systemPageState.limit));
    const data = await api(`/api/automation?${params}`, activeRequest.signal);
    updateOperationsStrip({ ...data, freshness: "fresh", next_automation_at: null });

    const [delegations, cron, diagnosticsData, gatewayCron] = await Promise.all([
      api("/api/delegations?limit=50&offset=" + String(delegationsPageState.offset), activeRequest.signal).catch(() => null),
      api("/api/cron", activeRequest.signal).catch(() => null),
      api("/api/diagnostics", activeRequest.signal).catch(() => null),
      api("/api/cron-gateway?limit=30", activeRequest.signal).catch(() => null),
    ]);

    // --- 子区0：诊断与健康（原「诊断与恢复」页合并而来）---
    const diagnosticsSection = diagnosticsData
      ? node("section", {
          className: "section-block",
          children: [
            sectionHeading("诊断与健康", "未解决阻断、最近恢复与健康检查（原「诊断与恢复」页合并）", { id: "system-diagnostics-heading" }),
            node("div", {
              className: "metric-grid",
              children: [
                metric("未解决阻断", String(diagnosticsData.open_items?.length ?? 0), "出事时这里非零"),
                metric("最近恢复", String(diagnosticsData.recently_resolved?.length ?? 0), "已 resolve 的诊断"),
                metric("健康检查", String(diagnosticsData.health?.length ?? 0), "对账与健康项"),
              ],
            }),
            ...(diagnosticsData.open_items || []).slice(0, 5).map((item) =>
              node("p", { className: "ledger-note", text: "⚠ " + (item.title || item.code || item.id) }),
            ),
          ],
        })
      : null;

    // --- 子区1：自动化运行时间线（含失败红标 + 过滤）---
    const automationSection = node("section", {
      className: "section-block",
      children: [
        sectionHeading(
          "自动化运行时间线",
          "交易系统内部 T-2 调度器账本（非网关定时任务）：base = 每 12 小时基础巡检（全市场扫描）；t2 = 每场比赛 T-2 复核（开球前 2 小时的单场执行）。missed = fail-closed 未执行。",
          { id: "system-automation-heading" },
        ),
        node("div", {
          className: "command-toolbar",
          children: [
            node("select", {
              className: "command-action",
              attrs: { "aria-label": "按 kind 过滤" },
              children: [
                node("option", { text: "全部类型", attrs: { value: "" } }),
                node("option", { text: "基础巡检 base", attrs: { value: "base" } }),
                node("option", { text: "T-2复核 t2", attrs: { value: "t2" } }),
              ],
            }),
            node("select", {
              className: "command-action",
              attrs: { "aria-label": "按状态过滤" },
              children: [
                node("option", { text: "全部状态", attrs: { value: "" } }),
                ...["completed", "failed", "missed", "running", "scheduled"].map((value) =>
                  node("option", { text: AUTOMATION_STATUS_COPY[value], attrs: { value } })),
              ],
            }),
            manualRefreshControl(() => renderSystemAutomation()),
          ],
        }),
        pagerToolbar(
          systemPageState,
          data.total_runs,
          systemPageState.limit,
          () => {
            systemPageState.offset = Math.max(0, systemPageState.offset - systemPageState.limit);
            renderSystemAutomation();
          },
          () => {
            systemPageState.offset += systemPageState.limit;
            renderSystemAutomation();
          },
          "运行",
        ),
        (data.rows || []).length
          ? dataTable(
              [
                { label: "状态", key: "statusBadge" },
                { label: "kind", key: "kind" },
                { label: "计划时间", key: "scheduled" },
                { label: "开始", key: "started" },
                { label: "完成", key: "completed" },
                { label: "耗时", key: "elapsed" },
                { label: "失败次数", key: "failures" },
                { label: "scope 摘要", key: "scope" },
              ],
              (data.rows || []).map((row) => ({
                statusBadge: automationStatusBadge(row.status),
                kind: row.kind,
                scheduled: beijingTime(row.scheduled_for),
                started: row.started_at ? beijingTime(row.started_at) : "—",
                completed: row.completed_at ? beijingTime(row.completed_at) : "—",
                elapsed: elapsedText(row.elapsed_seconds),
                failures: row.failure_count === 0 ? "0" : String(row.failure_count),
                scope: scopeSummary(row.scope_key),
              })),
              "自动化运行时间线",
            )
          : emptyState("暂无自动化运行", "无匹配记录。", { code: "AUTOMATION / EMPTY" }),
        (data.last_7_days || []).length
          ? dataTable(
              [
                { label: "kind", key: "kind" },
                { label: "近7天运行", key: "runs" },
                { label: "完成", key: "completed" },
                { label: "失败", key: "failed" },
                { label: "fail-closed", key: "failClosed" },
              ],
              (data.last_7_days || []).map((item) => ({
                kind: item.kind,
                runs: String(item.window_runs),
                completed: String(item.window_completed),
                failed: String(item.window_failures),
                failClosed: String(item.window_fail_closed),
              })),
              "按 kind 近 7 天聚合",
            )
          : null,
      ],
    });
    const [kindSelect, statusSelect] = [...automationSection.querySelectorAll("select")];
    // i556-sysdetail: automation row click -> drawer detail
    for (const t of automationSection.querySelectorAll("table")) {
      if ((t.querySelector("caption") || {}).textContent !== "自动化运行时间线") continue;
      const trs = [...t.querySelectorAll("tbody tr")];
      const rows = data.rows || [];
      trs.forEach((tr, i) => {
        const row = rows[i];
        if (!row) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button, a, select")) return;
          window.location.hash = "#/automation-run/" + encodeURIComponent(row.id);
        });
      });
    }
    kindSelect.value = systemPageState.kind;
    statusSelect.value = systemPageState.status;
    kindSelect.addEventListener("change", () => {
      systemPageState.kind = kindSelect.value;
      systemPageState.offset = 0;
      renderSystemAutomation();
    });
    statusSelect.addEventListener("change", () => {
      systemPageState.status = statusSelect.value;
      systemPageState.offset = 0;
      renderSystemAutomation();
    });

    const children = [diagnosticsSection, automationSection].filter(Boolean);

    // --- 子区2：模型委派轨迹 ---
    if (delegations) {
      const cards = node("div", {
        className: "metric-grid",
        children: [
          metric("委派总数", String(delegations.total_delegations ?? 0), `${(delegations.sources || []).length} 个轨迹文件`),
          metric("有效完成率", percentage(delegations.completed_valid_rate), `completed_valid ${delegations.completed_valid_count ?? 0} 条 · 分母含运行中`),
          metric("降级次数", String(delegations.fallback_count ?? 0), "fallback_used=true"),
          ...((delegations.by_status || []).slice(0, 3)).map((item) =>
            metric(
              `终态 · ${DELEGATION_STATUS_COPY[item.status] || item.status}`,
              String(item.count),
              "",
            )),
          ...((delegations.by_phase || []).slice(0, 3)).map((item) =>
            metric(
              `阶段 · ${item.phase}`,
              String(item.count),
              `有效完成率 ${percentage(item.completed_valid_rate)} · 降级 ${item.fallback_count}`,
            )),
        ],
      });
      const rows = (delegations.rows || []).map((row) => {
        const cells = modelPairCells(row);
        return {
          status: delegationStatusBadge(row.status),
          phase: row.phase,
          started: row.started_at ? beijingTime(row.started_at) : "—",
          requested: cells.requested,
          effective: cells.effective,
          fallback: fallbackDetail(row),
          elapsed: elapsedText(row.elapsed_seconds),
          validation: row.validation_result || "—",
        };
      });
      children.push(node("section", {
        className: "section-block",
        children: [
          sectionHeading("模型调用轨迹", "requested vs effective 模型对照；⚠ 标记降级链（如 kimi→GLM）。", { id: "system-delegations-heading" }),
          cards,
          (delegations.skipped_sources || []).length
            ? node("p", {
                className: "ledger-note",
                text: `数据缺失：${(delegations.skipped_sources || []).join("；")}`,
              })
            : null,
          rows.length
            ? dataTable(
                [
                  { label: "终态", key: "status" },
                  { label: "阶段", key: "phase" },
                  { label: "开始时间", key: "started" },
                  { label: "请求模型", key: "requested" },
                  { label: "实际模型", key: "effective" },
                  { label: "降级", key: "fallback" },
                  { label: "耗时", key: "elapsed" },
                  { label: "验证", key: "validation" },
                ],
                rows,
                "模型调用轨迹表",
              )
            : emptyState("暂无委派记录", "delegations JSONL 为空或缺失。", { code: "DELEGATE / EMPTY" }),
          (rows.length
            ? node("div", {
                className: "command-toolbar",
                children: [
                  node("button", { className: "command-action", text: "上一页",
                    attrs: { type: "button", disabled: delegationsPageState.offset <= 0 ? "" : undefined } }),
                  node("p", { text: (Math.floor(delegationsPageState.offset / delegationsPageState.limit) + 1) + " / " + Math.max(1, Math.ceil((delegations.total_delegations || 0) / delegationsPageState.limit)) + " 页（" + (delegations.total_delegations || 0).toLocaleString() + " 条）" }),
                  node("button", { className: "command-action", text: "下一页",
                    attrs: { type: "button", disabled: delegationsPageState.offset + delegationsPageState.limit >= (delegations.total_delegations || 0) ? "" : undefined } }),
                ],
              })
            : null),
          (delegations.by_model_pair || []).length
            ? dataTable(
                [
                  { label: "请求模型", key: "requested" },
                  { label: "实际模型", key: "effective" },
                  { label: "次数", key: "count" },
                ],
                (delegations.by_model_pair || []).map((item) => ({
                  requested: item.requested_model,
                  effective: item.effective_model,
                  count: String(item.count),
                })),
                "模型对照聚合",
              )
            : null,
        ],
      }));
    } else {
      children.push(node("section", {
        className: "section-block",
        children: [
          sectionHeading("模型调用轨迹", "", { id: "system-delegations-heading" }),
          emptyState("委派数据暂时不可用", "delegations JSONL 读取失败。", { code: "DELEGATE / UNAVAILABLE", state: "error" }),
        ],
      }));
    }

    // i556-sysdetail: gateway live cron jobs (all automations)
    if (gatewayCron && gatewayCron.available) {
      const gwJobs = (gatewayCron.jobs || []).slice();
      children.push(node("section", {
        className: "section-block",
        children: [
          sectionHeading("定时任务 (live) · " + gwJobs.length + " 个任务", "所有网关任务(含复盘/judge/进化/ingest)的上次下次运行与连续错误；点行看详情"),
          dataTable(
            [
              { label: "名称", key: "name" },
              { label: "状态", key: "st" },
              { label: "上次运行", key: "last" },
              { label: "下次运行", key: "next" },
              { label: "连续错误", key: "errs" },
            ],
            gwJobs.map((j) => ({
              name: j.name + (j.enabled ? "" : " (已停)"),
              st: j.last_run_status || "—",
              last: j.last_run_at ? beijingTime(j.last_run_at) : "—",
              next: j.next_run_at ? beijingTime(j.next_run_at) : "—",
              errs: String(j.consecutive_errors ?? 0),
            })),
            "网关定时任务 (live)",
          ),
        ],
      }));
    }
        // --- 子区3：cron 定时任务全景 ---
    if (cron) {
      const missing = cron.source !== "ok";
      children.push(node("section", {
        className: "section-block",
        children: [
          sectionHeading("cron 定时任务全景", cron.note || "manifest 静态清单；上次/下次运行为网关运行态，待接线。", { id: "system-cron-heading" }),
          missing
            ? node("p", {
                className: "ledger-note",
                text: `数据缺失：${cron.note || "manifest 文件不存在"}`,
              })
            : null,
          (cron.jobs || []).length
            ? dataTable(
                [
                  { label: "名称", key: "name" },
                  { label: "schedule", key: "expr" },
                  { label: "时区", key: "tz" },
                  { label: "投递频道", key: "channel" },
                  { label: "投递目标", key: "target" },
                  { label: "上次运行", key: "lastRun" },
                  { label: "下次运行", key: "nextRun" },
                  { label: "数据来源", key: "source" },
                ],
                (cron.jobs || []).map((job) => ({
                  name: job.name,
                  expr: job.schedule_expr || "—",
                  tz: job.schedule_tz || "—",
                  channel: job.delivery_channel || "—",
                  target: job.delivery_target ? `${job.delivery_channel || "discord"}:${job.delivery_target}` : "—",
                  lastRun: "网关运行时 · 待接线",
                  nextRun: "网关运行时 · 待接线",
                  source: "仓库 manifest（静态）",
                })),
                "cron 定时任务清单",
              )
            : emptyState("暂无 cron 清单", missing ? "manifest 文件缺失。" : "manifest 无 job 条目。", { code: "CRON / EMPTY" }),
        ],
      }));
    }

    // i556-systabs: tab strip + section filtering
    const tabParam = new URLSearchParams(window.location.hash.split("?")[1] || "").get("tab");
    if (tabParam) systemPageTab = tabParam;
    const systemTabs = [
      { key: "jobs", label: "定时任务 (live)" },
      { key: "runs", label: "自动化运行" },
      { key: "delegations", label: "模型轨迹" },
      { key: "manifest", label: "cron 清单 (仓库)" },
    ];
    const tabStrip = node("div", {
      className: "paper-strategy-chips system-tab-strip",
      attrs: { role: "tablist", "aria-label": "系统运行分区切换" },
      children: systemTabs.map((t) => {
        const chip = node("button", {
          className: "strategy-chip paper-strategy-chip system-tab-chip",
          text: t.label,
          attrs: {
            type: "button",
            role: "tab",
            "aria-selected": systemPageTab === t.key ? "true" : "false",
          },
        });
        chip.addEventListener("click", () => {
          systemPageTab = t.key;
          renderSystemAutomation();
        });
        return chip;
      }),
    });
    const tabOf = (section) => {
      const h = (section && section.querySelector && section.querySelector("h2, h3")) || {};
      const text = (h.textContent || "") + " " + ((section && section.textContent) || "").slice(0, 200);
      if (text.includes("模型调用轨迹") || text.includes("模型对照")) return "delegations";
      if (text.includes("自动化运行时间线")) return "runs";
      if (text.includes("cron 定时任务清单") || text.includes("manifest")) return "manifest";
      return "jobs";
    };
    const visible = children.filter((c) => c && tabOf(c) === systemPageTab);
    app.replaceChildren(tabStrip, ...visible);
    
        // i556-sysdetail: delegation row click -> drawer detail (model I/O)
    for (const t of app.querySelectorAll("table")) {
      if ((t.querySelector("caption") || {}).textContent !== "模型调用轨迹表") continue;
      const trs = [...t.querySelectorAll("tbody tr")];
      const rows = (delegations.rows || []).slice(0, 50);
      trs.forEach((tr, i) => {
        const row = rows[i];
        if (!row) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button, a, select")) return;
          window.location.hash = "#/delegation/" + encodeURIComponent(row.task_id);
        });
      });
    }
    // i556-sysdetail: cron job row click -> drawer (manifest detail)
    for (const t of app.querySelectorAll("table")) {
      if ((t.querySelector("caption") || {}).textContent !== "cron 定时任务清单") continue;
      const trs = [...t.querySelectorAll("tbody tr")];
      const jobs = (cron.jobs || []).slice(0, 100);
      trs.forEach((tr, i) => {
        const job = jobs[i];
        if (!job) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button, a, select")) return;
          window.location.hash = "#/cron-job/" + encodeURIComponent(job.job_id);
        });
      });
    }


    // i556: delegations pager
    {
      const dBtns = [...app.querySelectorAll(".command-action")].filter((b) => b.textContent === "上一页" || b.textContent === "下一页");
      const dPrev = dBtns.find((b) => b.textContent === "上一页");
      const dNext = dBtns.find((b) => b.textContent === "下一页");
      if (dPrev) dPrev.addEventListener("click", () => {
        delegationsPageState.offset = Math.max(0, delegationsPageState.offset - delegationsPageState.limit);
        renderSystemAutomation();
      });
      if (dNext) dNext.addEventListener("click", () => {
        delegationsPageState.offset += delegationsPageState.limit;
        renderSystemAutomation();
      });
    }
    // i556-sysdetail: gateway cron rows clickable -> full page
    if (gatewayCron && gatewayCron.available) {
      for (const t of app.querySelectorAll("table")) {
        if ((t.querySelector("caption") || {}).textContent !== "网关定时任务 (live)") continue;
        const trs = [...t.querySelectorAll("tbody tr")];
        const jobs = (gatewayCron.jobs || []).slice();
        trs.forEach((tr, i) => {
          const job = jobs[i];
          if (!job) return;
          tr.classList.add("row-link");
          tr.addEventListener("click", (event) => {
            if (event.target.closest("button, a, select")) return;
            window.location.hash = "#/cron-job/" + encodeURIComponent(job.job_id);
          });
        });
      }
    }
    // 数据更新频率低（自动化事件/委派落盘均为分钟级以上），5 分钟刷新。
    scheduleRefresh(renderSystem, 300_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    dataFreshness.dataset.state = "unavailable";
    dataFreshness.textContent = freshnessCopy.unavailable;
    app.replaceChildren(emptyState(
      "系统运行数据暂时不可用",
      "请稍后重试或检查本地账本与数据文件；本页不会执行任何写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}

// ---- issue #597: 体育数据资产（football.db 只读可视化） ----

const PROVIDER_LABELS = {
  "football-data": "Football-Data（赛果/stats CSV）",
  "football-data-fixtures": "Football-Data（fixtures.csv 赛程）",
  understat: "Understat（xG）",
  "computed-elo": "computed-elo（本地 Elo 重放）",
  clubelo: "ClubElo（官方 Elo）",
  espn: "ESPN（欧战补源）",
  "api-football": "API-Football（付费通道）",
};

function stalenessLabel(days) {
  if (days <= 0) return "今日有更新";
  if (days === 1) return "断供 1 天";
  return `断供 ${days} 天`;
}

function providerCard(provider) {
  // 断供 provider 用 stop 状态（红色）直观显示 —— understat/elo 一眼可见
  const label = PROVIDER_LABELS[provider.provider] || provider.provider;
  const children = [
    node("h3", { className: "metric__label", text: label }),
    node("p", {
      className: "metric__value",
      text: stalenessLabel(provider.staleness_days),
      attrs: { "data-status": provider.health },
    }),
    node("p", {
      className: "metric__meta",
      text: `观测 ${provider.observations.toLocaleString()} · 最新 ${beijingTime(provider.latest_fetched_at)}`,
    }),
    node("p", {
      className: "metric__meta",
      text: `近7天 +${provider.delta_7d} · 近30天 +${provider.delta_30d}`,
    }),
  ];
  return node("article", {
    className: "metric",
    attrs: { "data-health": provider.health },
    children,
  });
}

function providerGrid(providers) {
  // SPORTS-PROVIDER-FILTER: 点击数据源卡片过滤采集明细（再点取消）
  return node("div", {
    className: "metric-grid",
    children: providers.map(providerCard),
  });
}

function sportsPager(kind, data, onFlip, pageState) {
  // SPORTS-PAGINATED: 通用翻页控件（fixtures / observations 共用）
  const total = data.total || 0;
  const pageNum = Math.floor(pageState.offset / pageState.limit) + 1;
  const pageCount = Math.max(1, Math.ceil(total / pageState.limit));
  const pager = node("div", {
    className: "command-toolbar",
    children: [
      node("button", {
        className: "command-action",
        text: "上一页",
        attrs: { type: "button", disabled: pageState.offset <= 0 ? "" : undefined },
      }),
      node("p", {
        text: `第 ${pageNum} 页 / 共 ${pageCount} 页（${total.toLocaleString()} 条 · ${kind === "fixtures" ? "赛程" : "观测"}）`,
      }),
      node("button", {
        className: "command-action",
        text: "下一页",
        attrs: { type: "button", disabled: pageState.offset + pageState.limit >= total ? "" : undefined },
      }),
    ],
  });
  const [prevBtn, , nextBtn] = [...pager.children];
  prevBtn.addEventListener("click", () => {
    pageState.offset = Math.max(0, pageState.offset - pageState.limit);
    onFlip();
  });
  nextBtn.addEventListener("click", () => {
    pageState.offset += pageState.limit;
    onFlip();
  });
  return pager;
}

function sportsObservationsTable(items) {
  return dataTable(
    [
      { label: "数据源", key: "provider" },
      { label: "实体类型", key: "entityType" },
      { label: "实体", key: "entityId" },
      { label: "特征", key: "featureKey" },
      { label: "观测时间", key: "observedAt" },
      { label: "采集时间", key: "fetchedAt" },
    ],
    items.map((o) => ({
      provider: o.provider || "—",
      entityType: o.entity_type || "—",
      entityId: (o.entity_id || "—").slice(0, 32),
      featureKey: o.feature_key || "—",
      observedAt: beijingTime(o.observed_at),
      fetchedAt: beijingTime(o.fetched_at),
    })),
    "采集观测明细表",
  );
}

function rerenderSportsKeepScroll() {
  const y = window.scrollY;
  const done = () => { window.scrollTo(0, y); };
  const pr = renderSportsData();
  if (pr && typeof pr.then === "function") pr.then(done, done); else done();
}
function _openSportsDrawer(titleText, bodyNode) {
  // SPORTS-DRAWER: right-side slide-in drawer (replaces bottom panel)
  let drawer = document.getElementById("sports-drawer");
  let scrim = document.getElementById("sports-drawer-scrim");
  if (!drawer) {
    scrim = document.createElement("div");
    scrim.id = "sports-drawer-scrim";
    scrim.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,0.35);z-index:70";
    scrim.addEventListener("click", () => { drawer.style.display = "none"; scrim.style.display = "none"; });
    document.body.append(scrim);
    drawer = document.createElement("aside");
    drawer.id = "sports-drawer";
    drawer.style.cssText = "position:fixed;top:0;right:0;bottom:0;width:min(88vw,420px);background:var(--bg,#fff);z-index:75;overflow-y:auto;padding:16px;box-shadow:-4px 0 16px rgba(0,0,0,0.25);display:none";
    const closeBtn = document.createElement("button");
    closeBtn.className = "command-action";
    closeBtn.textContent = "x 关闭";
    closeBtn.addEventListener("click", () => { drawer.style.display = "none"; scrim.style.display = "none"; });
    drawer.append(closeBtn);
    document.body.append(drawer);
  }
  drawer.querySelectorAll(".drawer-content").forEach((n) => n.remove());
  const title = document.createElement("h3");
  title.className = "drawer-content";
  title.textContent = titleText;
  drawer.append(title);
  bodyNode.classList.add("drawer-content");
  drawer.append(bodyNode);
  drawer.style.display = "block";
  scrim.style.display = "block";
}

function _showObservationDetail(detail) {
  let valueText = "";
  if (detail.value_json) {
    try { valueText = JSON.stringify(JSON.parse(detail.value_json), null, 2); }
    catch (e) { valueText = String(detail.value_json); }
  }
  const code = document.createElement("pre");
  code.style.whiteSpace = "pre-wrap";
  code.style.fontSize = "12px";
  code.textContent = detail.provider + " / " + detail.feature_key + " / " + detail.entity_type + ":" + detail.entity_id + String.fromCharCode(10) + detail.observed_at + " | " + detail.fetched_at + " | " + detail.source_status + String.fromCharCode(10,10) + (valueText || "(no value)");
  _openSportsDrawer("采集详细", code);
}

async function _showFixtureDetail(fixtureId) {
  // SPORTS-DRAWER: fixture saturation view - all observations linked to this match
  try {
    const d = await api("/api/football/fixture/" + encodeURIComponent(fixtureId));
    if (!d.found) return;
    const wrap = document.createElement("div");
    const meta = document.createElement("p");
    meta.className = "ledger-note";
    meta.textContent = fixtureId + String.fromCharCode(10) + "kickoff: " + (d.kickoff_at || "-") + " season: " + (d.season || "-");
    wrap.append(meta);
    // i597-e: observations grouped by role (pre-match evidence / post-match answer)
    const groups = { prematch: [], answer: [], other: [] };
    for (const o of d.observations || []) {
      groups[o.role || "other"].push(o);
    }
    const groupMeta = {
      prematch: { title: "赛前证据（预测输入）", desc: "冻结前可得：Elo / 赛前 forecast 等，进入 T-24 研究与特征快照" },
      answer: { title: "赛后答案（评分标签）", desc: "final_score / xG，赛后才存在：回测打分与飞轮的原材料" },
      other: { title: "other", desc: "" },
    };
    const list = document.createElement("div");
    for (const gk of ["prematch", "answer", "other"]) {
      const items = groups[gk];
      if (!items.length) continue;
      const gh = document.createElement("h4");
      gh.textContent = groupMeta[gk].title + " · " + items.length + " 条";
      const gd = document.createElement("p");
      gd.className = "ledger-note";
      gd.textContent = groupMeta[gk].desc;
      list.append(gh, gd);
      for (const o of items) {
        const item = document.createElement("details");
        const sum = document.createElement("summary");
        const sideLabel = o.side === "home" ? " [主队]" : o.side === "away" ? " [客队]" : "";
        const fetchNote = o.fetch_count > 1 ? " · " + o.fetch_count + " 次采集(重复已折叠)" : "";
        sum.textContent = o.provider + " · " + o.entity_type + (sideLabel ? sideLabel : "") + " · " + o.feature_key + fetchNote + " (" + (o.source_status || "-") + ")";
        item.append(sum);
        const val = document.createElement("pre");
        val.style.whiteSpace = "pre-wrap";
        val.style.fontSize = "12px";
        let vt = o.value_json || "(no value)";
        try { vt = JSON.stringify(JSON.parse(o.value_json), null, 2); } catch (e) {}
        val.textContent = vt;
        item.append(val);
        list.append(item);
      }
    }
    if (!(d.observations || []).length) {
      const empty = document.createElement("p");
      empty.className = "ledger-note";
      empty.textContent = "(no linked observations)";
      list.append(empty);
    }
    wrap.append(list);
    if (d.snapshot) {
      const snapHead = document.createElement("h4");
      snapHead.textContent = "特征快照（V1S 输入包）· 共 " + (d.snapshot_count || 1) + " 份（展示最新）";
      wrap.append(snapHead);
      const snap = document.createElement("pre");
      snap.style.whiteSpace = "pre-wrap";
      snap.style.fontSize = "11px";
      let snapObj = null;
      try { snapObj = JSON.parse(d.snapshot.payload_json); } catch (e) {}
      if (snapObj && snapObj.home && snapObj.away) {
        const sideMeta = [
          ["主队 " + (snapObj.home.team_id || ""), snapObj.home],
          ["客队 " + (snapObj.away.team_id || ""), snapObj.away],
        ];
        for (const [label, side] of sideMeta) {
          const sh = document.createElement("p");
          sh.className = "ledger-note";
          sh.textContent = label + " · elo " + (side.elo && side.elo.value != null ? side.elo.value : "-");
          wrap.append(sh);
          const pre = document.createElement("pre");
          pre.style.whiteSpace = "pre-wrap";
          pre.style.fontSize = "11px";
          pre.textContent = JSON.stringify(side, null, 2);
          wrap.append(pre);
        }
        const metaObj = Object.assign({}, snapObj);
        delete metaObj.home;
        delete metaObj.away;
        const meta = document.createElement("pre");
        meta.style.whiteSpace = "pre-wrap";
        meta.style.fontSize = "11px";
        meta.textContent = JSON.stringify(metaObj, null, 2);
        wrap.append(meta);
      } else {
        const snap = document.createElement("pre");
        snap.style.whiteSpace = "pre-wrap";
        snap.style.fontSize = "11px";
        let sp = d.snapshot.payload_json || "";
        try { sp = JSON.stringify(JSON.parse(d.snapshot.payload_json), null, 2); } catch (e) {}
        snap.textContent = String(sp).slice(0, 3000);
        wrap.append(snap);
      }
    }
    _openSportsDrawer("赛程数据详情", wrap);
  } catch (e) { /* fail-soft */ }
}
function _providerCodeFromLabel(label) {
  // 中文/英文卡片标签 -> provider 代码
  const l = (label || "").toLowerCase();
  if (l.includes("elo")) return "computed-elo";
  if (l.includes("understat") || l.includes("xg")) return "understat";
  if (l.includes("football-data") || l.includes("赛果") || l.includes("csv")) return "football-data";
  if (l.includes("espn") || l.includes("欧战")) return "espn";
  if (l.includes("bigballs")) return "bigballs-data";
  return null;
}
function sportsFixturesTable(fixtures) {
  return dataTable(
    [
      { label: "联赛", key: "league" },
      { label: "对阵", key: "match" },
      { label: "开球（北京时间）", key: "kickoff" },
      { label: "入库", key: "created" },
      { label: "xG", key: "xg" },
    ],
    fixtures.map((f) => ({
      league: f.league || "—",
      match: `${f.home_team} vs ${f.away_team}`,
      kickoff: beijingTime(f.kickoff_at),
      created: beijingTime(f.created_at),
      xg: f.has_xg
        ? node("span", { className: "quality-lamp", attrs: { "data-status": "ready" }, text: "●" })
        : node("span", { className: "quality-lamp quality-lamp--flagged", attrs: { "data-status": "review" }, text: "○" }),
    })),
    "足球数据资产赛程抽样表",
  );
}

async function renderSportsData() {
  app.setAttribute("aria-busy", "true");
  app.replaceChildren(emptyState(
    "正在读取体育数据资产",
    "从本地只读 football.db 加载 provider 观测沉淀与断供状态。",
    { code: "GET / FOOTBALL" },
  ));
  if (activeRequest) activeRequest.abort();
  activeRequest = new AbortController();
  try {
    const [summary, fixtures, observations] = await Promise.all([
      api("/api/football/summary", activeRequest.signal),
      api(`/api/football/fixtures?limit=${sportsFixturesPage.limit}&offset=${sportsFixturesPage.offset}${sportsPlayedOnly ? "&played=1" : ""}`, activeRequest.signal),
      api(`/api/football/observations?limit=${sportsObservationsPage.limit}&offset=${sportsObservationsPage.offset}${sportsProviderFilter ? "&provider=" + encodeURIComponent(sportsProviderFilter) : ""}`, activeRequest.signal),
    ]);
    const stalest = [...summary.providers].sort(
      (a, b) => b.staleness_days - a.staleness_days,
    )[0];
    app.replaceChildren(
      node("div", {
        className: "page-stack",
        children: [
          // SPORTS-LAYOUT-V2: 数据源指标+采集明细相邻成组；赛程指标+赛程表相邻成组
          sectionHeading(
            "数据源健康 · 采集明细",
            `共 ${summary.providers.length} 个数据源 · 快照 ${beijingTime(summary.generated_at)} · 点卡片按数据源过滤明细${sportsProviderFilter ? " · 当前过滤: " + sportsProviderFilter : ""}`,
          ),
          providerGrid(summary.providers),
          sectionHeading("采集明细", `最近 ${observations.count} 条观测（共 ${(observations.total || 0).toLocaleString()} 条）${sportsProviderFilter ? " · " + sportsProviderFilter + " 过滤" : ""} · 点行看采集值`),
          sportsObservationsTable(observations.observations || []),
          // SPORTS-PAGINATED: observations 翻页
          sportsPager("observations", observations, rerenderSportsKeepScroll, sportsObservationsPage),
          sectionHeading(
            "赛程资产",
            `fixtures 总数 ${summary.fixtures.total.toLocaleString()}（近30天 +${summary.fixtures.delta_30d}）· 待归一队伍 ${summary.provider_team_pending}（provider_team_pending）`,
          ),
          node("div", {
            className: "metric-grid",
            children: [
              metric("fixtures 总数", summary.fixtures.total.toLocaleString(), `近30天新增 +${summary.fixtures.delta_30d}`, "fresh"),
              metric("近30天新增", `+${summary.fixtures.delta_30d}`, "fixtures created_at 维度", "fresh"),
              metric("待归一队伍", String(summary.provider_team_pending), "provider_team_pending 停车场", summary.provider_team_pending > 0 ? "review" : "fresh"),
              metric("最长断供", stalest ? stalenessLabel(stalest.staleness_days) : "—", stalest ? `provider: ${stalest.provider}` : "", stalest ? stalest.health : "unknown"),
            ],
          }),
          sectionHeading(
            "赛程抽样",
            `最近开球的 ${fixtures.count} 场（xG 列为 Understat 覆盖状态）· 已完赛过滤: ${sportsPlayedOnly ? "开" : "关"}`,
          ),
          node("div", {
            className: "command-toolbar",
            children: [
              node("button", {
                className: "command-action",
                text: sportsPlayedOnly ? "显示未开赛（当前只看已完赛）" : "只看已完赛（当前显示全部）",
                attrs: { type: "button" },
              }),
            ],
          }),
          sportsFixturesTable(fixtures.fixtures),
          // SPORTS-PAGINATED: fixtures 翻页
          sportsPager("fixtures", fixtures, rerenderSportsKeepScroll, sportsFixturesPage),
        ],
      }),
    );
    // FIXTURE-ROW-DETAIL: 赛程行点击 -> 侧边抽屉看该场关联的全部采集数据
    // FIXTURE-PLAYED-FILTER: 切换已完赛/全部并重置到第一页
    for (const btn of app.querySelectorAll("button")) {
      if (btn.textContent.startsWith("显示未开赛") || btn.textContent.startsWith("只看已完赛")) {
        btn.addEventListener("click", () => {
          sportsPlayedOnly = !sportsPlayedOnly;
          sportsFixturesPage.offset = 0;
          rerenderSportsKeepScroll();
        });
      }
    }
    const fxTables = [...app.querySelectorAll("table")].filter((t) => (t.querySelector("caption") || {}).textContent === "足球数据资产赛程抽样表");
    for (const ft of fxTables) {
      const trs = [...ft.querySelectorAll("tbody tr")];
      const fxData = fixtures.fixtures || [];
      trs.forEach((tr, i) => {
        const f = fxData[i];
        if (!f || !f.fixture_id) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button, a, details")) return;
          _showFixtureDetail(f.fixture_id);
        });
      });
    }
    // SPORTS-DETAIL: obs row click -> detail panel
    const obsTables = [...app.querySelectorAll("table")].filter((t) => (t.querySelector("caption") || {}).textContent === "采集观测明细表");
    for (const ot of obsTables) {
      const trs = [...ot.querySelectorAll("tbody tr")];
      const obsData = observations.observations || [];
      trs.forEach((tr, i) => {
        const o = obsData[i];
        if (!o || !o.id) return;
        tr.classList.add("row-link");
        tr.addEventListener("click", async (event) => {
          if (event.target.closest("button, a, details")) return;
          try {
            const detail = await api("/api/football/observation/" + o.id, activeRequest.signal);
            _showObservationDetail(detail);
          } catch (e) { /* fail-soft */ }
        });
      });
    }
    // SPORTS-PROVIDER-FILTER: 数据源卡片点击过滤（首块 metric-grid 为 provider 卡片区）
    const grids = app.querySelectorAll(".metric-grid");
    const providerGridEl = grids[0];
    if (providerGridEl) {
      for (const card of providerGridEl.querySelectorAll("article.metric")) {
        const nameEl = card.querySelector("h3.metric__label");
        const provName = (nameEl ? nameEl.textContent : "").trim();
        if (!provName) continue;
        const code = _providerCodeFromLabel(provName);
        if (!code) continue;
        card.classList.add("row-link");
        if (sportsProviderFilter === code) card.classList.add("provider-selected");
        card.addEventListener("click", () => {
          sportsProviderFilter = sportsProviderFilter === code ? null : code;
          sportsObservationsPage.offset = 0;
          rerenderSportsKeepScroll();
        });
      }
    }
    scheduleRefresh(renderSportsData, 60_000);
  } catch (error) {
    if (error.name === "AbortError") return;
    app.replaceChildren(emptyState(
      "体育数据资产暂时不可用",
      "football.db 只读连接失败或文件缺失；本页不执行任何写操作。",
      { code: "READ / UNAVAILABLE", state: "error" },
    ));
  } finally {
    app.setAttribute("aria-busy", "false");
  }
}
