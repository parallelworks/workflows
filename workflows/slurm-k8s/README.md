# Kubernetes on SLURM

Turns an elastic SLURM cluster into a Kubernetes cluster: the control plane on the
SLURM cluster's controller node, and worker nodes that are SLURM jobs. A pod that
no node has room for makes the cluster submit a job; the job's node joins as a
worker; a worker that nothing needs has its job cancelled. SLURM's own elasticity
therefore starts and stops the cloud instances, and an idle cluster costs the
controller only. Connected to ACTIVATE, the cluster runs the Kubernetes workflows
of this repository (`workflows/mlflow/yamls/k8s.yaml`, the `general_k8s.yaml`
variants) like any other. The distribution is [RKE2](https://docs.rke2.io), with
NVIDIA's GPU Operator on the GPU nodes, which is what NVIDIA Run:ai asks of a
cluster.

## Using it

1. Start the SLURM cluster.
2. Run this workflow on it with at least one worker pool (a partition and the
   most nodes it may hold). The run stays open for as long as the cluster serves;
   its `kubernetes` job shows nodes joining and leaving.
3. An organization administrator's run registers the cluster on the platform and
   keeps the registration current; anyone else's connects to a registration an
   administrator made (below). Either way TCP port 6443 of the controller must be
   open to the platform.
4. Run Kubernetes workflows on it, or use `kubectl` after `pw kube auth <name>`.

**Cancel the run to remove the cluster.** The cancel stops the autoscaler, cancels
every worker job, uninstalls Kubernetes from the controller and deletes the
volumes of its storage class. The worker nodes clean themselves when their job
ends, and SLURM stops their instances after its suspend time. What stays on the
cluster is the run's directory, for the logs, the Python environment of the
autoscaler's provider in `~/pw/software/slurm-k8s`, which the next run reuses,
and the API server's certificate authority in `/var/lib/slurm-k8s` (root only),
so that the next run serves a certificate the platform already trusts. The
registration on the platform stays too.

The cluster does not depend on the cancel reaching it: a guard on the controller
removes it as soon as the step that started it is gone, however it ended, so a
run that ends without its cleanup (a workspace restart) leaves no worker
running. A cluster takes one Kubernetes cluster at a time: a second run on it
fails in seconds without touching the first.

## Connecting it to ACTIVATE

The platform reaches a Kubernetes cluster at a public `https` endpoint and signs
in to it with tokens it issues for the cluster's ID, which exists only once the
cluster is registered.

**The firewall is yours to open**: TCP port 6443 of the controller node, to the
platform and to the machines that run `kubectl` (the user workspaces included).
It is a rule of the cluster's network, which the workflow cannot make. A `pw`
endpoint cannot stand in for it: the platform's session proxy removes the token
the API server needs. Open to the workspaces alone, a Kubernetes workflow started
with its inputs given still runs, but the platform does not see the cluster: it
lists it with no CPUs, its list of the cluster's namespaces (what a form's
namespace field reads) fails, and a change of the registration's endpoint or CA
certificate is refused (`Couldn't connect to the cluster`), because the platform
checks the new values by calling the cluster.

**An organization administrator's run does the rest**, with **Create or update
the Kubernetes cluster on ACTIVATE** on, as it is by default:

- The cluster is registered as `k8s<SLURM cluster>-<its owner>`:
  `k8smyslurmcluster-jdoe` for `pw://jdoe/myslurmcluster`. The name is not a
  choice, so a run cannot change another cluster's registration, and a SLURM
  cluster has one registration whoever launches the run.
- The first run creates it, with the cluster's endpoint and CA certificate.
  Later runs reuse it, with its ID, namespaces and shares, and replace an
  endpoint or a CA certificate that is no longer this cluster's (a new address
  after a start, a new certificate authority after a destroy). The
  `connect_platform` job prints what the registration held before.
- The run then makes the API server accept the platform's tokens for the
  registration's ID (without a restart), checks that a token of its own is
  accepted, and completes `connect_platform` when the platform reaches the
  cluster. Kubernetes workflows take the cluster by that name.
- A cancelled run leaves the registration in place.

The run of anyone else fails at its first job, before anything is installed, and
says that the option takes an organization administrator.

