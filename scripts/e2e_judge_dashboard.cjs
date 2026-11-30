// Issue #551: headless-Chrome E2E via CDP (Node, zero deps).
// Usage: node scripts/e2e_judge_dashboard.mjs <base-url>
// Starts Chrome with --remote-debugging-port, navigates to list/detail
// pages, waits for render, dumps DOM, asserts judge lamps/blocks and
// XSS containment (textContent only).
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const BASE = process.argv[2] || 'http://127.0.0.1:8799';
const CHROME = '/usr/bin/google-chrome';

function freePort() {
  const net = require('node:net');
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const p = srv.address().port;
      srv.close(() => resolve(p));
    });
  });
}

function httpJson(url, method = 'GET') {
  return fetch(url, { method }).then((r) => r.json());
}

async function cdpSession(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => {
    ws.onopen = res;
    ws.onerror = rej;
  });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg);
      pending.delete(msg.id);
    }
  };
  return {
    send(method, params = {}) {
      const msgId = ++id;
      ws.send(JSON.stringify({ id: msgId, method, params }));
      return new Promise((res) => pending.set(msgId, res));
    },
    close: () => ws.close(),
  };
}

async function renderAndDump(session, url) {
  await session.send('Page.navigate', { url });
  // poll for the app to finish rendering (non-empty main content)
  for (let i = 0; i < 100; i++) {
    await new Promise((r) => setTimeout(r, 100));
    const res = await session.send('Runtime.evaluate', {
      expression:
        'document.querySelector("#app") ? document.querySelector("#app").innerHTML.length : 0',
      returnByValue: true,
    });
    const len = res.result?.result?.value ?? 0;
    if (len > 200) break;
  }
  await new Promise((r) => setTimeout(r, 300));
  const res = await session.send('Runtime.evaluate', {
    expression: 'document.documentElement.outerHTML',
    returnByValue: true,
  });
  return res.result.result.value || '';
}

async function main() {
  const failures = [];
  const rport = await freePort();
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'i551-cdp-'));
  const chrome = spawn(CHROME, [
    '--headless=new', '--no-sandbox', '--disable-gpu',
    '--disable-dev-shm-usage',
    `--remote-debugging-port=${rport}`,
    `--user-data-dir=${profile}`,
    'about:blank',
  ], { stdio: 'ignore' });
  try {
    let tabs = null;
    for (let i = 0; i < 50; i++) {
      await new Promise((r) => setTimeout(r, 200));
      try {
        tabs = await httpJson(`http://127.0.0.1:${rport}/json`);
        break;
      } catch { /* retry */ }
    }
    if (!tabs) throw new Error('chrome devtools not reachable');
    const page = tabs.find((t) => t.type === 'page');
    const session = await cdpSession(page.webSocketDebuggerUrl);
    await session.send('Page.enable');

    // ---- list page: row-level judge lamps ----
    const dom = await renderAndDump(session, `${BASE}/#/research`);
    const consistent = dom.includes('data-judge="consistent"');
    const disagreement = dom.includes('data-judge="disagreement"');
    const unjudged = dom.includes('data-judge="none"');
    console.log(`list: consistent=${consistent} disagreement=${disagreement} unjudged=${unjudged}`);
    if (!(consistent && disagreement && unjudged)) failures.push('list lamps');
    if (!dom.includes('裁判')) failures.push('list header 裁判');

    // ---- detail: consistent + adjudicated (m1) ----
    const dom1 = await renderAndDump(session, `${BASE}/#/research/m1`);
    if (!dom1.includes('裁判评判')) failures.push('m1 judge block');
    if (!dom1.includes('双判一致')) failures.push('m1 consistent summary');
    if (!dom1.includes('人工裁决')) failures.push('m1 adjudication note');

    // ---- detail: disagreement + pending (m2) ----
    const dom2 = await renderAndDump(session, `${BASE}/#/research/m2`);
    if (!dom2.includes('裁判评判')) failures.push('m2 judge block');
    if (!dom2.includes('双判分歧')) failures.push('m2 disagreement summary');
    if (!dom2.includes('待人工裁决')) failures.push('m2 pending note');
    if (!dom2.includes('judge-b')) failures.push('m2 judge-b line');

    // ---- XSS containment: payloads never become live markup ----
    for (const [name, domx] of [['m1', dom1], ['m2', dom2], ['list', dom]]) {
      if (domx.includes('<script>window.__xss')) failures.push(`XSS script in ${name}`);
      if (domx.includes('<img src=x onerror')) failures.push(`XSS img in ${name}`);
    }
    session.close();
  } finally {
    chrome.kill();
  }
  if (failures.length) {
    console.log('E2E FAILED:', failures.join('; '));
    process.exit(1);
  }
  console.log('E2E PASSED: lamps(consistent/disagreement/unjudged) + judge blocks(consistent+adjudicated, disagreement+pending) + XSS contained');
}

main().catch((err) => { console.error('E2E ERROR', err); process.exit(1); });
