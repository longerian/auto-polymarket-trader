# Self-hosted CI runner (v3 CI only) — operator runbook

Source of truth for the approved topology and operations of the v3 CI
self-hosted runner. This is a runbook only: the document itself
provisions, registers, and executes nothing, and its presence in the
repository is not evidence of any live runner status. Verify current
status with the health-check and acceptance commands in this document.

## Scope

- v3 CI only: the three checks in `.github/workflows/ci.yml`
  (`v3-characterization`, `focused-tests`, `full-suite`).
- Private repository `longerian/auto-polymarket-trader` only.
- No production authority: the runner has no OpenClaw/trading credentials,
  cannot reach production data, and nothing in production depends on it.
- No untrusted fork execution: the workflow's job-level condition runs jobs
  only for non-PR events and for PRs whose head repository is this
  repository. Fork PR jobs are skipped, a skipped check is not green, and
  skipped fork-PR checks must never be treated as merge evidence (merge
  evidence must come from an in-repo run of the exact head).

## Approved topology (exact)

| Item | Value |
| --- | --- |
| Host | Windows x86_64 with WSL2 |
| Distro | fresh dedicated WSL2 Ubuntu 24.04 x86_64, name `auto-polymarket-v3-ci` |
| Distro VHD location | exact host path `C:\WSL\auto-polymarket-v3-ci` |
| Runner name | `auto-polymarket-v3-ci-wsl01` |
| Registration | repository-scoped to `https://github.com/longerian/auto-polymarket-trader` |
| Labels | `self-hosted`, `Linux`, `X64`, `auto-polymarket-v3-ci` — all four required by `runs-on` and verified in UI/API/workflow. Only the custom `auto-polymarket-v3-ci` label is passed to `config.sh`; GitHub automatically assigns the `self-hosted`, `Linux`, `X64` defaults from runner detection, so OS/arch are never asserted manually. Never generic `self-hosted` alone, never the existing generic `m5-ultra` runner |
| Runner user | `github-runner` — dedicated, non-login, no sudo, no password |
| Install dir | `/opt/github-actions-runner/auto-polymarket-v3` (with its `_work/` and `_diag/`) |
| Keeper task | Windows Scheduled Task `AutoPolymarketV3CIRunnerWake`, ONLOGON trigger (exact action and lifecycle commands in Service and lifecycle) |
| Concurrency | one runner process, one job at a time (serial) |

## Physical isolation

The physical boundary is the fresh dedicated distro, not test hygiene.

- Install from a **fresh Ubuntu 24.04 rootfs** at the exact host VHD
  location `C:\WSL\auto-polymarket-v3-ci` (e.g.
  `wsl --install Ubuntu-24.04 --name auto-polymarket-v3-ci --location C:\WSL\auto-polymarket-v3-ci`;
  confirm the local `wsl.exe` supports `--name` and `--location`). Never
  clone, export/import, or copy an existing user distro.
- Write exactly this `/etc/wsl.conf`, then `wsl --terminate
  auto-polymarket-v3-ci` and restart the distro so it applies:

  ```ini
  [boot]
  systemd=true
  [automount]
  enabled=false
  mountFsTab=false
  [interop]
  enabled=false
  appendWindowsPath=false
  ```

- `enabled=false` under `[automount]` disables Windows drive automounting;
  `mountFsTab=false` additionally stops WSL from processing `/etc/fstab`
  at boot, so no fstab-declared filesystem (bind, loop, or network mount)
  can be introduced into the distro that way. The `[interop]` settings
  disable Windows executable interop and Windows PATH import.
