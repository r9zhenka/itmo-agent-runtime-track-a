# Checkpoint status

## Current checkpoint 3 implementation and evaluation

The [current report](cp3-report.md) describes the partial comparison and running authorized continuation, with the exact
source/evidence boundaries. Implementation now includes owner-scoped SQLite
history and its GUI/API viewer, plus three actual harness policies: `baseline`,
`plan-execute`, `verify-final`. The experiment fixes one eligible
`deepseek-ai/DeepSeek-V4.1-Flash-1017` model, verified on **2026-12-01**;
see [eligibility](model-eligibility.md). This is three harness/model pairs,
not a claim that three different models were evaluated.

- Latest MAIN offline validation: **330/330 PASS**,
  [client-fix report](evidence/cp3/current-validation/client-fix-validation.json)
  and [nine-file scope](evidence/cp3/current-validation/client-fix-source-scope.json).
  The previous **326** UI/checker-stage result is retained separately.
- Controller preparation: **301 Fedora tests PASS**. Separate Ubuntu acceptance:
  **291 tests, 15/15 steps and cleanup PASS**, including actual history restart,
  SSH/FUSE, synthetic39/39 and recorded9/9. See [Ubuntu evidence](evidence/cp3/ubuntu/summary.json).
  These checks concern different documented source scopes; none is a new GitHub CI result.
- Two original CP3 ledgers are complete: **baseline 105/117**,
  **plan-execute 114/117**. They are uncorrected observations pending uniform
  checker audit. Verify-final stopped at **54 observations / 42 original PASS**:
  **288/351 observed, 63 never started**. The collector exited with status 2 at its
  automatic budget guard under the previous 100-million cap. Current status is
  **running_authorized200**: continuation started **2026-12-02T05:57:43Z**,
  unit `project-a-cp3-authorized200-20261202.service`. The 288/351 snapshot is
  historical, not a live counter. Full coverage, final matrix/basis conclusions
  and a winning pair are not established.
- Known reported usage: **4402412 scored tokens**, **4743409** including prior
  CP3 pilots/manual/aborted runs at the historical stop. Its conservative charge
  was **96415844/100000000**, not actual provider consumption; the old headroom
  **3584156** was below the next **4000000** reservation. The user explicitly
  authorized **200 million** at **2026-12-02T05:46:40Z** for the 63 never-started
  slots, preserving prior charges and failures.
  [Authorization](evidence/cp3/budget-authorization-200m.json);
  [historical budget-stop audit](evidence/cp3/collector-interruption/budget-stop-audit.json).
- [Collector recovery](evidence/cp3/collector-interruption/recovery-applied.json)
  preserves the original ledger and adds three actual cancelled attempts as FAIL
  without retrying them. The derived continuation writes to
  `results/cp3/campaign-20261201-resumed`. The new continuation writes to
  `results/cp3/campaign-20261202-authorized200`, log `/tmp/project-a-cp3-authorized200.log`,
  while executing unchanged frozen source `2d13990` / fingerprint `e7d5074d…`.
  Its [versioned external adapter](evidence/cp3/authorized-continuation/prepare.json)
  changes the authorized controller cap, not measured benchmark source; it carries
  **96415844** prior charge and preserves all 288 previous records.
  [Actual start](evidence/cp3/authorized-continuation/start.json).
- The current MAIN `RemoteClient.event_batch()` checks for a dead SSH-helper
  before HTTP reads. The measured frozen CLI retains its earlier retry behavior;
  the partial matrix does not measure the corrected MAIN client.
- There are **11 ADRs**, including [0010: SQLite history](adr/0010-conversation-history.md)
  and [0011: harness comparison](adr/0011-harness-comparison.md). The experiment
  design is accepted; evidence-based pair selection remains pending.

## Historical checkpoint 2 implementation and acceptance

Runtime revision `0366b1c`, test-only fix `b37dedd` and recorded-context
portability fix `b117d62` contain changes after published revision `64ea82a`.
**Final Ubuntu acceptance passed all 14 steps and cleanup**, with 225 offline
tests, 39/39 synthetic BAF and 9/9 recorded smoke. It used an unchanged `b117d62`
copy, with all 119 frozen source hashes matching. See the
[Ubuntu summary](evidence/cp2-fixes/ubuntu/summary.json) and
[raw artifacts](evidence/cp2-fixes/ubuntu/artifacts/).
Fedora also passed 225 offline tests in 50.758 s
([report](evidence/cp2-fixes/fedora-validation.json)). Nine separate actual-provider
smoke captures passed, reporting 70,840 tokens. Historical failures remain in the
[fixes report](cp2-fixes.md); GitHub Actions also passed both `offline` and `docker` jobs for the published
`f42b851` revision: [run 44730472773](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/44730472773),
[saved metadata](evidence/cp2-defense/github-ci.json).

