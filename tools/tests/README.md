# End-to-end workflow tests

Every workflow is tested end-to-end at least once, and any end-to-end test is
recorded the same way. A test is one form submission: a JSON file containing the
input JSON payload that defines it, launched with `pw workflows run -i` against the
YAML of the same variant. Tests live next to the YAML they exercise and their
results accumulate in a CSV next to the test, one row per launch:

```
workflows/<name>/tests/<variant>/<test>.json   inputs for workflows/<name>/yamls/<variant>.yaml
workflows/<name>/tests/<variant>/<test>.csv    one row per launch (created on first run)
workflows/<name>/tests/<variant>/logs/<slug>.txt   `pw workflows runs errors` output of failed launches
```

Runnable tutorials record their tests the same way: `tutorials/<name>/tests/<variant>/`
launches the tutorial's root-level `<variant>.yaml` (tutorials keep their YAMLs at the
tutorial root, not under `yamls/`).

Start from an existing test, e.g. `workflows/webshell/tests/<variant>/<test-name>.json`
(compute cluster) or `workflows/mlflow/tests/k8s/k3sgpu.json` (Kubernetes), and
change the `service` block. Commit the test and the rows the runner appends to
its CSV together with the workflow change; never edit a CSV by hand.

Run one or more tests (sequentially, so installs on the same resource never race):

```bash
python3 tools/tests/run-workflow-test.py workflows/jupyterlab/tests/general/gcp-controller.json \
                                         workflows/jupyterlab/tests/general/gcp-compute.json
```

`--emit` prints the launchable inputs (the `_test` object removed) for a manual
`pw workflows run`, `--keep` leaves the service running, `--timeout` overrides
the per-test timeout. `tests/` is never sparse-checked-out by a run.

## Lanes

The runner picks the lane from the inputs:

| lane | how it is recognised | pass | teardown |
|---|---|---|---|
| cluster | `resource` (or `cluster.resource`, the emed forms) is a resource name or `pw://` URI | the run reaches `completed` and an endpoint named `*-<run-slug>` is listed (`completed` alone when `_test.endpoint` is `false`) | `pw endpoints delete`; leftovers are checked over `pw ssh` |
| k8s | `resource` is an object with `"type": "kubernetes"` (hybrid `*_k8s.yaml`) or the inputs carry `k8s.cluster` (standalone `k8s.yaml`) | the run is still `running` when its `wait_for_endpoint_k8s` job completes and an endpoint named `*-<run-slug>` is listed | `pw workflows runs cancel`; leftovers are Kubernetes objects |

