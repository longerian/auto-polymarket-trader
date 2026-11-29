#!/usr/bin/env python3
"""Issue #503: deterministic code-mode drain for the attributed spawn bridge.

Production evidence (2026-10-30 .. 11-01): an LLM orchestrating session
executing the drain loop free-form violated the drain contract in a
different way after every prompt fix (copied a foreign childSessionKey,
wrote drifted model strings, awaited the background exec, skipped the
poll loop). #488 transport + #500 validation are correct; the residual
failure mode is the LLM's degrees of freedom.

This script removes those degrees of freedom WITHOUT touching the
session-tool boundary: sessions_spawn / agents_wait remain session
tools the script cannot call (they belong to the orchestrating cron
session's turn). Instead:

  emit-spawns  -> prints a DETERMINISTIC code-mode JS snippet (template
                  generated, never LLM-authored) that, when executed
                  verbatim by the cron session's exec cell:
                    1. sessions_spawn(...) with parameters mechanically
                       inlined from each pending request.json
                       (task=message verbatim, model=model_override or
                       omitted, runTimeoutSeconds=timeout+60,
                       collect=true, label=task_id)
                    2. agents_wait(...) for the child result
                    3. writes response.json via this script's
                       write-response subcommand (atomic tmp+replace,
                       payload base64 on argv so no quoting drift),
                       with sessionKey/resolvedProvider/resolvedModel
                       copied verbatim from the spawn/wait result -
                       never through LLM hands.
  write-response -> validates + atomically writes one response.json.
  list          -> same pending view as "trader.py k3-bridge" (helper).

Fail-loud: a spawn that throws or a wait that stays pending makes the
snippet emit "BRIDGE-DRAIN-FAILED" plus the pending identity; the
corresponding response.json is failure-shaped so the dispatcher stays
fail-closed (never fabricated success). #500 validation (sessionKey
linkage / normalization / fail-closed) is untouched and remains the
last line of defense.

No strategy/trading semantics, no cron re-wiring beyond prompt mirrors.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import os
import sys
from pathlib import Path

# Make `trader` importable when invoked as scripts/bridge_drain.py.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trader.spawn_proxy import (  # noqa: E402
    REQUEST_FILENAME,
    RESPONSE_FILENAME,
    list_pending_bridge_requests,
)

DEFAULT_AGENT_ID = "polymarket-specialist"
#: Same grace the dispatcher grants (BRIDGE_GRACE_SECONDS) plus a small
#: collector margin so agents_wait never gives up before the dispatcher.
#: Issue #581 P2: import the dispatcher-side constant instead of a
#: drifting literal so the two windows can never diverge again (the
#: 60s-vs-90s drift was the T-24 timeout misclassification root
#: cause). KEEPING 90 as an explicit floor preserves the original
#: #503 margin even if the dispatcher grace is ever lowered.
try:  # import cycle safety: spawn_proxy imports k3_dispatch lazily only
    from trader.spawn_proxy import BRIDGE_GRACE_SECONDS as _GRACE
except Exception:  # pragma: no cover - defensive
    _GRACE = 150
WAIT_MARGIN_SECONDS = max(90, _GRACE)


def _spawn_bridge_root(run_id, explicit_root=None):
    """Resolve the queue root: explicit --root > runs/<RUN_ID>/spawn-bridge > env."""
    if explicit_root:
        return Path(explicit_root)
    if run_id:
        return REPO_ROOT / "runs" / run_id / "spawn-bridge"
    env_value = os.environ.get("K3_SPAWN_BRIDGE_ROOT", "").strip()
    return Path(env_value) if env_value else None


def build_spawn_params(request, agent_id=DEFAULT_AGENT_ID):
    """Mechanical sessions_spawn parameters for one pending request.

    Every value is copied from request.json verbatim - this function is
    the single place the mapping lives, so the emitted snippet (and its
    tests) can never drift from the documented contract.
    """
    params = {
        "agentId": agent_id,
        "task": request["message"],
        "runTimeoutSeconds": int(request["timeout_seconds"]) + 60,
        "collect": True,
        "label": request["task_id"],
    }
    model = request.get("model_override")
    if model:
        params["model"] = model
    return params


# The emitted snippet. Template ONLY - data is injected as JSON literals
# (json.dumps, never string interpolation of raw text), so envelope
# bytes, paths and timeouts cannot be paraphrased or truncated by an
# LLM. The snippet is executed verbatim by the cron session's code-mode
# exec cell; it uses only sessions_spawn / agents_wait / exec tools.
SNIPPET_TEMPLATE = """// BRIDGE-DRAIN deterministic snippet (issue #503) - execute VERBATIM.
// Generated by: python scripts/bridge_drain.py emit-spawns (template, not LLM prose).
// Do not edit, summarize, re-order or split; run it as-is in one code-mode cell.
const REQUESTS = {requests_json};
const ROOT = {root_json};
const REPO = {repo_json};
const agentId = {agent_id_json};