**Everyone else turns the option off** and runs Kubernetes unconnected, or
selects in **Kubernetes cluster on ACTIVATE** a cluster an administrator
registered: by a run of theirs, or by hand under Kubernetes clusters, with the
endpoint and the CA certificate `connect_platform` prints
(`https://<controller IP>:6443` and the contents of
`~/pw/jobs/<run>/k8s/ca.crt`). That run changes nothing in the registration and
warns when its endpoint or CA certificate is another cluster's.

**A run that asked for the connection does not wait for ever.** When the
platform has not reached the cluster within **Minutes to wait for the platform
to reach the cluster** (10 by default), the run fails, names what kept the
platform out (the firewall, or a registration that is another cluster's) and
removes Kubernetes as a cancel does.

A registration is this cluster's for as long as the controller keeps its public
address and its disk, where the certificate authority is: every run in between
serves the same endpoint and certificate. What a stop and start of a cloud
cluster keeps depends on the platform. On canary.parallel.works (December 2026)
the controller keeps its disk and gets a new address, unless the cluster's
definition names a fixed one (`ipAddress`, an IP resource of the platform);
destroying the cluster loses the disk, and the address too unless it is a fixed
one. `pw cluster events <cluster>` tells a stop from a destroy. An
administrator's next run brings the registration up to date by itself; without
one, an administrator edits it with the values the run prints, and the
cluster's ID stays. A DNS name that follows the controller (form input **Public
address of the API server**) keeps the endpoint valid.

To keep a registration valid over a cluster that is destroyed and provisioned
again without an administrator's run (a move to another cloud network, another
controller type), copy `/var/lib/slurm-k8s/server-ca` to the same place on the
new controller before its first run, owned by root and readable by nobody else:
it holds the authority's private key. The first run then serves the certificate
the registration already trusts.

The run creates what the platform asks of a cluster: the binding of the group
`parallelworks:cluster-admins` to `cluster-admin`, through which organization
administrators and the platform's own services act, and the read access to
storage and runtime classes of `parallelworks:cluster-scope`. Everyone else gets
in the usual way, by an administrator sharing a namespace with a group.

## What the cluster is

- **Control plane**: an RKE2 server on the controller node, as a systemd
  service, installed from the release's tarball. The node is tainted, so only
  the cluster's own services run there (unless **Run pods on the controller
  node** is on). RKE2's ingress controller and volume snapshot controller are
  left out.
- **Workers**: one exclusive single-node SLURM job per node, named
  `k8s-<run>-<pool>`. Its script installs an RKE2 agent from the run's directory
  on the shared filesystem (the node downloads only container images) and holds
  the node while the agent runs. The node registers as `slurm-<pool>-<job id>`
  with the labels `slurm.parallel.works/pool`, `/partition`, `/job-id` and
  `/hostname`. A guard unit outside the job removes the agent, its pods and its
  files as soon as the job is gone, however it ended.
- **Scaling**: the Kubernetes [Cluster Autoscaler](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler),
  with its external gRPC cloud provider served by `app/autoscaler/provider.py` on
  the controller. The autoscaler decides, by simulating the scheduler, whether a
  new node of a pool would let a waiting pod run, and which nodes nothing needs;
  the provider turns "one more node in this pool" into `sbatch` and "remove this
  node" into `scancel`. A pod that no pool's node could ever run starts nothing.
  The first pool listed that fits is grown first.
- **GPUs**: a pool whose nodes have GPUs (by the platform's catalog or SLURM's
  `Gres`) gets NVIDIA's [GPU Operator](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/),
  which makes its nodes offer `nvidia.com/gpu` and provides the `nvidia` runtime
  class. It uses the NVIDIA driver a node's image already has. When another pool
  has no GPUs, the GPU pool's nodes are tainted
  `nvidia.com/gpu=present:NoSchedule` and kept for the pods that ask for a GPU,
  which get the toleration from the API server (unless **Keep GPU nodes for pods
  that ask for a GPU** is off).
- **Storage**: the default storage class, `shared`, keeps each volume in a
  directory under the run's directory on the shared filesystem, so a volume
  outlives the worker that used it and is reachable from every node. It is
  deleted with the cluster.
- **Sign-in**: the platform's OIDC tokens only; the API server reads the cluster's
  ID from a file it reloads by itself. The run's own scripts use the admin
  kubeconfig in `~/pw/jobs/<run>/k8s/kubeconfig` on the controller.

What a node of a pool offers is needed before the pool has one: CPUs come from
SLURM, memory and GPUs from the platform's instance catalog for a cloud
partition, else from SLURM, else from an estimate of 2 GiB per CPU. The `kubernetes`
job's log says which. Once a node of the pool has joined, what it reported is
used.