A cluster-lane workflow that leaves a platform **desktop session** instead of an endpoint
(`omniverse`'s `general-desktop`) sets `_test.session: true`: the session
`*-<run-slug>` in `pw sessions ls` takes the endpoint's place in the pass check, and the
teardown is `pw sessions stop`, after which the session, the worker of one the platform
scheduled on a compute node, its scheduler job and the application's processes must be
gone.

`resource` may also be `workspace` (or `user-workspace`) for a workflow that
serves from the user workspace: it is not listed by `pw cluster ls`, so the runner takes
it as active and runs the warm-marker, setup and leftover checks there with
`pw ssh workspace`.

A cluster-lane workflow whose run stays open while it serves, and is torn down by
cancelling it, names the job that proves it works in `_test.ready_job`
(`start_gt_scheduler`: `wait_for_scheduler`, which completes after the scheduler's
first sensing cycle; `slurm-k8s`: `scale_test`, which completes once a pod ran on a
node a SLURM job provided and that node was released). Pass = that job completes while the run is still running;
the runner then cancels the run, waits for it to reach a final status and makes the
usual leftover checks, so every recorded launch also records a cancel. A run that
ends first fails the test, unless the test expects the error.

A **cancel test** sets `_test.cancel_when`, a shell snippet the runner runs on the
resource at every poll with `RUN_SLUG` set (`grep -q "^Starting" ~/pw/jobs/$RUN_SLUG/app.log`):
the first time it exits 0 the runner cancels the run. Pass = the run ends `canceled`.
The cleanup column is then the test's point: the runner deletes nothing first, so an
endpoint, a session, a worker, a process or a queued job still there three minutes
later is a `leftover:` (and is removed only after it was recorded). Pick a condition
that is true while the work is in full swing, not before it started.

A hybrid `*_k8s.yaml` runs either lane, so it takes one test per lane: a k8s-lane test
with the `resource` object and a cluster-lane test with a `pw://` string. On the
cluster lane the runner expands that string into the full resource object from
`pw cluster ls -o json` when the YAML declares the input as `compute-resources`,
because the platform hydrates only `compute-clusters` inputs — a `compute-resources`
input reaches the workflow as a raw string, leaving `.ip` empty so `ssh.remoteHost`
steps run on the workspace instead of the cluster.

A platform that resolves a `compute-resources` input itself takes only the `pw://`
URI (`pw://<name>` for a Kubernetes cluster) and refuses the object with
`workflow_run_inputs_invalid` (canary.parallel.works, December 2026). The runner
launches with the object and, on that refusal, once more with the URI in its
place, so the same test file serves both.

The runner never probes the endpoint URL. **Checking that the endpoint is healthy is
the workflow's responsibility**: every `wait_for_endpoint` job calls the
`wait_for_endpoint` subworkflow, which probes the listed URL with the run's
`PW_API_KEY` (an anonymous request only sees the platform's `307` login redirect),
retries for the budget that workflow chose, and on failure fails the run so the
submitter's cleanup (or the Kubernetes cleanups) tears the service down. A run that
completes has therefore already proven its URL answers; the runner only checks that
the run and the listing agree.

## The `_test` object

Optional, stripped before launch.

| key | lane | meaning | default |
|---|---|---|---|
| `timeout_s` | both | seconds to wait for the verdict | 1800 |
| `endpoint` | cluster | `false` for a workflow that registers no endpoint (a batch job such as `activate-batch`): pass = the run reaches `completed`; teardown has nothing to delete but still checks leftovers and queued jobs | `true` |
| `warm_marker` | cluster | path or list of paths on the resource; all exist → phase `warm`, none → `cold`, some → `partial` | none |
| `setup` | cluster | shell snippet run on the resource before launch; must be idempotent (seed files, create dirs) | none |
| `leftover_patterns` | cluster | process patterns that must not survive teardown, matched against `ps -u $USER -o args`, so a process of root needs a `leftover_commands` entry with `pgrep` (`slurm-k8s`) | `["pw endpoints"]` |
| `leftover_commands` | cluster | `{name: shell snippet}`; each snippet must print `0` after teardown, e.g. `docker ps -q \| wc -l` for containers `ps` cannot see. The checks run in one shell that `ps` lists, so a snippet must not contain a `leftover_patterns` entry verbatim (`name=filebrowser_` with the pattern `filebrowser --config`) | none |
| `leftover_kinds` | k8s | object kinds that must be gone after teardown; drop `persistentvolumeclaims` for a test that sets `pvc_persist: true` | `deployments`, `services`, `pods`, `persistentvolumeclaims`, `secrets` |
| `resource` | cluster | the resource the runner checks (warm marker, leftovers) when the form has no `resource`, e.g. librechat `general-all` with its `librechat_resource` | none |
| `scheduler` | cluster | `true` when scheduler jobs are requested through an input the runner cannot see (`ray-cluster`'s workers), so teardown also checks `squeue` | from `cluster.scheduler` |
| `expect` | cluster | `error` for a failure-path test: pass = the run ends in `error`, then the usual leftover checks | `completed` |
| `ready_job` | cluster | the job whose completion is the verdict, for a workflow whose run stays open while it serves (`start_gt_scheduler`'s `wait_for_scheduler`): pass = it completes while the run is still running; teardown = `pw workflows runs cancel`, then the leftover checks once the run is final (`cleanup` reads `leftover:run:<status>` when it never gets there) | none |
| `endpoint_name` | both | the exact endpoint name, for a workflow that keeps a fixed one (`hpc_status`'s `hpc-status`): it replaces `*-<run-slug>` in the pass check, the teardown and the leftover check | none |
| `session` | cluster | `true` for a workflow that leaves a platform desktop session instead of an endpoint: pass = the run completes and `pw sessions ls` shows one named `*-<run-slug>`; teardown = `pw sessions stop`, then no session and no worker named for the run may be left, besides the usual checks | `false` |
| `cancel_when` | cluster | shell snippet run on the resource at every poll, with `RUN_SLUG` set; the first time it exits 0 the runner cancels the run: pass = the run ends `canceled`, and the leftover checks run without the runner deleting anything first. Not with `ready_job` or `expect` | none |
| `verify` | cluster | `{name: shell snippet}` run on the resource, with `RUN_SLUG` set, once the run has passed and before teardown; each must exit 0 or the test fails with `verify:<name>`. For what a run leaves on disk that its status cannot show (`usd-export`: every solved case became a design) | none |
| `secrets` | both | `{"<input path>": "<ENVIRONMENT VARIABLE>"}`: the value of each variable goes into that input (dotted path, e.g. `api_key` or `service.token`) at launch, so a `password` input never sits in the test file (`probe`'s dashboards key). The test is skipped when a variable is unset; `--emit` leaves these inputs as they are in the file | none |
| `saved_inputs` | both | the name of one of the YAML's `configurations`: its inputs are the base and the test's own inputs are merged over them, group by group, so the test holds only what the configuration leaves open (the resource, the scheduler) and cannot drift from it (`llm-server`'s engine presets). The runner reads the YAML itself, since `pw workflows run --saved-inputs` only loads them for a workflow saved on the platform; needs PyYAML. `--emit` prints the merged inputs | none |

## Pass criteria

Cluster lane:

- the run reaches `completed` (which the workflow only allows after its own health
  check of the endpoint URL passed)
- `pw endpoints list` shows an endpoint named `*-<run-slug>`, or `_test.endpoint_name`
  (skipped when the test sets `_test.endpoint: false`: a batch workflow passes on
  `completed` alone)

With `_test.ready_job`, `completed` above reads "the named job completed and the run
is still running", and the run is cancelled before the cleanup below. With
`_test.session`, the endpoint above reads "session". With `_test.cancel_when`, pass is
the run ending `canceled` after the runner's cancel, and a run that ends before the
condition was met fails.

Cleanup is verified separately after `pw endpoints delete` of every endpoint ending in
the run slug (a multi-service workflow registers several): no matching processes
for the user on the resource (processes that already existed before the launch are
ignored, so an editor's remote server or the runner itself on the login node never
counts), no queued jobs when the test schedules, and the endpoint gone. Failing runs keep their platform record; passing ones are not deleted yet.

## Kubernetes tests

On Kubernetes the run stays alive while the service serves and cancelling it is the
teardown (why, and everything else k8s: `.claude/skills/activate-workflows/references/k8s-workflows.md`), so the runner never calls
`pw endpoints delete` on this lane.

- **Inputs.** The platform wants a Kubernetes resource as an object. A hybrid test
  carries only its stable part, `"resource": {"name": "k3sgpu", "type": "kubernetes"}`,
  and the runner fills in `id` and `uri` from `pw kube ls`. A standalone test names
  the cluster in `k8s.cluster`. Both need `k8s.namespace`.
- **Skip rule.** The cluster must appear in `pw kube ls`; otherwise the test is skipped
  like an inactive compute resource.
- **Pass.** Within `timeout_s`, the `wait_for_endpoint_k8s` job completes (the
  workflow found the endpoint and its URL answered) while the run is still `running`,
  and `pw endpoints list` shows `*-<run-slug>`. A run that reaches a final status
  first — including one failed by the health check — fails with its
  `pw workflows runs errors` summary.
- **Teardown.** `pw workflows runs cancel`, then up to three minutes for: the run to
  reach `canceled`, no object of the `leftover_kinds` whose name contains the run slug
  left in `k8s.namespace` (every k8s YAML here names its objects after the run), and
  the endpoint gone. The check needs `kubectl` on this machine; the runner configures
  it with `pw kube auth --no-context-switch <cluster>` and uses the `pw#<cluster>`
  context. Without `kubectl`, or from a machine the cluster's firewall keeps away
  from its API server, the cleanup column is `unknown`: run the tests from a
  machine that reaches it (the workflows' own `kubectl` runs on the workspace).
- **Failure log.** `logs/<slug>.txt` also gets the last 40 namespace events, where
  scheduling problems show up (k8s reference §6).
- **Versions.** Nothing is fetched from GitHub on this lane (the YAML is read locally
  and its manifests are inline), so the tree hashes are those of the local HEAD and
  `commit` is `-dirty` when the YAML has uncommitted changes.
- `--keep` leaves the run, and with it the service, running; cancel it yourself.
- `warm_marker` and `setup` need a login node and are ignored on this lane.

## CSV columns

| column | meaning |
|---|---|
| `date` | UTC launch time |
| `phase` | `cold`, `warm` or `partial` from `warm_marker`, empty when the test defines none (always empty on the k8s lane) |
| `result` | `pass` or `fail` |
| `cleanup` | `ok`, `leftover:<what>`, `unknown` (check failed), `kept` |
| `http` | retired 2026-09-21: the status code the runner used to get from the endpoint URL. Older CSVs keep the column (empty in new rows); new CSVs do not have it |
| `workflow_tree`, `submitter_tree`, `tools_tree` | git tree hashes of `workflows/<name>`, `workflows/script_submitter/v3.6`, `tools` at the commit the run fetched (the branch of the YAML's checkout step, or else the ref of its `uses: github/parallelworks/workflows@<ref>` calls; the local HEAD on the k8s lane). Same content → same hash, across squash merges |
| `commit` | local HEAD; `-dirty` when the local YAML differs from the fetched branch |
| `fetched` | the fetched commit; `?` when the fetch failed and local HEAD was used |
| `branch` | local branch |
| `user` | platform user who launched |
| `run_slug` | for `pw workflows runs view|logs|errors <slug>` |
| `duration_s` | launch to verdict, excluding teardown |
| `error` | one-line failure summary |

New rows follow the header of the CSV they land in, so a column retired from the
runner stays (empty) in the files that already have it.

CSVs merge with `merge=union` (see `.gitattributes`): rows are independent, so
concurrent appends from two branches keep both sides.

`run-workflows-on-active-clusters.py` and `clean-software-dir-on-active-clusters.py`
predate this runner and the endpoint pattern.
