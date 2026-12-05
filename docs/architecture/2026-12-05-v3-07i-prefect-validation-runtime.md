# V3-07I Prefect validation runtime

V3-07I measured the existing isolated Prefect checks at base
`c93054a9cc0ac43506a54e5d5e9538e25c45ed13`. Two independent pytest
processes shortened a targeted local pass while retaining the real scheduled
runs and validation from [V3-05F](2026-11-01-v3-05f-prefect-scheduled-sidecar-execution-poc-adr.md)
and [V3-07H](2026-12-04-v3-07h-prefect-maintenance-read-check-adr.md).

## Measured local runtime

The measurements used Ubuntu 24.04 under WSL, Python 3.12, Prefect 3.8.8,
and a dedicated virtual environment beside the checkout on the D-drive
mount. Each pytest process used a distinct temporary root outside the
checkout. The matched comparison used identical commands and settings in
both modes. Each mode passed both tests with zero skips.

| Mode | Maintenance pytest time | Scheduled success pytest time | Elapsed wall time |
| --- | ---: | ---: | ---: |
| Serial | 92.30 s | 59.05 s | 157.37 s |
| Concurrent | 56.69 s | 57.40 s | 58.93 s |

The concurrent pass took 98.44 seconds less in this comparison. The
observed times vary with the time of entry relative to the due minute.
These results describe local iteration. The three required Linux CI
jobs still use their existing commands and settings.

Earlier serial profiling used the existing stage milestones and the
persisted schedule timestamp. Both tests passed in 155.09 seconds with
zero skips. The intervals below are from that separate measurement.

| Phase | Maintenance case | Scheduled success case |
| --- | ---: | ---: |
| Executor wall time | 71.32 s | 58.10 s |
| Before Runner start | 33.77 s | 32.87 s |
| API startup within that interval | 14.56 s | 13.94 s |
| Runner start until scheduled due time | 33.13 s | 21.39 s |
| Scheduled due time to Runner return, approximate | 1.65 s | 1.17 s |
| Fresh readback | 0.04 s | 0.04 s |

The interval until the due time can include work the Runner performs before
the scheduled run becomes eligible. The concurrent pass overlaps two
independent scenarios. Each retains its own operational store, loopback API,
process cleanup, real cron materialization, and fresh readback.

## Reproduce the targeted local pass

From the checkout root on Linux or WSL, use the dedicated Python environment
with the project's dev and `v3-prefect-poc` extras installed. Use
`V3_07I_MODE=serial` in the same command for a comparison. Both modes require
one passing test per process. Skips fail the command. Each pytest process
runs in its own session so a terminal interrupt reaches the coordinator
while the tests finish their own bounded cleanup. The command prints the
temporary root and retains it if either test fails or the run is interrupted.
Run the normal required local validation and all three Linux CI jobs before
merging a PR.

```bash
V3_07I_MODE=parallel PYTHONDONTWRITEBYTECODE=1 python -B - <<'PY'
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic

mode = os.environ["V3_07I_MODE"]
if mode not in ("serial", "parallel") or sys.platform != "linux":
    raise SystemExit("Use Linux or WSL with V3_07I_MODE=serial or parallel.")

cases = (
    "test_scheduled_maintenance_backup_read_check",
    "test_scheduled_execution_success_consumes_one_scheduled_run",
)
temp_parent = Path(os.environ.get("TMPDIR", "/tmp")).resolve()
if temp_parent.is_relative_to(Path.cwd().resolve()):
    raise SystemExit("Use a temporary directory outside the checkout.")

started = monotonic()
root = Path(mkdtemp(prefix="v3-07i-", dir=temp_parent))
print(f"Temporary test root is {root}", flush=True)


def run(case):
    command = [
        sys.executable, "-B", "-m", "pytest",
        "-q", "--tb=no", "-p", "no:cacheprovider",
        "--basetemp", str(root / case),
        f"tests/test_v3_sidecar_prefect_poc.py::{case}",
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, start_new_session=True,
    )
    lines = result.stdout.strip().splitlines()
    passed = (
        result.returncode == 0
        and bool(lines)
        and re.fullmatch(r"1 passed in .*", lines[-1]) is not None
    )
    print(f"{case} {'passed' if passed else 'failed or skipped'}", flush=True)
    return passed


passed = False
try:
    workers = 2 if mode == "parallel" else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs = [pool.submit(run, case) for case in cases]
        outcomes = [pending.result() for pending in runs]
    passed = all(outcomes)
finally:
    if passed:
        shutil.rmtree(root)
    else:
        print(f"Temporary test root retained at {root}", file=sys.stderr)

print(f"{mode} wall time {monotonic() - started:.2f} s")
raise SystemExit(0 if passed else 1)
PY
```