## Form options

- **SLURM cluster**: Kubernetes runs on its controller node.
- **Worker pools**: per pool a partition, the most nodes it may hold at once, the
  nodes it keeps even when idle (0 by default; a node takes minutes to start,
  which is longer than some workflows wait for their pod) and, optionally, SLURM
  directives for its jobs (`--account=...`, `--time=...`). A job that reaches
  its walltime is a lost node: its pods are rescheduled.
- **Autoscaling**: the minutes a worker stays idle before its job is cancelled
  (SLURM's suspend time comes on top before the instance stops), the minutes a
  worker may take to join before its job is cancelled and its pool passed over
  for a while, and **Test scaling at start**, which runs a short pod on a new
  worker of the first pool, asking for a GPU when the pool has them, and waits
  for the worker's release.
- **Connection to ACTIVATE**: **Create or update the Kubernetes cluster on
  ACTIVATE** (on by default, organization administrators only) registers the
  cluster under a fixed name and keeps the registration current. Off, the run
  connects to the Kubernetes cluster selected, unchanged, or to none; the
  cluster ID is only for a user who cannot see that cluster. The minutes to
  wait for the platform, after which a run that asked for the connection fails.
- **Kubernetes**: the RKE2 version and the autoscaler image (same Kubernetes
  minor version), the GPU Operator's version, pods on the controller node,
  whether GPU nodes are kept for pods that ask for a GPU, the API server's public
  address.

## How it works

Every job runs on the controller node.

1. **preprocessing** checks out `workflows/slurm-k8s/app`, writes `inputs.sh` and
   `workers.json`, and checks the cluster before anything is installed: `sudo`,
   the tools, no other Kubernetes there, free ports, and that SLURM accepts a
   worker job in every pool (`sbatch --test-only`). A run that fails here has
   touched nothing.
2. **kubernetes** (`app/main.sh`) starts the guard, downloads the RKE2 release
   once for the controller and the workers, installs the server, the storage
   class, the platform's role bindings, the GPU Operator when a pool has GPUs,
   the provider (a systemd service of the user) and the autoscaler, then checks
   them every minute and streams the provider's log. Five checks without one of
   them end the run in error. Its cleanup (`app/teardown.sh`) removes everything
   with RKE2's own uninstall script, and says so or names what it could not
   remove.
3. **wait_for_cluster** completes once the API server answers, the controller
   node is Ready and the autoscaler has reported every pool, which it only does
   after a full loop against the provider.
4. **connect_platform** does the four steps of "Connecting it to ACTIVATE". It
   never fails the run: an unconnected cluster still works.
5. **scale_test**, when asked for, is the run's proof that the pools work.

## Where to look

| | |
|---|---|
| `~/pw/jobs/<run>/k8s/` on the controller | `kubeconfig`, `ca.crt`, `autoscaler/config.json` (the pools and their node shapes), `autoscaler/state.json` |
| `~/pw/jobs/<run>/k8s/workers/<job id>.out` | each worker job's output |
| `~/pw/jobs/<run>/k8s/teardown.guard.log`, `uninstall.log` | the guard's teardown, when it ran, and the output of RKE2's uninstall script |
| `/var/lib/slurm-k8s/` on the controller | `owner`, the run whose cluster is on the node, removed once a teardown found the node clean; `server-ca/`, the kept certificate authority |
| `sudo journalctl -u rke2-server`, `-u slurm-k8s-autoscaler` | the control plane and the provider |
| `kubectl -n kube-system logs deployment/cluster-autoscaler` | why the autoscaler did or did not scale |
| `kubectl -n kube-system get configmap cluster-autoscaler-status -o yaml` | each pool's size and health as the autoscaler sees it |
| `kubectl describe pod <pod>` | `TriggeredScaleUp`, or `NotTriggerScaleUp` with the reason |

`<run>` is `<workflow>/<run number>` for a registered workflow and the run's slug
for one launched from a file. On the controller, `kubectl` is
`/var/lib/rancher/rke2/bin/kubectl`, and `export
KUBECONFIG=~/pw/jobs/<run>/k8s/kubeconfig` makes it the cluster's admin.

## Limits

- A node the cloud cannot create holds its job in `CF` until the minutes a worker
  may take to join are over; the autoscaler then cancels the job and passes its
  pool over for a while. `pw cluster nodes <cluster>` shows such a node as
  `failed`.
- The platform's cost tracking for Kubernetes clusters installs a pod with a
  volume and no toleration for the controller node: it holds one worker for as
  long as it is enabled, unless **Run pods on the controller node** is on.

## Schedulers with quotas and GPU fractions

NVIDIA Run:ai, and KAI Scheduler, the open-source scheduler it is built on, place
their own pods. What follows was run with KAI Scheduler v0.19.2 on this cluster
(December 2026); Run:ai itself has not been.

- A pod that waits on such a scheduler makes the autoscaler start a node like any
  other, and a pod with `nvidia.com/gpu` in its resources runs on a GPU pool's
  node.
- Pods that ask for a fraction of a GPU do so in an annotation. For them, list the
  GPU pool first, turn **Keep GPU nodes for pods that ask for a GPU** off, and
  install the scheduler with its support for cluster autoscaling
  (`global.clusterAutoscaling=true` for KAI): two pods of half a GPU then started
  one GPU node and shared its GPU, and the node was released two minutes after
  they ended. With the GPU nodes kept, such pods cannot use them, and a node of
  the pool without GPUs is started for them instead.
- A pod held back over its queue's limit still gets a node, which then stays, idle,
  for as long as the pod waits: the autoscaler knows nothing of quotas. Keep a
  pool's maximum within what the quotas can use.
- Install the scheduler's own services on the controller node (a node selector for
  `node-role.kubernetes.io/control-plane: "true"` and a toleration for that taint,
  `global.nodeSelector` and `global.tolerations` in KAI's chart). A pod of a
  chart that tolerates no taint, an install job included, waits for a worker,
  and one that stays on a worker keeps it from being released.

## NVIDIA Run:ai

Run:ai supports RKE2 with the GPU Operator, which is what this cluster is. Two
scripts in `runai/`, beside `app/`, do the rest on a running cluster. Each runs
on the controller node as the user of the run, fed through `pw ssh` from a
checkout of this repository:

```bash
pw ssh <cluster> 'bash -s' < workflows/slurm-k8s/runai/prepare.sh
pw ssh <cluster> 'umask 077; cat > ~/.runai-ngc-key' < <file with the NGC API key>
pw ssh <cluster> 'bash -s -- ~/.runai-ngc-key <administrator email>' < workflows/slurm-k8s/runai/install.sh
```

- **`prepare.sh`** installs what Run:ai asks of a cluster and needs no NVIDIA
  credential: HAProxy's ingress controller on the controller node's ports 80 and
  443, the kube-prometheus-stack, a certificate authority with a certificate for
  `runai.<public address>.sslip.io` (Run:ai refuses an IP address; pass another
  name as the argument), and the namespaces and secrets Run:ai's charts read them
  from. All of its pods run on the controller node. Run on canary.parallel.works
  (December 2026): 35 s, after which the name answered from outside under the new
  certificate. The authority is kept in `/var/lib/slurm-k8s/runai-ca` and copied
  to `~/pw/jobs/<run>/k8s/runai-ca.crt`: browsers have to trust it.
- **`install.sh`** installs Run:ai itself, self-hosted: the control plane and the
  cluster's services on the controller node, a project with one GPU, and a
  training workload that has to run on a node a SLURM job provides. It needs an
  NGC API key of an organization entitled to Run:ai: the chart repository and the
  images refuse everyone else. **It has not been run**: it was written from
  Run:ai's documentation without such a key, and stops at the repository with
  any other.

For Run:ai, start the run with the GPU pool first and **Keep GPU nodes for pods
that ask for a GPU** off (the section above), on a controller with the 20 CPUs
and 32 GB Run:ai's documentation asks for its services and a control plane
together. TCP port 443 of the controller must be open to the browsers that use
Run:ai, to the controller's own public address and to the address the compute
nodes leave the network from: Run:ai's services call each other at the public
name.

## Requirements

A SLURM cluster whose controller and compute nodes have `sudo` without a
password, systemd, a home directory shared between them that the nodes' root can
read (no root squash), and outbound internet: the controller for the RKE2
release (GitHub), the provider's Python packages (PyPI) and, with a GPU pool,
Helm and the GPU Operator's chart (get.helm.sh, helm.ngc.nvidia.com); every node
for the container images. `python3` with `venv` on the controller. The compute nodes must reach the controller's ports 9345 and 6443,
and the nodes each other on UDP 8472 (the pod network) and TCP 10250. The
controller and the compute nodes have the same processor architecture.