- Resulting guarantees to verify: no DrvFs Windows drive mount and no
  other writable or broad host mount, no `/etc/fstab`-provided mounts,
  no Windows PATH import, no environment import from Windows or user
  shells, no OpenClaw/trading credentials anywhere in the distro, no
  production checkout, and no path from this distro to production
  `data/` or `data/trader.db`. Platform behavior those checks must
  account for:
  - `/mnt/c` and `/mnt/d` may exist as empty mount-point directories;
    the requirement is that they are not mounted and contain no host
    files — never that the directories themselves are absent.
  - Recent WSL may expose platform-only mounts such as the read-only
    `/usr/lib/wsl/drivers` and the WSL-managed `/mnt/wsl` and
    `/mnt/wslg`; only these platform resources are allowed, and they
    must not expose Windows user homes, the production checkout/data,
    or credentials.
  - Docker Desktop can make platform directories visible below
    `/mnt/wsl/docker-desktop` even when this distro is not
    Docker-integrated. Those directories are not a production/home
    mount and not permission to use Docker; the acceptance boundary is
    no Docker executable in PATH, no Docker group membership, and no
    accessible Docker/containerd socket.
  - Because WSL distros share a kernel, a global WSLInterop binfmt
    entry may exist due to another distro. Keep `[interop]
    enabled=false` and `appendWindowsPath=false`, and verify effective
    isolation instead: no `WSL_INTEROP` value in the runner/service
    context, `cmd.exe` not resolvable or executable, and no Windows
    entries in PATH.
- `tmp_path`/`AUTO_POLYMARKET_DB_PATH` test fixtures and the `Storage.open`
  live-DB fail-closed guard remain mandatory defense-in-depth. They are not
  the physical boundary and must not be weakened.

## Registration and provisioning (operator steps)

Run from an operator shell. Stop and ask the operator for input whenever any
GitHub or OS credential beyond the single short-lived registration token
would be needed. A local admin account inside the distro is used for
provisioning only.

1. Create the distro fresh (see above) and write `/etc/wsl.conf` + restart.
2. Verify isolation: `mount` output shows no DrvFs Windows drive mount
   and no other writable or broad host mount — only the platform-only
   resources above (read-only `/usr/lib/wsl/drivers`, WSL-managed
   `/mnt/wsl` and `/mnt/wslg`, Docker Desktop's
   `/mnt/wsl/docker-desktop`) are allowed, exposing no Windows user
   homes, production checkout/data, or credentials. `/mnt/c` and
   `/mnt/d` may exist as empty mount-point directories but must be
   unmounted and contain no host files. No Docker executable in PATH,
   no Docker group membership, no accessible Docker/containerd socket.
   A global WSLInterop binfmt entry may exist because WSL distros share
   a kernel; verify effective isolation instead: no `WSL_INTEROP` value
   in the runner/service context, `cmd.exe` not resolvable or
   executable, and no Windows entries in PATH.
3. Fresh-host prerequisites: install only the minimal Ubuntu packages the
   runner needs for download, checksum verification, and extraction, plus
   the system Node.js the dashboard asset tests invoke — nothing more. In
   particular, install no Docker and add the runner user to no privileged
   group (no `docker`, no `sudo` membership):

   ```bash
   sudo apt-get update
   sudo apt-get install -y --no-install-recommends \
     ca-certificates curl git tar gzip xz-utils nodejs
   ```

   `nodejs` is required by the existing dashboard asset tests, which
   invoke `node --input-type=module`; a fresh distro ships no system
   `node` on PATH. It must be the distro-managed system runtime
   (`/usr/bin/node`) — never a symlink to the Actions runner's private
   bundled Node, which is a runner-internal implementation detail.

4. Create the runner user (no sudo membership, no password, no login):

   ```bash
   sudo useradd --system --user-group --create-home --shell /usr/sbin/nologin github-runner
   sudo passwd -l github-runner 2>/dev/null || true
   ```

5. Prepare the install dir owned by the runner user:

   ```bash
   sudo mkdir -p /opt/github-actions-runner/auto-polymarket-v3
   sudo chown github-runner:github-runner /opt/github-actions-runner/auto-polymarket-v3
   ```

6. Download the runner with a verified checksum. Pick the current release
   from <https://github.com/actions/runner/releases> and its published
   sha256; substitute `<RUNNER_VERSION>`/`<RUNNER_SHA256>`:

   ```bash
   cd /opt/github-actions-runner/auto-polymarket-v3
   curl -fsSLo runner.tar.gz \
     "https://github.com/actions/runner/releases/download/v<RUNNER_VERSION>/actions-runner-linux-x64-<RUNNER_VERSION>.tar.gz"
   echo "<RUNNER_SHA256>  runner.tar.gz" | sha256sum -c -
   sudo -u github-runner tar xzf runner.tar.gz && rm runner.tar.gz
   ```

7. Only after the checksum-verified extraction, run the runner's own
   dependency installer with sudo (from the install dir):

   ```bash
   cd /opt/github-actions-runner/auto-polymarket-v3
   sudo ./bin/installdependencies.sh
   ```