| Area | Implementation | Evidence / remaining verification |
|---|---|---|
| Server and harness | Four source-built HTTP services, custom tool loop, disposable command containers and independent watchdog | At this revision Fedora/Ubuntu 225 tests passed; Ubuntu all 14 acceptance steps and cleanup passed ([evidence](evidence/cp2-fixes/ubuntu/summary.json)) |
| Protocols and client | Named-token session ownership; sandbox start/events with progress and exactly one result; GUI/CLI | Owner/progress/cancel/disconnect regressions passed within 225; full real-stack acceptance, synthetic39 and recorded9 passed |
| Two-machine mounting | Client WebDAV over SSH, pinned rclone/FUSE, independent host mount guard, parent/child export locks and optimistic version checks | Fedora → Ubuntu nine-check acceptance and new helper-SIGKILL three-check probe passed; included in final full suite |
| Isolation and allocation | Non-root/networkless command containers, resource limits, remote export quota of 256 MiB / 4096 entries | Eight real resource/quota checks and separate actual Compose controller-crash checks passed; historical manual-reaper probes remain separately labelled |
| Failure handling | Manager timeout plus independent watchdog using immutable deadline labels and remote leases; no automatic operation replay after transport failure | Individual process-loss handling implemented; no timely-cleanup guarantee if Docker or both privileged control-plane services are unavailable |
| BAF basis and composites | 39 tasks: 24 course B1–B8, eight original variants, three B9 tasks and C1–C4 | Deterministic fixtures/replay and independent checkers implemented; generated-code tasks have 53 hidden vectors in an isolated grader |
| Live model | HTTPS provider adapter, optional explicit proxy or SSH Unix-socket HTTP CONNECT route | Complete first pair: 114/117 after audited checker corrections, original 109/117 retained; separate C3 follow-up 3/3 ([results](live-results.md)) |
| Performance | Mounted-filesystem and Docker lifecycle/resource scripts with raw samples and median/p95 summaries | Ten repeats per metric completed; raw samples and median/p95 in [report](cp2-report.md#measured-performance) |
| Architecture at CP2 | Nine ADRs then covered harness, isolation, transport, mounting, sessions, evaluation and provider connectivity | Pair selection remains provisional pending the required comparative evidence |

The original CP1 milestone delivered the client/server skeleton, contracts, Docker
execution and B1–B5 replay. At that stage this environment lacked Docker access;
that historical limitation should not be confused with the later user-confirmed
Ubuntu VM acceptance. Configuration assertions and synthetic replay still do not
establish real isolation or model quality.

## Checkpoint 2 completion

- All 39 × 3 live attempts are recorded, including failures. Coverage, success
  rates, repeat variability, timings and token uncertainty are in the report.
- All affected checker observations were uniformly regraded without new model
  calls. Original records, recovered metadata and correction audits are retained.
- Historical offline, Docker, hardening and SSH/FUSE acceptance passed on Ubuntu.
  These refer to the historical `ea39ddc`/`64ea82a` evidence, including 169 tests.
- Published revision `64ea82a` also passed both GitHub Actions jobs in
  [run 44693131644](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/44693131644).
  The later corrections through `b117d62` were published in `f42b851` and passed
  both jobs in [run 44730472773](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/44730472773).
- Reports and ADRs describe the measured first pair and remaining limitations;
  they do not claim a comparative winner or full-project completion.

See [BAF design](baf.md), [original variants and composites](baf-additions.md),
[hardening boundaries](hardening.md), [remote mounting](remote-mount.md), and
[acceptance/measurement commands](performance.md).
For the checkpoint discussion use the [detailed architecture](cp2-architecture.md),
[annotated real traces](cp2-trace-walkthrough.md), and
[question-by-question answers](checkpoint-2-answers.md).

## Corrections after the checkpoint-question audit

- Gateway checks configured token principals against each session owner, including
  event reads, and scopes create-request IDs to that identity. Redirects are rejected.
- Active-session capacity is separate from closed retention: 128 active in harness,
  512 in manager, with a 128-closed retention target pruned on new create/provision.
- Sandbox `start`/`events` and optional SSE expose started/running/result; the harness
  forwards `tool_progress`. Blocking exec remains for compatibility; stdout/stderr
  chunks and model-token streaming are not implemented.
- Cancellation terminal publication is owned by the path that confirms cleanup,
  preventing a competing worker from declaring clean cancellation prematurely.
- A separate host mount guard owns rclone/FUSE and handles SSH-helper pipe EOF,
  including helper SIGKILL. Export locks reject parent/child overlaps; mutation
  version/ETag checks reduce concurrent-edit conflicts.
- `scripts.check_watchdog_crash` now kills real controllers only in a verified
  disposable Compose project. The manager-loss case requires a deadline-removal
  log from the separate production watchdog; the test does not call the reaper.
  `scripts.check_mount_crash` separately exercises helper-SIGKILL/FUSE cleanup.

The final 225-test Fedora/Ubuntu suites, helper-crash probe and both actual Compose
controller-crash scenarios passed. The earlier fixture-permission failure and
recorded-smoke 7/9 failure are retained in
[intermediate-failure](evidence/cp2-fixes/intermediate-failure/) and
[recording-portability-failure](evidence/cp2-fixes/recording-portability-failure/).
After `b117d62`, a new unchanged checkout passed the complete suite, including
recorded smoke 9/9. Nine actual-provider smoke
recordings are complete and pass (70,840 reported tokens), with nine hash-bound
`project-a-observation-v2` sidecars. All 46 original context hashes were verified
before derivation; replay ignores specified ls metadata and, only for exact
task/command pairs, sorts three B2.1 grep records or two B9.1 find paths. Names,
contents, file sizes, membership, multiplicity, remaining order/output and errors
stay significant. Raw recordings remain byte-identical. `derive_recorded_contexts --check` runs in CI; see [details](cp2-fixes.md#recorded-smoke).
The old 117-attempt model campaign is not rerun or relabelled as an experiment on
the new runtime.

## Scope and remaining limitations

The primary remote exporter enforces logical content/entry bounds, not an OS quota
on the client's user. Trusted local edits can independently grow a folder. Direct
local RW binds have no aggregate quota and require explicit `ALLOW_LOCAL_RW=1`;
runtime/Compose default to `0`, while `.env.example` opts in for local development.
Read-only grader snapshots do not require that opt-in.

The manager and watchdog both have Docker-socket authority. Execution containers
receive neither that socket, SSH credentials nor provider keys. Both services and
the host clock remain trusted; this is not kernel isolation or multi-tenant
hosting. Remote `.git` protection covers all depths; direct local binds retain the
more limited existing top-level `.git` protection.

Remote filesystems support whole-file writes, not full POSIX append/random-write,
permission or Git semantics. Optimistic mutation checks leave a final race against
local editors; they are not a distributed lock. Guard SIGKILL or whole-host failure
can leave FUSE resources needing explicit cleanup, even though helper SIGKILL now
has a separate cleanup owner. There is no automatic idle-session expiry or durable
recovery of active model context/execution. SQLite stores a separate persistent
conversation archive for viewing. Event reconnect never reexecutes an ambiguous operation;
evicted closed sessions and restarted services lose their in-memory replay window.

## Checkpoint 3 preparation

Owner-scoped SQLite conversation history, authenticated archive API and a GUI
History viewer are implemented; see [history](history.md) and [ADR 0010](adr/0010-conversation-history.md).
The real local Docker check passed history persistence across controller restarts,
identity isolation, Docker isolation/grading and 39/39 synthetic BAF; [evidence](evidence/cp3-preparation/README.md).
The subsequent [Ubuntu acceptance](evidence/cp3/ubuntu/summary.json) passed all
15 steps, including SSH/FUSE, real controller crashes and recorded smoke, on its
129-file snapshot (291 unit tests). The local controller preparation passed
301 tests, the later UI/checker stage 326, and the MAIN client-fix stage 330.
These are separately versioned checks, not new live quality evidence; the
[current report](cp3-report.md) links each preserved validation/source scope.

Frozen-manifest validation, resumable benchmark scheduling, event archives and
basis/composite analysis are implemented. The [completion plan](cp3-plan.md),
[defense guide](cp3-defense.md) and [self-check](cp3-self-check.md) distinguish these
preparations from the outstanding measured comparison. No winning pair is declared.

## Checkpoint 3 work

Follow the [actual running-continuation status](cp3-report.md), including collector recovery and
source boundaries. Model eligibility was rechecked on 2026-12-01; the current
experiment intentionally uses the same permitted model for all three policies.
Additional models are not needed to complete this declared comparison.

- Complete the running continuation under the explicitly authorized 200-million
  cap, retaining all prior charges and unknown usage. Only the 63 previously
  never-started slots are scheduled; recorded failures are not retried.
- Audit all 351 observations and apply any checker correction uniformly, preserving
  original raw/events/manifests and a separate revision audit.
- Publish the complete matrix and basis/composite analysis with failures, unknown
  usage and external collector confounds explicitly retained.
- Replace the provisional pair-selection decision with comparative evidence in an
  ADR, then complete the [defense rehearsal](cp3-defense.md).

Do not present unexecuted CI jobs, configuration tests, synthetic replay or a
single successful pilot as evidence of full isolation or model quality.
