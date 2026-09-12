// Transport adapter for Step 5b (2026-09-12 orchestrator run).
// Reads judge-plan.json and writes ONE verbatim message file per judge spawn.
// No discovery / no adjudication / no packet recomposition — verbatim
// blind_packet_md extraction only, plus the execution-side a2 fallback check
// (non-empty packet containing evidence entries) mandated by the sidecar
// prompt (b2). Files are consumed by `openclaw agent --message-file` at
// orchestrator side; judges receive content inline, never a disk path.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";

const planPath = process.argv[2];
const outDir = process.argv[3];
const plan = JSON.parse(readFileSync(planPath, "utf8"));
mkdirSync(outDir, { recursive: true });

let written = 0;
for (const entry of plan.cases) {
  for (const spawn of entry.spawn) {
    const packet = spawn.blind_packet_md;
    if (typeof packet !== "string" || packet.trim().length === 0) {
      throw new Error(`EMPTY PACKET: ${entry.case_id}/${spawn.judge_id} — do not spawn`);
    }
    if (!packet.includes("evidence-")) {
      throw new Error(`NO EVIDENCE ENTRIES: ${entry.case_id}/${spawn.judge_id} — do not spawn`);
    }
    const safe = entry.case_id.replace(/[^a-zA-Z0-9:-]/g, "_");
    const file = `${outDir}/${safe}__${spawn.judge_id}.md`;
    writeFileSync(file, packet, "utf8");
    written += 1;
  }
}
console.log(`MATERIALIZED: ${written} message files -> ${outDir}`);
