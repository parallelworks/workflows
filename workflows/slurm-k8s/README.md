# Kubernetes on SLURM

Turns an elastic SLURM cluster into a Kubernetes cluster: the control plane on the
SLURM cluster's controller node, and worker nodes that are SLURM jobs. A pod that
no node has room for makes the cluster submit a job, whose node joins as a worker;
a worker that nothing needs has its job cancelled. SLURM's own elasticity starts
and stops the cloud instances, so an idle cluster costs the controller only.
Connected to ACTIVATE, it runs the Kubernetes workflows of this repository
(`workflows/jupyterlab/yamls/k8s.yaml`, the `general_k8s.yaml` variants) like any
other cluster. The distribution is [RKE2](https://docs.rke2.io), with NVIDIA's GPU
Operator on the GPU nodes.

## Using it

1. Start the SLURM cluster, and open TCP port 6443 of its controller node to the
   platform and to the machines that run `kubectl`, the user workspaces included.
   That is a firewall rule of the cluster's network, which the workflow cannot
   make.
2. Run this workflow with at least one worker pool: a partition and the most
   nodes it may hold. The run stays open for as long as the cluster serves.
3. Wait for the `connect_platform` job. It names the Kubernetes cluster on
   ACTIVATE: `k8s<SLURM cluster>-<its owner>`.
4. Run Kubernetes workflows on that cluster, or use `kubectl` after
   `pw kube auth <name>`.

**Cancel the run to remove the cluster.** The cancel ends every worker job,
uninstalls Kubernetes from the controller and deletes the volumes of its storage
class; a guard on the controller does the same when a run ends without its
cleanup. What stays is the run's directory with its logs, the registration on
ACTIVATE, and the API server's certificate authority in `/var/lib/slurm-k8s`
(root only), so that the next run serves a certificate the platform already
trusts. Destroying the SLURM cluster wipes the controller's disk and that
authority with it: the next run makes a new one and, launched by an
administrator, updates the registration (below). A SLURM cluster takes one run
at a time: a second one fails in seconds without touching the first.

## Connecting it to ACTIVATE

With **Create or update the Kubernetes cluster on ACTIVATE** on, as it is by
default, the run registers the cluster and keeps the registration current. That
takes an **organization administrator**: anyone else's run fails at its first
job, before anything is installed.

- The cluster is registered as `k8s<SLURM cluster>-<its owner>`:
  `k8smyslurmcluster-jdoe` for `pw://jdoe/myslurmcluster`. The name is fixed, so a
  run can never change another cluster's registration.
- The first run creates the registration. Later runs reuse it, under the same
  ID, and replace an endpoint or a CA certificate that is no longer this
  cluster's: the controller got a new address, or the cluster was destroyed and
  provisioned again (a stop and start keeps the certificate authority). The
  job's log shows what the registration held before.
- A cancelled run leaves the registration in place.

With the option off, the run changes nothing on the platform. The cluster stays
unconnected, or connects to the registration selected in **Kubernetes cluster on
ACTIVATE**, which an administrator made with a run of their own or by hand, from
the endpoint and the CA certificate that `connect_platform` prints. The run warns
when that registration's endpoint or certificate is another cluster's.

A run that asked for the connection does not wait for ever. When the platform
has not reached the cluster within **Minutes to wait for the platform to reach
the cluster** (10 by default), the run fails, names the cause (port 6443 closed
to the platform, or a registration that is another cluster's) and removes
Kubernetes as a cancel does.

Organization administrators are administrators of the cluster. Everyone else
gets in the usual way, by an administrator sharing a namespace with a group.
Namespaces and their shares are objects of Kubernetes, not of the registration:
they go with the cluster at every cancel and are made again on the next one.

## What the cluster is

- **Control plane**: an RKE2 server on the controller node. The node is tainted,
  so every pod waits for a worker unless **Run pods on the controller node** is
  on.
- **Workers**: one exclusive single-node SLURM job per node, named
  `k8s-<run>-<pool>`. The node joins as `slurm-<pool>-<job id>` and cleans itself
  when its job ends, however it ended. A job that reaches its walltime is a lost
  node: its pods are rescheduled.
- **Scaling**: the Kubernetes [Cluster Autoscaler](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler),
  with a provider on the controller that turns "one more node in this pool" into
  `sbatch` and "remove this node" into `scancel`. The first pool listed that fits
  a waiting pod grows first; a pod that no pool could run starts nothing. A cloud
  node took five to eight minutes to run its first pod (AWS, December 2026),
  which is close to the ten minutes this repository's Kubernetes workflows wait:
  a pool's **Minimum nodes** keeps nodes ready.
- **GPUs**: a pool whose nodes have GPUs gets NVIDIA's [GPU Operator](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/),
  which uses the driver in the node's image and makes the nodes offer
  `nvidia.com/gpu`. Next to a pool without GPUs, they take only the pods that ask
  for a GPU, unless **Keep GPU nodes for pods that ask for a GPU** is off.
- **Storage**: the default storage class, `shared`, keeps each volume under the
  run's directory on the shared filesystem. A volume is reachable from every
  node, outlives the worker that used it and is deleted with the cluster.

## How it works

Every job runs on the controller node.

1. **preprocessing** checks the cluster before anything is installed: `sudo`, the
   tools, no other Kubernetes, free ports, that SLURM accepts a job in every
   pool, and the launcher's role when the cluster is to be registered.
2. **kubernetes** installs RKE2, the storage class, the GPU Operator when a pool
   has GPUs, and the autoscaler, then watches them until the run is cancelled.
   Its cleanup removes all of it.
3. **wait_for_cluster** completes once the API server answers and the autoscaler
   has reported every pool.
4. **connect_platform** registers or finds the cluster on ACTIVATE and completes
   when the platform reaches it.
5. **scale_test**, with **Test scaling at start**, runs a pod on a new worker and
   waits for the worker's release.

## Where to look

| | |
|---|---|
| `~/pw/jobs/<run>/k8s/` on the controller | `kubeconfig` (the cluster's admin), `ca.crt`, `autoscaler/config.json` (the pools and what their nodes offer) |
| `~/pw/jobs/<run>/k8s/workers/<job id>.out` | each worker job's output |
| `sudo journalctl -u rke2-server`, `-u slurm-k8s-autoscaler` | the control plane and the autoscaler's provider |
| `kubectl -n kube-system logs deployment/cluster-autoscaler` | why the autoscaler did or did not scale |
| `kubectl describe pod <pod>` | `TriggeredScaleUp`, or `NotTriggerScaleUp` with the reason |

`<run>` is `<workflow>/<run number>` for a registered workflow and the run's slug
for one launched from a file. On the controller, `kubectl` is
`/var/lib/rancher/rke2/bin/kubectl`, with `KUBECONFIG` set to the file above.

## Limits

- A node the cloud cannot create holds its job until the **Minutes a worker may
  take to join** are over; its pool is then passed over for a while.
- The autoscaler knows nothing of a scheduler's quotas: a pod held back over its
  quota still gets a node, which stays, idle, for as long as the pod waits.
- The platform's cost tracking for Kubernetes clusters holds one worker for as
  long as it is enabled, unless **Run pods on the controller node** is on.

## NVIDIA Run:ai

The cluster is what Run:ai asks for, RKE2 with the GPU Operator, but **Run:ai
itself has not been installed on it**. KAI Scheduler, the open-source scheduler
Run:ai is built on, has (v0.19.2, December 2026): its pods started GPU nodes
through SLURM and released them, and two pods of half a GPU shared one GPU.

- For pods that ask for a fraction of a GPU, list the GPU pool first and turn
  **Keep GPU nodes for pods that ask for a GPU** off.
- Install the scheduler's own services on the controller node (a node selector
  and a toleration for the control plane), or they hold a worker.
- `runai/prepare.sh` installs on a running cluster what Run:ai needs before its
  own charts: an ingress controller, Prometheus and a certificate for a name of
  the cluster. It has been run. `runai/install.sh` installs Run:ai with the NGC
  API key of an organization entitled to it and **has never been run**. The head
  of each script says how to run it. Run:ai's services ask for a controller with
  20 CPUs and 32 GB, and for TCP port 443 open to its users, to the controller's
  own public address and to the address the compute nodes leave from.

## Tests

`tests/general/` holds the recorded tests, run on an AWS cluster with a CPU and a
GPU partition: a pod on a new worker and the worker's release, for each kind of
pool; a cancel during the installation and one with a worker in use; the
registration created, updated and connected to unchanged; and the two failures,
a partition that does not exist and a registration the platform refuses.

## Requirements

A SLURM cluster whose controller and compute nodes have `sudo` without a
password, systemd, the same processor architecture, and a home directory shared
between them that the nodes' root can read (no root squash). `python3` with
`venv` on the controller. Outbound internet: the controller for the RKE2 release,
the provider's Python packages and, with a GPU pool, Helm and the GPU Operator's
chart; every node for the container images. The compute nodes must reach the
controller's ports 9345 and 6443, and the nodes each other on UDP 8472 and TCP
10250.
