// Step 5b collection adapter (2026-09-12 orchestrator run).
// Reads spawn-out/*.json (openclaw agent --json outputs), extracts each
// judge's raw JSON reply from finalAssistantRawText (first {...} block),
// binds judge identity from filename (never model self-report), attaches
// orchestrator-attested provenance from spawn metadata (session/run/model),
// and writes judge-outputs-collected.json in finalize's --inputs schema.
// No validation / no adjudication — that stays in finalize_dual_judge.py.
import { readFileSync, writeFileSync, readdirSync } from "node:fs";

const outDir = process.argv[2];
const planPath = process.argv[3];
const destPath = process.argv[4];
const plan = JSON.parse(readFileSync(planPath, "utf8"));
const planCaseIds = new Set(plan.cases.map((c) => c.case_id));

function extractJson(text) {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/);
  const candidates = [];
  if (fenced) candidates.push(fenced[1]);
  candidates.push(text);
  for (const c of candidates) {
    const start = c.indexOf("{");
    const end = c.lastIndexOf("}");
    if (start !== -1 && end > start) {
      try { return JSON.parse(c.slice(start, end + 1)); } catch {}
    }
  }
  return null;
}

const collected = [];
let skipped = 0;
for (const name of readdirSync(outDir).filter((n) => n.endsWith(".json")).sort()) {
  const base = name.replace(/\.json$/, "");
  const m = base.match(/^(.*)__(judge-[ab])$/);
  if (!m) { skipped += 1; continue; }
  const caseId = m[1];
  const judgeId = m[2];
  if (!planCaseIds.has(caseId)) {
    console.error(`SKIP: ${base}: case_id not in plan`);
    skipped += 1;
    continue;
  }
  const out = JSON.parse(readFileSync(`${outDir}/${name}`, "utf8"));
  const reply = out.result?.payloads?.[0]?.text ?? out.finalAssistantRawText
    ?? out.reply ?? "";
  const parsed = extractJson(String(reply));
  if (!parsed) {
    console.error(`SKIP: ${base}: no parseable JSON in judge reply`);
    skipped += 1;
    continue;
  }
  const sessionKey = out.sessionKey ?? out.result?.sessionKey
    ?? `agent:polymarket-${judgeId}:dj5b-${base}`;
  const runId = out.runId ?? out.result?.runId ?? null;
  const model = out.executionTrace?.winnerModel ?? out.result?.executionTrace?.winnerModel
    ?? out.model ?? null;
  const provider = out.executionTrace?.winnerProvider ?? null;
  collected.push({
    case_id: caseId,
    judge_id: judgeId,
    output: parsed,
    provenance: {
      session_key: sessionKey,
      run_id: runId ? String(runId) : "unknown",
      model: model ? (provider ? `${provider}/${model}` : model) : "zai/glm-5.2",
    },
  });
}
writeFileSync(destPath, JSON.stringify(collected, null, 2) + "\n", "utf8");
console.log(`COLLECTED: ${collected.length} entries, skipped=${skipped} -> ${destPath}`);
