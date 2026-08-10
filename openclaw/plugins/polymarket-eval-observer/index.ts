import { appendFile, mkdir } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, resolve } from "node:path";
import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";

type ObserverConfig = {
  marker?: string;
  promptSignatures?: string[];
  outputDir?: string;
  redactKeys?: string[];
};

type ActiveRun = {
  runId: string;
  jobId?: string;
  sessionId?: string;
  agentId?: string;
  outputPath: string;
};

const DEFAULT_MARKER = "POLYMARKET_EVAL_TRACE_V1";
const DEFAULT_SIGNATURES = [
  "执行 Polymarket 每日交易周期",
  "执行 Polymarket T-2 二次确认",
  "执行 Polymarket 每日赛后复盘",
  "POLYMARKET_EVAL_TRACE_V1",
];
const DEFAULT_OUTPUT = "~/Documents/auto-polymarket-trader/data/eval-traces/raw";
const activeRuns = new Map<string, ActiveRun>();

function configFrom(event: any): ObserverConfig {
  return (event?.context?.pluginConfig ?? {}) as ObserverConfig;
}

function expandHome(value: string): string {
  if (value === "~") return homedir();
  if (value.startsWith("~/")) return resolve(homedir(), value.slice(2));
  return resolve(value);
}

function runIdOf(event: any, ctx: any): string | undefined {
  const value = event?.runId ?? ctx?.runId;
  return typeof value === "string" && value.length > 0 ? value : undefined;
}

function isPolymarketPrompt(prompt: unknown, config: ObserverConfig): boolean {
  if (typeof prompt !== "string") return false;
  const marker = config.marker ?? DEFAULT_MARKER;
  if (marker && prompt.includes(marker)) return true;
  const signatures = config.promptSignatures ?? DEFAULT_SIGNATURES;
  return signatures.some(
    (signature) => signature.length > 0 && prompt.includes(signature),
  );
}

function shouldRedact(key: string, configured?: string[]): boolean {
  const lowered = key.toLowerCase();
  const keys = configured ?? [
    "token",
    "api_key",
    "apikey",
    "authorization",
    "password",
    "secret",
    "private_key",
    "cookie",
  ];
  return keys.some((candidate) => lowered.includes(candidate.toLowerCase()));
}

function sanitize(value: unknown, redactKeys?: string[], depth = 0): unknown {
  if (depth > 5) return "[truncated-depth]";
  if (
    value === null ||
    typeof value === "number" ||
    typeof value === "boolean"
  ) {
    return value;
  }
  if (typeof value === "string") {
    return value.length <= 4096
      ? value
      : `${value.slice(0, 4096)}...[truncated]`;
  }
  if (Array.isArray(value)) {
    return value
      .slice(0, 100)
      .map((item) => sanitize(item, redactKeys, depth + 1));
  }
  if (typeof value === "object") {
    const output: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(
      value as Record<string, unknown>,
    )) {
      output[key] = shouldRedact(key, redactKeys)
        ? "[REDACTED]"
        : sanitize(item, redactKeys, depth + 1);
    }
    return output;
  }
  return String(value);
}

async function writeEvent(
  run: ActiveRun,
  payload: Record<string, unknown>,
): Promise<void> {
  await mkdir(dirname(run.outputPath), { recursive: true });
  await appendFile(
    run.outputPath,
    `${JSON.stringify({ ts: new Date().toISOString(), ...payload })}\n`,
    "utf8",
  );
}

async function safeWrite(
  api: any,
  run: ActiveRun,
  payload: Record<string, unknown>,
): Promise<void> {
  try {
    await writeEvent(run, payload);
  } catch (error) {
    api.logger.warn(
      `polymarket eval observer write failed for ${run.runId}: ${String(error)}`,
    );
  }
}

function outputPathFor(runId: string, config: ObserverConfig): string {
  const root = expandHome(config.outputDir ?? DEFAULT_OUTPUT);
  return resolve(root, `${runId}.jsonl`);
}

export default definePluginEntry({
  id: "polymarket-eval-observer",
  name: "Polymarket Eval Observer",
  description: "Observe scoped Polymarket runs without modifying execution.",
  register(api) {
    api.on("before_agent_run", async (event: any, ctx: any) => {
      const config = configFrom(event);
      // Check both prompt and message for signature match
      const promptText = event?.prompt ?? event?.message ?? "";
      if (!isPolymarketPrompt(promptText, config)) return;
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active: ActiveRun = {
        runId,
        jobId: typeof ctx?.jobId === "string" ? ctx.jobId : undefined,
        sessionId: typeof ctx?.sessionId === "string" ? ctx.sessionId : undefined,
        agentId: typeof ctx?.agentId === "string" ? ctx.agentId : undefined,
        outputPath: outputPathFor(runId, config),
      };
      activeRuns.set(runId, active);
      await safeWrite(api, active, {
        type: "run_started",
        run_id: runId,
        job_id: active.jobId,
        session_id: active.sessionId,
        agent_id: active.agentId,
        scope: "polymarket",
      });
    });

    api.on("before_tool_call", async (event: any, ctx: any) => {
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active = activeRuns.get(runId);
      if (!active) return;
      const config = configFrom(event);
      await safeWrite(api, active, {
        type: "tool_call_started",
        run_id: runId,
        tool_call_id: event?.toolCallId,
        tool_name: event?.toolName,
        tool_kind: event?.toolKind,
        params: sanitize(event?.params ?? {}, config.redactKeys),
      });
    });

    api.on("after_tool_call", async (event: any, ctx: any) => {
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active = activeRuns.get(runId);
      if (!active) return;
      await safeWrite(api, active, {
        type: "tool_call_ended",
        run_id: runId,
        tool_call_id: event?.toolCallId,
        tool_name: event?.toolName,
        duration_ms: event?.durationMs,
        error: event?.error ? String(event.error).slice(0, 2048) : undefined,
      });
    });

    api.on("model_call_started", async (event: any, ctx: any) => {
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active = activeRuns.get(runId);
      if (!active) return;
      await safeWrite(api, active, {
        type: "model_call_started",
        run_id: runId,
        call_id: event?.callId,
        provider: event?.provider,
        model: event?.model,
      });
    });

    api.on("model_call_ended", async (event: any, ctx: any) => {
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active = activeRuns.get(runId);
      if (!active) return;
      await safeWrite(api, active, {
        type: "model_call_ended",
        run_id: runId,
        call_id: event?.callId,
        provider: event?.provider,
        model: event?.model,
        duration_ms: event?.durationMs,
        outcome: event?.outcome,
        context_token_budget: event?.contextTokenBudget,
      });
    });

    api.on("agent_end", async (event: any, ctx: any) => {
      const runId = runIdOf(event, ctx);
      if (!runId) return;
      const active = activeRuns.get(runId);
      if (!active) return;
      await safeWrite(api, active, {
        type: "run_ended",
        run_id: runId,
        success: event?.success,
        duration_ms: event?.durationMs,
      });
      activeRuns.delete(runId);
    });
  },
});
