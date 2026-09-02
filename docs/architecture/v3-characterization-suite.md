# V3 characterization suite

Status: V3-00 executable baseline

The `v3_characterization` pytest marker selects existing production-incident
regressions at architecture boundaries. The suite intentionally tests public or
persisted behavior rather than future package structure.

Run it with:

```text
python -m pytest -m v3_characterization -q
```

The `v3-characterization` GitHub Actions job runs the same command on the
supported Python 3.12/Linux environment for every PR.

## Frozen behavior

| Boundary | Characterized behavior | Incident source |
|---|---|---|
| Candidate/workflow | A no-trade candidate becomes terminal once and is not reclaimed; a sibling approval cannot leak into its `required_action` | #130, #132 |
| Execution/account trust | Proven pre-submission failure is candidate-local; remote unknown/confirmed-local failure opens the system halt | #94, #127 |
| Automation transport | Background daily operation is forced read-only inside the application boundary | automation contract |
| Web transport | Console mutation methods are rejected; the current Web Console is GET-only | dashboard safety contract |
| Strategy versioning | Existing strategy definition metadata is immutable for a fixed version | strategy-versioning contract |
| Production isolation | A symlink alias cannot let a test open the live database | #119 |
| Agent boundary | Requested K3 with unproved GLM fallback fails closed | #112 |

This is a curated architecture smoke suite, not a replacement for targeted files
or the full test suite. Later phases add their own characterization before
changing a boundary and keep this marker green on the exact PR head.

Because V3-00 does not modify prompts, skills, cron, research instructions, or
eval behavior, the agent smoke harness is not evidence for this phase. Any later
phase that changes those surfaces must also run the repository-scoped agent eval
command, and fixture smoke must not be described as production trajectory proof.