8. Registration token and runner configuration. The short-lived token is
   read and consumed only inside a dedicated `github-runner` shell, so it
   never appears on a `sudo` command line (sudo logs every command it
   runs, with expanded arguments), in sudo/auth log output, or in the
   operator's shell history. Generate the token immediately before use in
   the repo (Settings → Actions → Runners → New self-hosted runner); it is
   single-use and expires quickly. Because the runner user's login shell
   is `/usr/sbin/nologin`, start `bash` explicitly. From the operator
   shell — this `sudo` invocation itself carries no token:

   ```bash
   sudo -u github-runner /bin/bash
   ```

   Then, inside that runner-user shell:

   ```bash
   set +x                 # xtrace must stay off while the token exists
   HISTFILE=/dev/null     # never write this shell's history to disk
   cd /opt/github-actions-runner/auto-polymarket-v3
   read -s RUNNER_TOKEN
   ./config.sh --unattended \
     --url https://github.com/longerian/auto-polymarket-trader \
     --token "$RUNNER_TOKEN" \
     --name auto-polymarket-v3-ci-wsl01 \
     --labels auto-polymarket-v3-ci \
     --work /opt/github-actions-runner/auto-polymarket-v3/_work
   unset RUNNER_TOKEN
   exit
   ```

   Paste the token only at the silent `read -s` prompt; never print,
   echo, commit, or persist it anywhere (stdout/stderr, shell history,
   files, or this document), and never enable shell tracing (`set -x`)
   around it. `unset` it immediately after `config.sh` returns, then exit
   the runner-user shell so its in-memory history is discarded. If
   registration must be retried, generate a fresh token and add
   `--replace` to re-register the same name safely.

9. Install and start the service:

   ```bash
   sudo ./svc.sh install github-runner
   sudo ./svc.sh start
   sudo ./svc.sh status
   ```

## Service and lifecycle

- The runner runs as a systemd service inside the distro, managed through
  `svc.sh` (`install`/`start`/`stop`/`status`/`uninstall`), running as
  `github-runner`.
