# Attributed Spawn Bridge (Issue #487)

Gateway 2026.10.7+ rejects nested gateway-agent CLI spawns from agent
exec environments (inter-session attribution guard). The production
k3-dispatch path therefore cannot spawn polymarket-specialist via
"openclaw agent" when it runs inside a cron session's exec tool.

The sanctioned attributed surface is the orchestrating session's
native sessions_spawn tool. The spawn bridge connects the
deterministic Python dispatcher to that tool through a file queue -
the delegate lifecycle (ledger -> spawn -> identity sidecar ->
validate -> atomic promote -> terminal row) is unchanged.

## Mechanism

1. "trader.py k3-dispatch" detects the exec environment
   (OPENCLAW_SHELL=exec) and arms K3_SPAWN_BRIDGE_ROOT at
   "runs/<RUN_ID>/spawn-bridge/". Interactive shells keep the CLI
   transport (manual smoke unchanged).
2. Each spawn_specialist() call (attempt-scoped by dispatch-id)
   writes "spawn-bridge/<dispatch_id>/a<attempt>/request.json"
   containing the full market-blind envelope text and blocks polling
   for the sibling response.json (timeout+60s grace -> rc=124
   TIMED_OUT, fail-closed identical to the CLI path).
3. The orchestrating cron session - the same run that started the
   k3-dispatch exec IN THE BACKGROUND (never awaited: the dispatcher
   polls response.json files only this session can write, so awaiting
   the exec would deadlock; the drain loop ends when the background
   exec has exited AND no requests remain pending) - drains the queue:

   loop until the dispatch exec finishes:
     out = python trader.py k3-bridge --run <RUN_ID> --json
     for each pending request P:
       child = sessions_spawn(agentId="polymarket-specialist",
         task=P.message,  # exact envelope text
         model=P.model_override (omit if null),
         runTimeoutSeconds=P.timeout_seconds + 60,
         collect=true, label=P.task_id)
       result = agents_wait([child.runId])  # collector drain
       write P.response_path as JSON:
         success: {"returncode": 0,
                   "resolvedProvider": child.resolvedProvider,
                   "resolvedModel": child.resolvedModel,
                   "fallbackUsed": <bool>,
                   "result": <final reply text>}
         failure: {"returncode": 1, "error": <status/error text>}

   The specialist writes its research artifact directly to the
   staging path named in the envelope (it runs as the same OS user on
   the same host), so the dispatcher's validate->promote path is
   untouched.

4. Response identity semantics are identical to the CLI
   executionTrace extraction (provider/model join, native-fallback
   layer), so _trustworthy_identity, the route-mismatch guard, and
   the #112 R3 normalization behave unchanged.

## Guarantees preserved

- Market-blind envelope: the bridge carries the exact envelope bytes;
  no market data touches the queue.
- Fail-closed: unanswered requests time out to terminal TIMED_OUT;
  the candidate stays pending for the next occurrence; no ledger row
  is ever completed without the same validation gate.
- Attempt/quarantine semantics: unchanged (per-attempt queue dirs,
  write-once requests; retries get fresh dispatch-ids).
- One candidate = one specialist task, serial; batch order and
  receipt guards unchanged.

## Failure behavior

- If the orchestrating session dies mid-drain, requests stay
  unanswered -> rc=124 TIMED_OUT on the dispatcher side -> fail-closed
  pending, same as a hard-killed CLI spawn (#54 semantics).
- Stale queue dirs are harmless (id-scoped by dispatch-id); they can
  be cleaned with the usual runs-dir hygiene.