function fallbackReasonFor(status) {{
  if (status === "timeout") return "timeout";
  if (status === "killed") return "killed";
  return "provider_error";
}}

async function writeResponse(req, payload) {{
  // P2-1 (#504 review): dispatch_id/attempt/sessionKeyEcho all travel inside
  // the b64 JSON - no shell-interpolated request fields on the command line.
  // #530: code-mode env has no Buffer/btoa — pure-JS base64 encoder
  const _b64tab = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  function _jsB64(str) {{
    // #585: encode UTF-8 bytes, not raw code points. Pushing codePointAt
    // values (which can exceed 0xFF) produced corrupted base64 for any
    // payload containing CJK/emoji, so write-response rejected it and
    // receipts were lost. Hand-roll UTF-8 with correct surrogate pairs.
    const bytes = [];
    for (let i = 0; i < str.length; i++) {{
      const c = str.codePointAt(i);
      if (c > 0xFFFF) {{
        i++;
        bytes.push(0xF0 | (c >> 18), 0x80 | ((c >> 12) & 63),
                   0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      }} else if (c > 0x7FF) {{
        bytes.push(0xE0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      }} else if (c > 0x7F) {{
        bytes.push(0xC0 | (c >> 6), 0x80 | (c & 63));
      }} else {{
        bytes.push(c);
      }}
    }}
    let out = "";
    for (let i = 0; i < bytes.length; i += 3) {{
      const b0 = bytes[i], b1 = bytes[i+1], b2 = bytes[i+2];
      out += _b64tab[b0 >> 2];
      out += _b64tab[((b0 & 3) << 4) | ((b1 === undefined ? 0 : b1) >> 4)];
      out += (b1 === undefined ? "=" : _b64tab[((b1 & 15) << 2) | ((b2 === undefined ? 0 : b2) >> 6)]);
      out += (b2 === undefined ? "=" : _b64tab[b2 & 63]);
    }}
    return out;
  }}
  const b64 = _jsB64(JSON.stringify(payload));
  const res = await exec({{command: "cd " + REPO + " && .venv/bin/python3 scripts/bridge_drain.py write-response --root '" + ROOT + "' --dispatch-id '" + req.dispatch_id + "' --attempt " + req.attempt + " --b64 " + b64, title: "bridge drain write response"}});
  // P1-1 (#504 review): a non-zero exit or BRIDGE-DRAIN-FAILED in output must
  // surface, never be swallowed as success.
  // #531: code-mode exec returns exitCode/aggregated fields — NOT
  // code/stdout. Reading res.code made the exit check always pass and
  // the output always empty, silently swallowing write-response
  // failures (receipts never landed, downstream judged failed_provider).
  const out = String((res && (res.aggregated ?? res.stdout ?? res.output)) ?? "");
  if (String((res && res.exitCode) ?? 0) !== "0" || out.includes("BRIDGE-DRAIN-FAILED")) {{
    throw new Error("write-response failed: " + (out.slice(0, 200) || "exit " + (res && res.exitCode)));
  }}
}}

async function drainOne(req) {{
  const spawnParams = {{
    agentId: agentId,
    task: req.message,                       // verbatim envelope text
    runTimeoutSeconds: req.timeout_seconds + 60,
    collect: true,
    label: req.task_id,
  }};
  if (req.model_override) spawnParams.model = req.model_override;
  let spawnResult = null;
  try {{
    spawnResult = await sessions_spawn(spawnParams);
  }} catch (err) {{
    // fail-loud + fail-closed: failure-shaped response, never fabricated success
    const msg = String(err && err.message ? err.message : err);
    await writeResponse(req, {{returncode: 1, error: "sessions_spawn threw: " + msg, fallbackReason: "provider_error"}});
    console.error("BRIDGE-DRAIN-FAILED spawn " + req.dispatch_id + "/a" + req.attempt + ": " + msg);
    return {{dispatch_id: req.dispatch_id, attempt: req.attempt, ok: false, reason: "spawn_threw"}};
  }}
  const childKey = spawnResult.childSessionKey || spawnResult.sessionKey
    || (spawnResult.value && (spawnResult.value.childSessionKey || spawnResult.value.sessionKey)) || "";
  const runId = spawnResult.runId || (spawnResult.value && spawnResult.value.runId);
  const wait = await agents_wait({{ids: [runId], timeoutSeconds: req.timeout_seconds + {wait_margin}}});
  const entry = (wait.completed && wait.completed[0]) || null;
  let payload;
  if (entry && entry.status === "done") {{
    payload = {{
      returncode: 0,
      sessionKey: childKey,                  // RAW childSessionKey, verbatim
      resolvedProvider: spawnResult.resolvedProvider
        || (spawnResult.value && spawnResult.value.resolvedProvider) || "",
      resolvedModel: spawnResult.resolvedModel
        || (spawnResult.value && spawnResult.value.resolvedModel) || "",
      fallbackUsed: Boolean(spawnResult.fallbackUsed
        || (spawnResult.value && spawnResult.value.fallbackUsed)),
      result: entry.result || "",
      sessionKeyEcho: req.session_key,        // mechanical receipt (#504 review P0)
    }};
  }} else {{
    const status = entry ? entry.status : "timeout"; // still pending => timeout bucket
    payload = {{
      returncode: 1,
      error: entry && entry.error ? String(entry.error)
        : "agents_wait returned no completed entry (pending/timeout)",
      fallbackReason: fallbackReasonFor(status),
    }};
  }}
  // P1-2 (#504 review): identity fields missing => FAILURE, never empty rc=0
  if (payload.returncode === 0 && (!payload.resolvedProvider || !payload.resolvedModel)) {{
    payload = {{returncode: 1, error: "spawn result missing resolvedProvider/resolvedModel identity", fallbackReason: "provider_error"}};
  }}
  await writeResponse(req, payload);   // P1-1: writeResponse throws on write failure -> caught below
  const ok = payload.returncode === 0;
  if (!ok) console.error("BRIDGE-DRAIN-FAILED " + req.dispatch_id + "/a" + req.attempt + ": " + payload.error);
  return {{dispatch_id: req.dispatch_id, attempt: req.attempt, ok, sessionKey: childKey, model: payload.resolvedModel || ""}};
}}

const outcomes = [];
for (const req of REQUESTS) {{
  try {{
    outcomes.push(await drainOne(req));
  }} catch (err) {{
    // P1-2 (#504 review): ANY unexpected throw (agents_wait shape, write
    // failure, tool error) -> fail-loud summary line, batch continues.
    console.error("BRIDGE-DRAIN-FAILED " + req.dispatch_id + "/a" + req.attempt + " uncaught: " + String(err && err.message || err));
    outcomes.push({{dispatch_id: req.dispatch_id, attempt: req.attempt, ok: false, reason: "uncaught"}});
  }}
}}
console.log("BRIDGE-DRAIN-BATCH " + JSON.stringify(outcomes));
return outcomes;
"""

#: Instructions printed above the snippet for the cron session.
HEADER_TEMPLATE = """// bridge-drain: {count} pending request(s) under {root}
# Loop contract (issue #503): execute the snippet below VERBATIM in your
# code-mode exec cell, then re-run emit-spawns; stop only when the
# background k3-dispatch exec has exited AND emit-spawns reports 0 pending.
# The snippet performs every spawn/wait/response-write mechanically; you
# must not add, drop, paraphrase or reorder any step.
"""


def generate_drain_snippet(pending, *, root, repo_root, agent_id=DEFAULT_AGENT_ID):
    """Render the deterministic code-mode snippet for a pending batch.

    Data is embedded via json.dumps (a JSON literal inside the JS), so
    arbitrary envelope bytes round-trip exactly; nothing is formatted
    into JS identifiers or prose.
    """
    return SNIPPET_TEMPLATE.format(
        requests_json=json.dumps(pending, ensure_ascii=False),
        root_json=json.dumps(str(root)),
        agent_id_json=json.dumps(agent_id),
        repo_json=json.dumps(str(repo_root)),
        wait_margin=WAIT_MARGIN_SECONDS,
    )


def cmd_emit_spawns(args):
    root = _spawn_bridge_root(args.run, getattr(args, "root", None))
    if root is None:
        print(
            "BRIDGE-DRAIN-FAILED: no bridge root (pass --run RUN_ID or set "
            "K3_SPAWN_BRIDGE_ROOT)",
            file=sys.stderr,
        )
        return 2
    pending = list_pending_bridge_requests(root)
    if not pending:
        print("// bridge-drain: 0 pending under {} (nothing to drain)".format(root))
        return 0
    header = HEADER_TEMPLATE.format(count=len(pending), root=root)
    snippet = generate_drain_snippet(
        pending, root=str(root), repo_root=str(REPO_ROOT), agent_id=args.agent_id
    )
    print(header)
    print(snippet)
    return 0


def cmd_list(args):
    root = _spawn_bridge_root(args.run, getattr(args, "root", None))
    pending = list_pending_bridge_requests(root) if root else []
    print(
        json.dumps(
            {"command": "bridge-drain-list", "root": str(root) if root else None,
             "pending": pending},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def write_response_file(root, *, dispatch_id, attempt, payload):
    """Validate + atomically write one response.json.

    Mirrors the request-side write discipline: tmp file + os.replace.
    Validation is minimal (shape only): the #500 dispatcher-side gate
    remains the authority on identity/linkage - this never loosens it.
    """
    if not isinstance(payload, dict):
        raise ValueError("response payload must be a JSON object")
    if "returncode" not in payload:
        raise ValueError("response payload missing returncode")
    if payload["returncode"] == 0:
        for field in ("sessionKey", "resolvedProvider", "resolvedModel"):
            if field not in payload:
                raise ValueError(
                    "success response missing required field: {}".format(field)
                )
        key = payload["sessionKey"]
        if not isinstance(key, str) or not key:
            raise ValueError(
                "success response sessionKey must be a non-empty string "
                "(raw childSessionKey, issue #489/#500)"
            )
        # P2-2 (#504 review): a spawn result missing identity fields must
        # be a FAILURE, never an empty-identity rc=0 (silent untrusted).
        if not payload["resolvedProvider"] or not payload["resolvedModel"]:
            raise ValueError(
                "success response has empty resolvedProvider/resolvedModel - "
                "write a failure response instead (fail-loud)"
            )
    # P2-1 (#504 review): dispatch_id arrives on the command line - it
    # must be a plain directory-name token, never shell metacharacters.
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", str(dispatch_id)):
        raise ValueError(
            "dispatch_id contains non-token characters (fail-closed): "
            "{!r}".format(dispatch_id)
        )
    attempt_dir = Path(root) / dispatch_id / "a{}".format(int(attempt))
    request_path = attempt_dir / REQUEST_FILENAME
    if not request_path.exists():
        raise FileNotFoundError(
            "no bridge request at {} - refusing to write an "
            "orphan response (fail-closed)".format(request_path)
        )
    # P0 (#504 review): mechanical receipt. The deterministic snippet runs
    # serially per request; it must echo the request's own session_key.
    # We verify the echo against request.json and record it, so the
    # dispatcher can trust native subagent keys (agent:<id>:subagent:<uuid>)
    # written by THIS path while still failing closed on LLM freehand keys.
    try:
        request_payload = json.loads(request_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            "bridge request unreadable, refusing response (fail-closed): "
            "{!r}".format(exc)
        )
    request_key = request_payload.get("session_key")
    echo = payload.pop("sessionKeyEcho", None)
    # The receipt is only REQUIRED for success responses (identity
    # linkage); failure payloads carry no identity to launder.
    if payload["returncode"] == 0 and request_key and echo != request_key:
        raise ValueError(
            "sessionKeyEcho mismatch: the response was not generated for "
            "THIS request (fail-closed)"
        )
    payload["requestSessionKey"] = request_key
    response_path = attempt_dir / RESPONSE_FILENAME
    if response_path.exists():
        raise FileExistsError(
            "bridge response already exists: {} "
            "(responses are write-once; never rewrite a drained request)".format(
                response_path
            )
        )
    tmp = response_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, response_path)
    return response_path


def cmd_write_response(args):
    try:
        decoded = base64.b64decode(args.b64, validate=True).decode("utf-8")
        payload = json.loads(decoded)
    except Exception as exc:  # noqa: BLE001 - report and fail closed
        print("BRIDGE-DRAIN-FAILED: bad --b64 payload: {!r}".format(exc),
              file=sys.stderr)
        return 2
    try:
        path = write_response_file(
            Path(args.root),
            dispatch_id=args.dispatch_id,
            attempt=args.attempt,
            payload=payload,
        )
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        print("BRIDGE-DRAIN-FAILED: {}".format(exc), file=sys.stderr)
        return 2
    print(json.dumps({"written": str(path)}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bridge_drain.py",
        description=(
            "issue #503: deterministic spawn-bridge drain - emit a "
            "code-mode snippet the orchestrating session executes verbatim"
        ),
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_emit = sub.add_parser(
        "emit-spawns", help="print the deterministic code-mode drain snippet"
    )
    p_emit.add_argument("--run", default=None, help="manifest run id")
    p_emit.add_argument("--root", default=None, help="explicit bridge queue root (overrides --run)")
    p_emit.add_argument(
        "--agent-id", default=DEFAULT_AGENT_ID, help="specialist agent id"
    )
    p_emit.set_defaults(func=cmd_emit_spawns)

    p_list = sub.add_parser("list", help="list pending bridge requests (JSON)")
    p_list.add_argument("--run", default=None, help="manifest run id")
    p_list.add_argument("--root", default=None, help="explicit bridge queue root (overrides --run)")
    p_list.set_defaults(func=cmd_list)

    p_write = sub.add_parser(
        "write-response",
        help="atomically write one response.json (payload base64 on argv)",
    )
    p_write.add_argument("--root", required=True, help="bridge queue root")
    p_write.add_argument("--dispatch-id", required=True)
    p_write.add_argument("--attempt", required=True, type=int)
    p_write.add_argument(
        "--b64", required=True, help="base64-encoded JSON response payload"
    )
    p_write.set_defaults(func=cmd_write_response)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
