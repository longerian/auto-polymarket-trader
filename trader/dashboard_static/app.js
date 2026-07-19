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

async function api(path, signal) {
  const response = await fetch(path, { cache: "no-store", signal });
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

function sectionHeading(title, note = "") {
  const children = [node("h2", { text: title })];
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
  await renderRoutePlaceholder("overview");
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
