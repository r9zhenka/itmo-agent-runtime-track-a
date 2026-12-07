# Checkpoint status

## Latest published-result summary

Full HumanEval+: **328/328**, v1/v2 strict154/164 vs146/164, Plus155/164 vs151/164.
Extended BAF v1/v2: **176/234**,58 never started; it remains partial after providerHTTP503.
The original three-policy BAF experiment remains complete351/351, scores106/114/102.
See [all experiments together](cp3-report.md#актуальная-сводка-всех-экспериментов)
and [detailed current matrices](evidence/planning-recovery/comparison-report.md).
Validation of the later acceptance-copy fix: [682 offline tests in its disposable checkout](evidence/ci-acceptance-fix/offline-copy-short.json).
Historical source-specific validation counts below retain their original scopes.

## Current checkpoint 3 implementation and evaluation

The installed multiuser snapshot `ffd80e3` includes the **strict multiuser profile**
on the existing Ubuntu host, alongside supported legacy mode. Strict SSH 2222 /
loopback gateway 18081 belongs to a separate replay-only Compose project; legacy
SSH 22/gateway 18080 retains the selected live plan-execute deployment. Historical
HumanEval source `8b0a4bb` passed **493/493 offline tests in 81.625 s**:
[report](evidence/humaneval-plus/offline.json). Current opt-in structured-planning
source `fe8b468` passed **620 offline tests in 88.787 s**
([report](evidence/planning-v2/offline.json)) and separate **22/22 real Docker checks**
([report](evidence/planning-v2/docker.json)). Its separate A/B completed BAF72 and HumanEval40 with independent audits.
BAF checker36/36 each (strict35/36 vs36/36 due v1 timeout); HE plus18/20 each.
V2 remains opt-in; original allocations remain BAF 3M and HumanEval 2M
([status and limits](planning-v2-report.md)). None of these updates changes the
historical frozen `2d13990` live-quality campaign below.

Strict evidence: **37/37 SSH/FUSE checks**, **16/16 real Docker checks**, plus
[host configuration](evidence/multiuser/host-verification.json) and
[actual worker/cgroup properties](evidence/multiuser/host-resources.json).
[SSH report](evidence/multiuser/remote.json), [Docker report](evidence/multiuser/tenant-docker.json).
Root broker maps SO_PEERCRED to trusted owner/UID 20001/20002 profiles, systemd
workers and authoritative leases; workers never write root leases. Strict manager/
watchdog enforce lease owner/UID/mode/expiry, and a separate SQLite tenant ledger
controls admissions. See [multiuser](multiuser.md) and [ADR 0013](adr/0013-multiuser-isolation.md).

The separate [HumanEval+ pilot](humaneval-report.md) is complete: **40/40 attempts**
on the same 20 selected tasks, **one-shot 17/20 (85%)**, **plan-execute 18/20 (90%)**.
[Independent audit](evidence/humaneval-plus/audit-pilot-final.json),
[archive](evidence/humaneval-plus/pilot/README.md), [method](humaneval-plus.md).
Known usage is **210648 tokens**, with **390000 held** for three unknown calls;
conservative charge **600648/1000000** is not actual provider consumption.
This small workflow comparison is not a full164 result or leaderboard rank;
a one-task difference with different budgets does not establish causal superiority.
Published MAIN `a31a1d0` has [green GitHub CI](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/46977010493)
for offline and Docker jobs ([snapshot](evidence/cp3/current-main-ci.json)); that
is separate from the current structured-planning source and its local620-test snapshot. Actual user GUI demo,
reboot and root-broker/guard SIGKILL remain unverified by these reports.

The [final report](cp3-report.md) records **351/351 live attempts**: one eligible
`deepseek-ai/DeepSeek-V4.1-Flash-1017` model and three implemented harness policies.
The selected pair is **plan-execute + that model**, accepted in [ADR 0012](adr/0012-final-harness-selection.md).
This selection follows observed quality on the fixed campaign; provider/time-order,
concurrency and budget confounds prevent a causal superiority claim.

- Corrected scores: **baseline 106/117, plan-execute 114/117, verify-final 102/117**.
  [Original matrix](evidence/cp3/final-campaign/original/matrix.md) retains 105/114/102;
  [corrected matrix](evidence/cp3/final-campaign/corrected/corrected-matrix.md) has 322
  PASS instead of 321. [Uniform B5.4 audit](evidence/cp3/final-campaign/corrected/audit.json)
  covers all nine observations; only baseline B5.4#2 changes. The other 342 records,
  raw/events/manifests and all runtime failures are preserved, without generation retries.
- [Independent original](evidence/cp3/final-campaign/independent-audit-original.json)
  and [corrected](evidence/cp3/final-campaign/independent-audit-corrected.json) audits
  confirm complete coverage. [Full review](evidence/cp3/final-campaign/full-review.md)
  and [metrics](evidence/cp3/final-campaign/final-metrics.md) explain basis/composites,
  cost, failures and limits. Archived candidate bytes/hashes have their
  [own scope](evidence/cp3/final-campaign/candidate-artifacts.md).
- Current structured-planning offline suite is 620 tests above; historical
  [493 HumanEval tests](evidence/humaneval-plus/offline.json), [435 multiuser tests](evidence/multiuser/offline.json),
  [341 post-campaign fixes](evidence/cp3/ci-fix-20261202/validation.json),
  [336 campaign-controller stage](evidence/cp3/current-validation/authorized200-offline.json),
  330 client-fix and 326 UI/checker stages retain separate source scopes.
  [OOM/quota-scan fixes](ci-oom-fix.md) are not retroactive score changes.
  Ubuntu acceptance is a different snapshot: **291 tests, 15/15 integration steps,
  cleanup PASS**, including history restart and synthetic39/39/recorded9/9:
  [summary](evidence/cp3/ubuntu/summary.json). None of these is a new CI result.
- The historical cap 100-million stop preserved 288 observations. Explicit
  [200-million authorization](evidence/cp3/budget-authorization-200m.json) allowed
  only 63 never-started slots; the versioned external adapter retained previous
  charge and frozen source `2d13990`/`e7d5074d…`. Final reported scored tokens:
  **6290231**, uncertain usage in 26 attempts; conservative charge **110245813/200000000**
  is not actual provider consumption.
- [Controller exit 1](evidence/cp3/final-campaign/unit-exit.json) means complete
  coverage with retained failures. [Resources](evidence/cp3/final-campaign/resources.json)
  confirm 117 final-cohort sessions closed, no running conversations, command
  containers, FUSE mounts, helpers, guards or rclone processes.
- MAIN includes owner-scoped SQLite history and GUI/API viewing. Its later
  `RemoteClient.event_batch()` dead-helper guard is separately tested; the live
  matrix measured the older frozen CLI and does not measure that fix or new UI.
- There are **14 ADR records**, including strict isolation 0013 and the opt-in
  [structured-planning decision 0014](adr/0014-structured-planning.md). [0008](adr/0008-evaluation.md)'s deferred selection
  is superseded by 0012; [0011](adr/0011-harness-comparison.md)'s design completed.
  [Selected-policy deployment](evidence/cp3/final-campaign/selected-policy-deployment.json)
  is confirmed after the campaign: only harness was recreated, source/images/model/
  limits match the frozen manifest, with zero generation requests.

The green MAIN CI above validates its own snapshot, not the current feature branch.
No personal oral rehearsal or actual current user GUI demo is claimed here.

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
implementation checks from the already completed frozen quality comparison.
That campaign selected plan-execute; strict replay acceptance is not a new ranking.

## Checkpoint 3 closeout

The planned runtime/history implementation, three-policy comparison, uniform
checker audit and [selection ADR 0012](adr/0012-final-harness-selection.md) are complete.
Use the [final report](cp3-report.md), [defense guide](cp3-defense.md) and
[40-question self-check](cp3-self-check.md) to prepare the explanation.

- Preserve the separate [selected-policy deployment proof](evidence/cp3/final-campaign/selected-policy-deployment.json);
  deployment was confirmed without new generation calls.
- Rehearse the 10–15-minute talk and answer questions in your own words.
- Review final changes and request explicit push permission before publishing.

Historical CI/replay evidence does not replace the live campaign or prove that
an oral rehearsal or actual GUI demonstration has taken place.
