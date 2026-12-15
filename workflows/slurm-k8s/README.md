# Kubernetes on SLURM

This workflow is how you run a Kubernetes cluster on an elastic SLURM cluster in
the cloud. One run installs Kubernetes on the SLURM cluster's controller node and
ends; **the Kubernetes cluster stays**, until you remove it. Its worker nodes are
SLURM jobs: a pod that no node has room for makes the cluster submit a job, whose
node joins as a worker, and a worker that nothing needs has its job cancelled.
SLURM's own elasticity starts and stops the cloud instances, so an idle cluster
costs the controller only.

Connected to ACTIVATE, it runs the Kubernetes workflows of this repository
(`workflows/jupyterlab/yamls/k8s.yaml`, the `general_k8s.yaml` variants) like any
other cluster. The distribution is [RKE2](https://docs.rke2.io), with NVIDIA's GPU
Operator on the GPU nodes.

## The life of the cluster

| When you | This happens | What you do next |
|---|---|---|
| **Run the workflow** on a SLURM cluster | Kubernetes is installed on the controller node and registered on ACTIVATE. The run completes in a few minutes; the cluster stays. | Use it. |
| **Run the workflow again** | Nothing is installed. The run checks the cluster, starts what is not running and brings its registration up to date. | Nothing. |
| **Stop the SLURM cluster and start it again** | Kubernetes comes back with the controller, with everything that was in it. Its pods get new workers. | Release the workers before the stop, and run the workflow after the start (below). |
| **Destroy the SLURM cluster** | Kubernetes, its workloads and its volumes are gone with the controller's disk. | Provision the SLURM cluster and run the workflow: a new, empty Kubernetes cluster, under the same name on ACTIVATE. |
| Run the workflow with **Remove the cluster** | Kubernetes is uninstalled and its volumes are deleted. The SLURM cluster is as it was. | Nothing. |

The rule behind the table: **whatever happened to the SLURM cluster, run the
workflow**. It installs what is missing, repairs what it finds, and does nothing
to a cluster that is in order.

## Before the first run

- **An elastic SLURM cluster**, started, that meets the requirements at the end.
- **TCP port 6443 of its controller node open** to the platform and to the
  machines that run `kubectl`, the user workspaces included. That is a firewall
  rule of the cluster's network, which the workflow cannot make.
- **An organization administrator** launches the run that registers the cluster
  on ACTIVATE. Anyone else turns **Create or update the Kubernetes cluster on
  ACTIVATE** off (Connecting it to ACTIVATE, below).

## Starting it

Run the workflow with **Action** left at *Start the cluster* and at least one
worker pool: a partition and the most nodes it may hold. The run installs
Kubernetes, registers it on ACTIVATE as `k8s<SLURM cluster>-<its owner>`, and
completes, in two to three minutes. From then on:

- Kubernetes workflows select that cluster; `kubectl` works after
  `pw kube auth <name>`.
- The first pod makes the cluster start a worker, which took five to eight
  minutes to run it (AWS, December 2026). That is close to the ten minutes this
  repository's Kubernetes workflows wait: a pool's **Minimum nodes** keeps nodes
  ready.
- Running the workflow again is always safe. On a cluster that is in order it
  takes seconds and installs nothing. The cluster keeps the worker pools, the
  autoscaling and the Kubernetes settings it was created with, whatever the form
  holds: to change them, remove the cluster and start it again. What a later
  run does apply is the connection to ACTIVATE and the API server's public
  address.

A run that fails or is cancelled before Kubernetes is up removes what it
installed.

## Stopping and starting the SLURM cluster

Kubernetes survives it, with its deployments, its volumes, its namespaces and
whatever was installed in it. The platform does not stop a SLURM cluster while
compute nodes are up, and the workers are compute nodes, so:

1. **Run the workflow with *Release the workers*.** In seconds it cancels the
   worker jobs and keeps new ones from starting. Kubernetes keeps running on the
   controller; the pods that were on a worker wait.
2. **Stop the SLURM cluster** once its compute nodes are down, which SLURM does
   after its suspend time: five minutes on the cluster this was run on.
3. **Start the SLURM cluster** when you want it back. Kubernetes starts with the
   controller and gives the waiting pods new workers. On that cluster the API
   server answered one minute after the controller booted, and a deployment was
   running again on a new worker, with the data of its volume, seven minutes
   after.
4. **Run the workflow.** It checks the cluster and, when the controller came back
   with another public address, puts that address in the API server's
   certificate and in the registration on ACTIVATE. A cluster with a fixed
   address, or one that was given a DNS name in **Public address of the API
   server**, needs neither, and the run only confirms that it is in order.

After *Release the workers* without a stop, run the workflow again to give the
pods their workers back.

## Destroying the SLURM cluster

A destroy deletes the controller's disk, and Kubernetes with it: its workloads,
the volumes of its storage class, and the certificate authority of its API
server. Nothing has to be released first.

After provisioning the SLURM cluster again, **run the workflow**. It installs a
new, empty Kubernetes cluster and, launched by an organization administrator,
replaces the certificate in the registration on ACTIVATE, so the cluster keeps
its name there: two and a half minutes on the cluster this was run on. Deploy
your workloads again: nothing of the old cluster comes back. On a SLURM cluster
whose home directory outlives its controller, the old cluster's files, volumes
included, are moved to `~/pw/slurm-k8s.lost-<date>`.

## Removing Kubernetes

Run the workflow with **Action** set to *Remove the cluster*. It cancels every
worker job, uninstalls Kubernetes from the controller and deletes the volumes of
its storage class, in under a minute. What stays is the registration on
ACTIVATE, the API server's certificate authority in `/var/lib/slurm-k8s` (root
only), so that a cluster started again on this controller serves a certificate
the platform already trusts, and two things of no consequence: the Python
environment of the autoscaler's provider in `~/pw/software/slurm-k8s`, which the
next cluster reuses, and `~/pw/slurm-k8s-uninstall.log`.