- A Windows logon Scheduled Task keeps this distro alive with a persistent,
  non-privileged keeper: `wsl.exe --distribution auto-polymarket-v3-ci
  --user github-runner --exec /usr/bin/sleep infinity`. The task's exact
  name is `AutoPolymarketV3CIRunnerWake`; from the Windows operator shell,
  create or replace it, then apply its required settings and start it —
  `/F` lets the same command replace an existing task of that name, and the
  settings step below redefines settings only: the task action, ONLOGON
  trigger, task name, and unprivileged `github-runner` keeper user stay
  exactly as created by this line:

  ```bat
  schtasks /Create /TN AutoPolymarketV3CIRunnerWake /TR "wsl.exe --distribution auto-polymarket-v3-ci --user github-runner --exec /usr/bin/sleep infinity" /SC ONLOGON /F
  ```

  That line alone leaves Task Scheduler's defaults in place — no restart
  on failure, a 72-hour execution time limit, and no start on battery
  power — so a keeper crash, the default duration expiring, or a
  power-mode transition can silently end the keeper, terminate the
  distro, stop the runner service, and leave the three required checks
  queued with nothing red in GitHub. From the Windows operator shell
  (PowerShell), apply the exact hardened settings, then start the task:

  ```powershell
  $settings = New-ScheduledTaskSettingsSet `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew
  Set-ScheduledTask -TaskName 'AutoPolymarketV3CIRunnerWake' -Settings $settings
  Start-ScheduledTask -TaskName 'AutoPolymarketV3CIRunnerWake'
  ```

  These exact settings are part of the approved topology: `RestartCount
  999` with a one-minute `RestartInterval` relaunches the keeper after a
  crash (999 is bounded, and `MultipleInstances IgnoreNew` keeps a restart
  from stacking a second keeper), `ExecutionTimeLimit` of `PT0S` means no
  execution time limit at all — the default duration can never terminate
  this persistent keeper — and the battery and `StartWhenAvailable` flags
  keep power-mode transitions and missed logon starts from silently
  stranding the queue.

  A one-shot wake
  such as `--exec /bin/true` is insufficient on WSL2: the distro exits as
  soon as the invoking `wsl.exe` command ends, and systemd then stops the
  otherwise-enabled runner service, leaving the three required jobs queued.
  The keeper's only role is to hold this named WSL distro alive; the GitHub
  runner remains controlled solely by its systemd service, and stopping or
  terminating the distro stops both. The task must touch only this named
  distro, run the keeper as the unprivileged `github-runner` user, and pass
  no secrets or mount host paths.
- Drain deliberately before maintenance: let the current job finish, stop
  assigning new work (take the runner offline in the GitHub UI), then
  `sudo ./svc.sh stop`. Stopping the service does not stop the keeper: when
  maintenance requires the distro itself to be down, also end the keeper
  task instance so the keeper exits; re-run it (or re-logon) to bring the
  distro back, using the exact task name:

  ```bat
  schtasks /End /TN AutoPolymarketV3CIRunnerWake
  schtasks /Run /TN AutoPolymarketV3CIRunnerWake
  ```

  The commands stay valid and in this exact order under the hardened
  settings: an explicit `schtasks /End` is an operator stop, not a task
  failure, so the restart-on-failure policy does not relaunch the keeper
  by itself — only this `/Run` (or a re-logon) starts it again.

  Keep the routing change and runner removal ordered as in Rollback.
- No invisible production dependency: production OpenClaw/trading runs
  elsewhere and must not depend on this distro; the runner likewise does not
  depend on any production component.

## Workspace isolation and post-job cleanup

- The workflow uses `actions/checkout@v4` with `persist-credentials: false`
  and a serial runner (one job at a time).
- Post-job cleanup uses the runner's documented post-job hook:
  `ACTIONS_RUNNER_HOOK_JOB_COMPLETED` names a script that the runner itself
  executes when a job finishes. Official behavior: the hook runs
  synchronously after the workflow steps — the runner waits for the script
  to exit before completing the job — under the runner service user, and
  the script's output appears in the job log's **Complete runner** step.
  Because the runner invokes the hook at exactly the right moment, no
  timer and no `Runner.Worker` polling are involved.
- The hook script lives outside the runner application directory (which
  the runner user owns) and is not writable by `github-runner` or by any
  workflow step: `/usr/local/lib/auto-polymarket-v3-ci/post-job-cleanup.sh`,
  `root:root`, mode `0755`, in root-owned parent directories. There is and
  must be no repository cleanup script.
- Exact safe implementation (runbook only — do not add it to the repo):

  ```bash
  #!/usr/bin/env bash
  # Root-owned post-job cleanup hook for the auto-polymarket-v3-ci runner.
  # Invoked via ACTIONS_RUNNER_HOOK_JOB_COMPLETED after every job; output
  # appears in the job's "Complete runner" step. Deletes only children of
  # the exact repo slot; any surprise is a logged failure, never a
  # best-effort delete.
  set -euo pipefail

  readonly RUNNER_ROOT='/opt/github-actions-runner/auto-polymarket-v3'
  readonly WORK_ROOT="${RUNNER_ROOT}/_work"
  readonly REPO_SLOT="${WORK_ROOT}/auto-polymarket-trader"
  readonly CLEANUP_TIMEOUT_SECONDS=120

  info() { printf 'post-job-cleanup: %s\n' "$*" >&2; }
  fail() { printf 'post-job-cleanup: FAIL: %s\n' "$*" >&2; exit 1; }

  # Absent repo slot (first job, or already cleaned): nothing to do.
  if [ ! -d "$REPO_SLOT" ]; then
    info "repo slot absent, nothing to clean (${REPO_SLOT})"
    exit 0
  fi

  # Resolve runner root, work root, and repo slot, and require exact
  # equality with the hardcoded absolute paths before removing anything:
  # symlinked, relocated, or truncated targets must fail closed, never
  # delete somewhere else. This also pins the deletion target to the repo
  # slot itself — never its parent _work/ and never _work/_tool.
  resolved="$(realpath "$RUNNER_ROOT")" || fail "cannot resolve ${RUNNER_ROOT}"
  [ "$resolved" = "$RUNNER_ROOT" ] || fail "runner root mismatch: ${resolved}"
  resolved="$(realpath "$WORK_ROOT")" || fail "cannot resolve ${WORK_ROOT}"
  [ "$resolved" = "$WORK_ROOT" ] || fail "work root mismatch: ${resolved}"
  resolved="$(realpath "$REPO_SLOT")" || fail "cannot resolve ${REPO_SLOT}"
  [ "$resolved" = "$REPO_SLOT" ] || fail "repo slot mismatch: ${resolved}"

  # The hook may inherit an inaccessible or soon-to-be-deleted working
  # directory. Move to the already-validated runner root so GNU find can
  # save/restore its cwd and execution stays outside the repo slot.
  cd "$RUNNER_ROOT" || fail "cannot cd to ${RUNNER_ROOT}"

  # Bounded deletion of only the direct children of the exact repo slot.
  # -mindepth 1 keeps the slot itself — and everything above it — out of
  # the operand list; find is rooted at the slot, so _work/_tool (a
  # sibling, not a child) can never be an operand. A timeout exit of 124
  # is a failure, never a silent skip.
  set +e
  timeout -k 10 "$CLEANUP_TIMEOUT_SECONDS" \
    find "$REPO_SLOT" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
  status=$?
  set -e
  [ "$status" -ne 124 ] || fail "cleanup timed out after ${CLEANUP_TIMEOUT_SECONDS}s"
  [ "$status" -eq 0 ] || fail "cleanup exited ${status}"
  info "cleaned children of ${REPO_SLOT}"
  ```

- Install it root-owned and non-writable by the runner user (create the
  file with the exact content above via a root-writable method, e.g.
  `sudo tee` from a local copy or `sudoedit`):

  ```bash
  sudo mkdir -p /usr/local/lib/auto-polymarket-v3-ci
  sudo chown root:root /usr/local/lib/auto-polymarket-v3-ci/post-job-cleanup.sh
  sudo chmod 0755 /usr/local/lib/auto-polymarket-v3-ci/post-job-cleanup.sh
  ```

- Wire `ACTIONS_RUNNER_HOOK_JOB_COMPLETED` only through a root-owned
  systemd drop-in for the exact runner service. Do not put this setting
  in the runner directory's `.env` file: the runner user owns that
  directory and that file, so a workflow step could rewrite the hook path
  there; the root-owned drop-in keeps the setting outside the runner
  user's write reach:

  ```bash
  unit=actions.runner.longerian-auto-polymarket-trader.auto-polymarket-v3-ci-wsl01.service
  sudo mkdir -p "/etc/systemd/system/${unit}.d"
  printf '%s\n' \
    '[Service]' \
    'Environment=ACTIONS_RUNNER_HOOK_JOB_COMPLETED=/usr/local/lib/auto-polymarket-v3-ci/post-job-cleanup.sh' \
    | sudo tee "/etc/systemd/system/${unit}.d/post-job-cleanup.conf" > /dev/null
  sudo systemctl daemon-reload
  sudo systemctl restart "$unit"
  ```

- Verify the hook with the controlled in-repo smoke job (see Health
  checks): the job log must show the **Complete runner** step with the
  hook's output (`post-job-cleanup: ...`) and no `FAIL` line, and
  `_work/_tool` must still exist afterwards. Treat any hook `FAIL` as an
  operational blocker, never as ignorable noise.

## Cache

- Keep `actions/setup-python` with `cache: pip` as-is; the pip cache is an
  optimization under the runner user's home and survives cleanup.
  `actions/setup-python` also keeps its normal writable tool cache under
  `_work/_tool`; keep it writable by the runner user and preserved by the
  post-job cleanup hook — do not move, share, or lock it down.
- Do not introduce a shared mutable virtualenv as the test environment. The
  per-job `pip install -e ".[dev]"` plus the test commands stay the
  authoritative clean install/test semantics.

## Updates, logs, and health

- Runner self-update: keep the runner's automatic self-update enabled; for a
  manual upgrade, drain, `sudo ./svc.sh stop`, upgrade, restart.
- OS package maintenance (security updates and the distro-managed
  `nodejs` package alike): apply deliberately — drain, update, restart
  the distro — never mid-job.
- Logs: `journalctl` for the runner service (unit
  `actions.runner.longerian-auto-polymarket-trader.auto-polymarket-v3-ci-wsl01.service`)
  and
  `_diag/` under the install dir. Keep both enabled with bounded retention
  (rotate/trim `_diag/`; cap journald with `SystemMaxUse`).
- Health checks (periodic and before accepting the routing change):
  - GitHub UI/API: runner `auto-polymarket-v3-ci-wsl01` is Online, idle, and
    shows exactly the four approved labels
    (`gh api repos/longerian/auto-polymarket-trader/actions/runners`).
  - Job routing: the Actions jobs API for a run reports `runner_name:
    auto-polymarket-v3-ci-wsl01` with those labels.
  - Keeper task: `Get-ScheduledTask -TaskName AutoPolymarketV3CIRunnerWake`
    reports `State` `Running` and `.Settings` still carries every exact
    hardened value — `RestartCount` 999, `RestartInterval` `PT1M`,
    `ExecutionTimeLimit` `PT0S`, `DisallowStartIfOnBatteries` `False`,
    `StopIfGoingOnBatteries` `False`, `StartWhenAvailable` `True`, and
    `MultipleInstances` `IgnoreNew` (`schtasks /Query /TN
    AutoPolymarketV3CIRunnerWake` likewise shows the task as Running; the
    running `wsl.exe ... --exec /usr/bin/sleep infinity` holds the distro
    — and with it the runner service — alive). Any non-Running state or
    setting drift is an operational blocker: re-apply the exact settings
    from Service and lifecycle before trusting the checks queue again.
  - WSL isolation still holds: no DrvFs Windows drive mount and no other
    writable or broad host mount (only platform-only mounts such as the
    read-only `/usr/lib/wsl/drivers`, WSL-managed `/mnt/wsl` and
    `/mnt/wslg`, and `/mnt/wsl/docker-desktop` may be present, exposing
    no Windows user homes, production checkout/data, or credentials);
    `/mnt/c` and `/mnt/d` unmounted and empty (they may exist as empty
    mount-point directories); no Docker executable in PATH, no Docker
    group membership, no accessible Docker/containerd socket; no
    `WSL_INTEROP` value in the runner/service context, `cmd.exe` not
    resolvable or executable, and no Windows PATH entries.
  - Runner user privileges: `id github-runner` shows no sudo groups,
    `sudo -l -U github-runner` shows no rights, and its environment carries
    no Windows imports or secrets.
  - System Node.js runtime: in a `github-runner` shell
    (`sudo -u github-runner /bin/bash`), `command -v node` resolves
    exactly `/usr/bin/node` — the distro-managed runtime the dashboard
    asset tests require, never a symlink to the Actions runner's private
    bundled Node — and `node --version` succeeds.
  - A controlled smoke PR from an in-repo branch (no product changes) runs
    all three jobs on the runner.
  - Post-job cleanup hook: in that smoke job's log, the **Complete runner**
    step shows the hook's output (`post-job-cleanup: ...`) with no `FAIL`
    line, and `_work/_tool` still exists afterwards.

## Acceptance (all required before merging the routing change)

1. All three exact jobs (`v3-characterization`, `focused-tests`,
   `full-suite`) start on runner `auto-polymarket-v3-ci-wsl01`, verified via
   the Actions jobs API `runner_name`/`labels` for the run.
2. All three finish green on one exact PR head; a different head requires a
   fresh green run.
3. Required local validation and Codex exact-head review both PASS.
4. The operator explicitly approves the topology before merge.

## Rollback (order matters)

1. Commit `runs-on: ubuntu-latest` back into `ci.yml` for all three jobs and
   verify all three checks are green on `ubuntu-latest` for the same head.
2. Only then drain: take the runner offline in the GitHub UI, let the last
   job finish, `sudo ./svc.sh stop`.
3. Unregister and remove: `sudo ./svc.sh uninstall` and delete the runner
   entry in the GitHub UI; then end and delete the keeper task and
   terminate the distro, so a later logon cannot relaunch it:

   ```bat
   schtasks /End /TN AutoPolymarketV3CIRunnerWake
   schtasks /Delete /TN AutoPolymarketV3CIRunnerWake /F
   wsl.exe --terminate auto-polymarket-v3-ci
   ```
4. Never remove the runner first: checks still routed to the label would
   queue indefinitely and strand the merge gate.

## Explicit statements

- Behavior change = CI execution location/trust routing only.
- Production behavior change = none.
- No V2/V3 business/strategy/research/risk/approval/execution/prompt/cron/
  authority changes.