Only the account that installed the cluster can check, release or remove it:
its files are in that account's home directory and its worker jobs are that
account's. A run launched by anyone else on a shared SLURM cluster stops at its
first job and says who installed it.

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
  cluster's. The job's log shows what the registration held before.
- The API server accepts the tokens of one registration at a time. A run that
  connects the cluster to another one than before says so in a warning: the
  earlier registration stops working.
- Removing Kubernetes leaves the registration in place.

With the option off, the run changes nothing on the platform. The cluster stays
unconnected, or connects to the registration selected in **Kubernetes cluster on
ACTIVATE**, which an administrator made with a run of their own or by hand, from
the endpoint and the CA certificate that the `connect_platform` job prints. The
run warns when that registration's endpoint or certificate is another cluster's.

A run that asked for the connection does not wait for ever. When the platform
has not reached the cluster within **Minutes to wait for the platform to reach
the cluster** (10 by default), the run fails and names the cause: port 6443
closed to the platform, or a registration that is another cluster's. Kubernetes
stays; put the cause right and run the workflow again.

Organization administrators are administrators of the cluster. Everyone else
gets in the usual way, by an administrator sharing a namespace with a group.
Namespaces and their shares are objects of Kubernetes: they last as long as the
cluster does.

## What the cluster is

- **Control plane**: an RKE2 server on the controller node, as a service that
  starts with the node. The node is tainted, so every pod waits for a worker
  unless **Run pods on the controller node** is on.
- **Workers**: one exclusive single-node SLURM job per node, named
  `k8s-<run that installed the cluster>-<pool>`. The node joins as
  `slurm-<pool>-<job id>` and cleans itself when its job ends, however it ended.
  A job that reaches its walltime is a lost node: its pods are rescheduled.
- **Scaling**: the Kubernetes [Cluster Autoscaler](https://github.com/kubernetes/autoscaler/tree/master/cluster-autoscaler),
  with a provider on the controller that turns "one more node in this pool" into
  `sbatch` and "remove this node" into `scancel`. The first pool listed that fits
  a waiting pod grows first; a pod that no pool could run starts nothing.
- **GPUs**: a pool whose nodes have GPUs gets NVIDIA's [GPU Operator](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/),
  which uses the driver in the node's image and makes the nodes offer
  `nvidia.com/gpu`. Next to a pool without GPUs, they take only the pods that ask
  for a GPU, unless **Keep GPU nodes for pods that ask for a GPU** is off.
- **Storage**: the default storage class, `shared`, keeps each volume under
  `~/pw/slurm-k8s/volumes` on the shared filesystem. A volume is reachable from
  every node and outlives the worker that used it.

## Where to look

| | |
|---|---|
| `~/pw/slurm-k8s/` on the controller | the cluster's files: `kubeconfig` (its admin), `ca.crt`, `workers.json` (the pools it was created with), `volumes/` |
| `~/pw/slurm-k8s/workers/<job id>.out` | each worker job's output |
| `sudo journalctl -u rke2-server`, `-u slurm-k8s-autoscaler` | the control plane and the autoscaler's provider |
| `kubectl -n kube-system logs deployment/cluster-autoscaler` | why the autoscaler did or did not scale |
| `kubectl describe pod <pod>` | `TriggeredScaleUp`, or `NotTriggerScaleUp` with the reason |

On the controller, `kubectl` is `/var/lib/rancher/rke2/bin/kubectl`, with
`KUBECONFIG` set to the file above.

## Limits

- Nobody watches the cluster once its run has ended. Its services restart
  themselves and with the node; when something stays broken, the next run of the
  workflow says what, and asks for a removal when it cannot repair it.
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
GPU partition: the cluster started with a pod on a new worker, for each kind of
pool; the workflow run again on it; the workers released; the cluster removed;
a cancel during the installation; the connection to a registration left
unchanged; and two failures, a partition that does not exist and a registration
the platform refuses. They run in that order on one cluster: all but the first
of each kind act on the cluster the one before left. The stop and start of the
SLURM cluster, its destroy, a removal with a worker in use and a controller that
comes back under another public name were run by hand between those runs, as
described above.

## Requirements

A SLURM cluster whose controller and compute nodes have `sudo` without a
password, systemd, the same processor architecture, and a home directory shared
between them that the nodes' root can read (no root squash). `python3` with
`venv` on the controller. Outbound internet: the controller for the RKE2 release,
the provider's Python packages and, with a GPU pool, Helm and the GPU Operator's
chart; every node for the container images. The compute nodes must reach the
controller's ports 9345 and 6443, and the nodes each other on UDP 8472 and TCP
10250.
