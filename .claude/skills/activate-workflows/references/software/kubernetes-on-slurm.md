# Kubernetes on SLURM: RKE2, Cluster Autoscaler and the GPU Operator (`workflows/slurm-k8s`)

> What building and running a Kubernetes cluster whose worker nodes are SLURM jobs
> taught, verified on an AWS SLURM cluster of canary.parallel.works (Rocky 9.8,
> SELinux permissive on the controller and the compute nodes, Tesla T4 nodes with the
> NVIDIA driver 615 and container toolkit 1.20 in the image) in December 2026 with RKE2
> v1.36.7+rke2r1, Cluster Autoscaler 1.36.2, GPU Operator v26.3.3, grpcio 1.80.1 on
> the system's Python 3.9. The workflow ran on k3s until then (2026-12-10, git
> history); RKE2 is the distribution NVIDIA Run:ai supports.

## RKE2

- **Install from the release's tarball, with the release's own script**:
  `INSTALL_RKE2_ARTIFACT_PATH=<dir> INSTALL_RKE2_TYPE=server|agent sh install.sh`,
  the directory holding `install.sh` (`https://raw.githubusercontent.com/rancher/rke2/<tag
  with + as %2B>/install.sh`), `rke2.linux-amd64.tar.gz` and `sha256sum-amd64.txt`
  of the release. It checks the sum, unpacks into `/usr/local` and neither enables
  nor starts anything. One download on the shared filesystem (42 MB) serves the
  controller and every worker, with no package repository on any node. Without
  the variable the script takes the RPM route on a RHEL family node.
- **The tarball carries its own uninstall**: `bin/rke2-uninstall.sh` and
  `bin/rke2-killall.sh` (the first calls the second from its own directory).
  Extract the two before installing and the teardown has them whatever state the
  installation was cut in. The uninstall also removes every `rke2-*` package
  (`rke2-selinux`). It leaves `/run/k3s` (containerd's sockets), an empty
  `/opt/cni`, and the empty iptables chain `FLANNEL-POSTRTG`.
- **`kubectl`, `crictl` and `ctr` are in `/var/lib/rancher/rke2/bin`**, a link the
  server makes at its first start, executable by every user; the admin kubeconfig
  is `/etc/rancher/rke2/rke2.yaml` (root only). containerd's socket is
  `/run/k3s/containerd/containerd.sock`.
- **An agent joins at port 9345** (`server: https://<controller>:9345`), the
  supervisor's; the API server stays on 6443. `agent-token-file` on the server and
  `token-file` on the agent keep the token off every command line.
- **Per-node settings go in a drop-in**, `/etc/rancher/rke2/config.yaml.d/*.yaml`:
  `node-label+:` appends to the labels of the main file where `node-label:` would
  replace them. The install script takes no agent arguments.
- **`systemctl start rke2-agent` returns only once the agent has reached the
  server**, and waits for ever on one that is gone: start it with `--no-block` and
  watch `systemctl is-active` (`activating`, then `active`).
- **Name a worker after its job** (`node-name: slurm-<pool>-<job id>`): SLURM hands
  the same hostname to later jobs, and RKE2 refuses a node whose name it knows with
  another node password. The provider ID is `rke2://<node name>`.
- **The agent runs as a systemd service, outside the job's cgroup**, so `scancel`
  alone leaves it and its pods on a node SLURM believes free. A transient unit
  (`systemd-run`) that watches the batch script's pid and runs the uninstall when
  it is gone covers every way a job ends, a `SIGKILL` included. Start it before
  the installation and it also removes one that was cut short. The controller had
  the same guard while the cluster lived with its run; it went when the cluster
  became one that outlives its run (the section below).
- **The helm jobs of RKE2's packaged components tolerate no taint** unless the
  component is a bootstrap one (canal, CoreDNS): with `node-taint` in the server's
  config, `helm-install-rke2-metrics-server` and `helm-install-rke2-runtimeclasses`
  stay Pending on a cluster with no worker, and the autoscaler starts one for them.
  Start the server untainted, wait for every job in `kube-system` to succeed, then
  `kubectl taint`.
- **Values for a packaged component**: a `HelmChartConfig` named after it, in a file
  under `/var/lib/rancher/rke2/server/manifests/` before the first start. Two are
  needed here (`app/manifests/rke2-components.yaml`). The metrics server's pods
  have no toleration either. CoreDNS comes with an autoscaler and a required
  anti-affinity between its replicas: the second replica lands on the first worker
  and can go nowhere else, so the autoscaler never releases that worker (`Node ...
  is not suitable for removal: can reschedule only 0 out of 1 pods`). One replica,
  no autoscaler, on the controller.
- **RKE2 mounts every file named in a `kube-apiserver-arg` into the API server's
  pod, one by one** (`hostPath` of type `File`): a file renamed over the original
  never shows inside. Write `--authentication-config`'s file in place (`tee`); the
  API server then reloads it in under 10 s (`reloaded authentication config` in the
  pod's log), so the OIDC audience is set after the cluster is up.
- **Structured authentication (`--authentication-config`)**: `jwt: []` is accepted.
  RKE2 stops setting `--anonymous-auth=false` when the file is given: say
  `anonymous: {enabled: false}` in it (an unauthenticated request then gets 401).
  The equivalent of the platform's documented flags is `claimMappings.username:
  {claim: sub, prefix: "<issuer>#"}` and `groups: {claim: groups, prefix:
  "parallelworks:"}`.
- **The API server's CA can be given back to a new install**: `server-ca.crt` and
  `server-ca.key` alone, placed in `/var/lib/rancher/rke2/server/tls` before the
  first start, are kept and the other authorities are created anew (same
  fingerprint across two installs), so a registration that trusts it stays valid.
- **NetworkManager must not manage the pod network's interfaces**: RKE2's
  documentation gives `/etc/NetworkManager/conf.d/rke2-canal.conf`, which only
  its RPM installs (`app/rke2-canal.conf`).
- **SELinux enforcing**: the tarball has no policy. Install `rke2-selinux` first
  (repository `https://rpm.rancher.io/rke2/stable/common/centos/<major>/noarch`,
  reachable with `dnf --repofrompath` and no repo file) and set `selinux: true`;
  the install script then relabels what it unpacked. Written from RKE2's
  documentation and its install script: no node here was enforcing.
- **A `umask 077` in the script reaches the installer through `sudo`**: keep the
  run's secrets private with the mode of their directory instead.
- **`sudo journalctl --follow` started by a step outlives the step**, and its user
  cannot signal it (it is root's): end it with `sudo pkill -f "[j]ournalctl -u <unit>
  --follow"` from the script's exit trap and from the teardown.
- **The local-path provisioner takes a shared filesystem**
  (`"sharedFileSystemPath"` with `"nodePathMap": []` in its config, a storage class
  with `volumeBindingMode: Immediate`): volumes without node affinity, which is what
  a cluster whose nodes come and go needs. RKE2 ships no storage class. Give the
  provisioner its own `--provisioner-name`, `--configmap-name` and
  `--service-account-name`, and `--allow-unsafe-helper-pod-template` to give the
  helper pod a node selector and tolerations. With SELinux enforcing, label the
  directory `container_file_t`.
- **The images come from the registry at every worker's start** (`rancher/rke2-runtime`,
  `hardened-kubernetes`, `hardened-calico`, `hardened-flannel`, the pause image),
  which still makes a node Ready within a minute of its job's start.

## A cluster that outlives its run, and a SLURM cluster that is stopped

- **The control plane survives a stop and start of its node** (canary.parallel.works,
  AWS, 2026-12-15) once `rke2-server` and the provider's unit are enabled: the
  controller kept its disk and both of its addresses, the API server answered 61 s
  after boot, the provider reaped the Node objects of the jobs that were gone, the
  autoscaler submitted a new job for the pod that waited, and a Deployment with a
  volume of the `shared` class ran again on the new worker 7 min after boot with
  the file it had written before the stop. No run of the workflow was needed; the
  run that followed took 17 s and found the cluster in order.
- **The platform does not stop a SLURM cluster with compute nodes up** (`pw cluster
  stop`: "Cluster nodes are still active", the API, so the web page too), and a
  cancelled worker job is submitted again while a pod waits for it. The action
  `release` therefore stops the provider's unit (enabled, so it starts with the
  node) before it cancels the jobs; SLURM powered the nodes down 270 s later
  (`SuspendTime=300`), and the stop went through.
- **The run installs, proves and ends; a mark of readiness decides its cleanup.** A
  step's `cleanup:` runs when its job ends, success included, so `cleanup.sh`
  removes the installation unless `/var/lib/slurm-k8s/ready` is there, and the
  mark is written only once the autoscaler reported every pool, by a step of the
  same job. A failure or a cancel before that leaves nothing; after it the cluster
  stays. A later run reads the owner file and the mark in its preflight and only
  checks: it starts what is stopped and never reinstalls over a cluster that holds
  state. What it cannot repair it names, and asks for the removal.
- **The removal keeps the owner file until its last check is clean**, and names
  what it could not remove: one that dropped the file first reported a half-removed
  installation as clean (2026-12-10). It cancels the worker jobs by name after
  stopping the provider that submits them, and a `squeue` that fails is not "no
  jobs".
- **What a later run may change, and whose cluster it is** (2026-12-15, after a
  review before the pull request). The cluster keeps its pools, its autoscaler's
  settings and its versions from the run that installed it (`cluster.env` carries
  the idle and start times the scale test needs); a later run applies only the
  connection to the platform and the API server's public address. An address the
  form gave stays until the form gives another, so a run that leaves the input
  empty does not move a cluster off its DNS name; the SLURM cluster's own address
  is followed instead. The API server accepts one registration's ID at a time, and
  a run that replaces it says so in a warning. The owner file names the account
  that installed the cluster: its files are in that account's home directory and
  its worker jobs are that account's, so a run of any other account stops in the
  preflight, whatever its action.
- **What makes a restart work**: nothing of the cluster under a run's directory
  (the provider's script, its generated gRPC code, the worker's scripts, the
  kubeconfig, the volumes: all in `~/pw/slurm-k8s`), worker jobs named after the run
  that installed the cluster, which later runs read from the owner file, and a
  provider unit with `Restart=always` and `RequiresMountsFor` the cluster's
  directory.
- **The API server's public names are a file of their own**
  (`/etc/rancher/rke2/config.yaml.d/tls-san.yaml`), so a run that finds the
  controller at another address rewrites that file alone and restarts
  `rke2-server`, which then serves a certificate with the new name.
- **A destroy takes the disk, and the cluster with it**; the home directory too on
  a cluster that keeps it on the controller. Run for real on 2026-12-15: the
  destroy of the SLURM cluster with Kubernetes on it took 2.5 min and asked for
  nothing first, the provisioning 4 min, and the run that followed installed
  anew, replaced the CA certificate in the registration (same ID) and connected,
  in 2 min 25 s. A cluster's files found without its node, as a home directory that
  outlives the controller would leave them, are moved to
  `~/pw/slurm-k8s.lost-<date>` (tried with files put there by hand).
- **A new public name is followed in one run** (2026-12-15, the form's address set
  to an sslip.io name of the same controller): `tls-san.yaml` rewritten,
  `rke2-server` restarted, the registration's endpoint replaced and the platform
  connected at the new name, in 1 min. The same run with a name that does not
  resolve ends in error at the registration and leaves Kubernetes serving; the
  next run with the right address puts both back.

## NVIDIA GPU Operator

- **Helm with RKE2's one value**: `toolkit.env: CONTAINERD_SOCKET=/run/k3s/containerd/containerd.sock`
  (`app/manifests/gpu-operator-values.yaml`). The operator finds a driver the node's
  image already has and skips its own.
- **Its own pods on the controller**: the operator's default affinity only prefers a
  control-plane label with an empty value, and RKE2's is `"true"`. Require the
  label for the operator, and give node feature discovery's master and garbage
  collector a node selector (the collector also a toleration).
- **A new GPU node offers `nvidia.com/gpu` about 50 s after it joins.** The toolkit
  restarts the RKE2 agent on the node at about that moment: a pod scheduled right
  then can log one failed image pull (`rpc error: code = Unavailable ... EOF`)
  and starts on the retry.
- **Runtime classes**: RKE2's packaged `rke2-runtimeclasses` creates `nvidia`,
  `nvidia-experimental` and `crun`; the operator adds `nvidia-cdi` and
  `nvidia-legacy`. In that order they coexist. With the operator first, RKE2's
  helm job fails for ever (`forceConflicts enabled when serverSideApply disabled`).
- **`nvidia-smi` does not run in busybox** (`libdl.so.2: cannot open shared object
  file`), although the device and the binary are injected: test with a glibc image
  (`nvcr.io/nvidia/cuda:<version>-base-ubi9`).
- **What it leaves on a node**: `/usr/local/nvidia` and `/run/nvidia` (the toolkit;
  remove them only where the image did not have them) and its two files in
  `/var/run/cdi`.

## Cluster Autoscaler with the external gRPC provider

- **The protocol is `cloudprovider/externalgrpc/protos/externalgrpc.proto` of the
  release's tag**, and the image is of the cluster's Kubernetes minor version (1.36
  and 1.37 differ in three fields). Since 1.3x the node template travels as `bytes
  nodeBytes`, a serialized core/v1 `Node`: a ten-message proto that keeps the
  upstream field numbers produces it (`app/autoscaler/node.proto`), with no
  Kubernetes dependency. Generate the Python code at install time with
  `grpcio-tools`.
- **mTLS takes a server certificate with `subjectAltName=IP:127.0.0.1`** for
  `address: "127.0.0.1:<port>"` in the cloud config; `grpc_timeout` is a duration
  string. The autoscaler pod reaches a provider on the node's loopback with
  `hostNetwork: true`.
- **Return `UNIMPLEMENTED` by setting the code on the context**, not by leaving the
  method out: the generated base class raises, and grpc logs a traceback per call
  (`NodeGroupGetOptions` is called every loop).
- **`GRPC_ENABLE_FORK_SUPPORT=0`** for a server that runs subprocesses, or every
  `squeue` logs `Other threads are currently calling into gRPC, skipping fork()
  handlers`.
- **A provider can be stateless about sizes**: target size = the pool's live jobs in
  `squeue`, instances = those jobs as `rke2://<node name>`. What `squeue` cannot say
  is which jobs the provider cancelled itself and which ended before their node
  joined; the latter are reported as instances with `errorInfo` until the autoscaler
  deletes them, which is what makes it back the pool off instead of submitting
  again at once.
- **The autoscaler never deletes a Node object**: the provider does, for every node
  whose job is over, or the node stays `NotReady` and its pods are never rescheduled.
- **Anything that cannot move keeps a worker for ever**: a pod of a system
  Deployment that landed on it and tolerates no other node, a Job that keeps
  restarting there. `kubectl -n kube-system logs deployment/cluster-autoscaler |
  grep "not suitable for removal"` names the node; pin every cluster service to the
  controller (node selector and toleration) before the first worker joins.
- **Flags that matter on a small cluster**: `--unremovable-node-recheck-timeout`
  (default 5 m: a node found busy once is not looked at again for that long, which
  comes on top of `--scale-down-unneeded-time`), `--scale-down-delay-after-add`
  (default 10 m), `--skip-nodes-with-system-pods=false` (or a `kube-system` pod that
  lands on a worker keeps it forever), `--enforce-node-group-min-size=true` for a
  pool minimum above zero, `--expander=priority,least-waste` with the
  `cluster-autoscaler-priority-expander` ConfigMap for an order between pools.
- **1.36 waits three loops before it scales up for a new pod** (`Unschedulable pods
  are very new, waiting one iteration for more`): the job is submitted 30 s after
  the pod appears, with a 10 s scan interval.
- **A cloud partition's SLURM node says 1 MB of memory and no GPU**; the platform's
  catalog has the truth: `pw api auth/whoami/organization`, `pw cluster definition
  get <cluster>` (`partitions[].instanceType`, `region`) and `pw api
  organizations/<org>/clouds/<PW_CSP>/regions/<region>/instance-types` (a map of
  type to `memoryGb`, `vcpus`, `gpus`). The catalog counts vCPUs; the platform
  starts AWS instances with hyperthreading off, so a node has half of them, which
  SLURM reports right. `pw` answers those inside a run only: on a cloud cluster's
  controller nothing is signed in outside one.
- **A GPU pool's taint**: `nvidia.com/gpu=present:NoSchedule` in the node template
  and the agent's config, the toleration `ExtendedResourceToleration` adds to a pod
  that asks for a GPU, and the autoscaler choosing the GPU pool for it (`pod
  triggered scale-up: [{gpu 0->1}]`). The GPU Operator's daemonsets tolerate that
  key by default.

## A scheduler with quotas and GPU fractions on top (NVIDIA KAI Scheduler)

Verified on 2026-12-14 with KAI Scheduler v0.19.2, the open-source engine of NVIDIA
Run:ai's scheduler (its queues are `scheduling.run.ai` objects), installed with Helm
on a running cluster of the workflow. Run:ai itself has not been run here; its
documentation covers Karpenter only.

- **Its pods on the controller**: `global.nodeSelector` and `global.tolerations`, and
  `global.daemonsetsTolerations` for a GPU pool's taint (Run:ai's charts have the
  same three: `global.affinity`, `global.tolerations`,
  `clusterConfig.daemonSetsTolerations`).
- **The autoscaler reacts to a pod that waits on another scheduler**: KAI sets
  `PodScheduled=False` with reason `Unschedulable` (`No node in the default node-pool
  has GPU resources`), which is all Cluster Autoscaler reads, whatever the pod's
  `schedulerName`. A pod with `nvidia.com/gpu` in its resources also gets the GPU
  pool's toleration from the API server and runs on a tainted GPU node.
- **A pod the scheduler holds back over its queue's limit gets a node too**, since it
  is `Unschedulable` as well (`OverLimit: ... has reached the allowable limit of
  GPUs`): two 1-GPU pods in a queue limited to one GPU made the autoscaler start two
  nodes, and the second node stayed, idle, for the five minutes the first pod ran,
  with an idle time of two. The autoscaler counts the waiting pod as fitting on that
  node, so the node is never unneeded. NVIDIA's documentation names the same
  friction with Karpenter and gives no setting against it: keep a pool's maximum
  within what the quotas can use.
- **A pod that asks for a fraction of a GPU does so in an annotation**
  (`gpu-fraction: "0.5"`), with nothing in its resources. Three consequences:
  - It does not get the GPU pool's toleration, and cannot use a tainted GPU node
    (`2 node(s) had untolerated taint(s)` with two idle ones): turn the form's **Keep
    GPU nodes for pods that ask for a GPU** off.
  - To the autoscaler it is a CPU pod. With the GPU nodes tainted and a CPU pool, a
    CPU node was started two seconds after the pods appeared. Untainted, the first
    pool listed is grown for it: list the GPU pool first.
  - A GPU node with CPUs to spare and no GPU left looks free to the autoscaler.
    `global.clusterAutoscaling=true` adds KAI's node-scale-adjuster, which creates a
    "scaling pod" that asks for a whole GPU for every GPU's worth of waiting
    fractions (namespace `kai-scale-adjust`): from an empty cluster, two half-GPU
    pods gave one scaling pod and `pod triggered scale-up: [{gpu 0->1}]`.
- **The reservation pod does not keep an idle node**: for the fractions on one GPU,
  KAI runs a pod that holds the whole `nvidia.com/gpu` (namespace
  `kai-resource-reservation`, no owner, annotated `karpenter.sh/do-not-disrupt`).
  The autoscaler leaves a node with such a pod alone, which is right while the
  fractions run; the pod was gone within 20 s of the last fraction pod ending, and
  the node was released after the idle time.

## What NVIDIA Run:ai asks of the cluster besides (tried without Run:ai, 2026-12-14)

Run:ai v2.26 supports Kubernetes 1.34 to 1.36 on RKE2 (not k3s) with the GPU Operator
25.10 to 26.3, and wants an ingress controller, the kube-prometheus-stack, and a DNS
name with a certificate on port 443 (an IP address is refused; a private CA is
supported, `global.customCA.enabled`). Its documentation asks 10 CPUs and 20 GB of a
system node for the cluster's services and 10 CPUs and 12 GB more for a self-hosted
control plane.

- **HAProxy's ingress controller on the controller node's ports 80 and 443**
  (`haproxytech/kubernetes-ingress` 1.58.2, the controller Run:ai's documentation
  recommends): `controller.kind: DaemonSet`, `controller.daemonset.useHostPort: true`,
  a node selector and a toleration for the controller under `controller`, and the
  same two again under the top-level `crdjob`: the chart's install job tolerates
  nothing otherwise, waited for a worker, and failed the release from there.
- **kube-prometheus-stack on the controller** (96.2.1): node selector and toleration
  under `prometheusOperator`, `prometheusOperator.admissionWebhooks.deployment` and
  `.patch`, `prometheus.prometheusSpec`, `alertmanager.alertmanagerSpec` and
  `kube-state-metrics`; the node exporter is a daemonset that tolerates everything.
- **The controller with all of that** (RKE2, the GPU Operator, the autoscaler, the
  ingress controller and the Prometheus stack) had 2.2 CPUs and 5.5 GiB requested.
- **`workflows/slurm-k8s/runai/prepare.sh` does the above on a running cluster** in
  35 s, with a certificate authority, a certificate for `runai.<address with
  dashes>.sslip.io` and its wildcard, and the secrets under the names Run:ai's
  documentation gives (`runai-backend-tls` and `runai-ca-cert` in `runai-backend`;
  `runai-cluster-domain-tls-secret`, `runai-cluster-domain-star-tls-secret` and a
  labelled `runai-ca-cert` in `runai`). The ingress controller's default
  certificate (`controller.defaultTLSSecret`) is the same one, so the name answers
  404 under it before Run:ai exists, which is the script's own check.
- **Run:ai itself takes an NGC API key of an entitled organization**: without one
  `helm repo add https://helm.ngc.nvidia.com/nvidia/runai` answers `401
  Unauthorized`, and the images are on `nvcr.io` behind the same key (pull secret
  `runai-reg-creds`). `runai/install.sh` is the installation written from the
  documentation and the API reference (charts `runai/control-plane` and
  `runai/runai-cluster`, `global.tolerations` and a required `global.affinity` on
  `node-role.kubernetes.io/runai-system` to keep both on the controller, a token
  from `POST /api/v2/token` with the administrator's password, `POST
  /api/v1/clusters`, `GET /api/v1/clusters/<uuid>/cluster-install-info`, `POST
  /api/v1/org-unit/projects`, `POST /api/v1/workloads/trainings`). It has not been
  run past the repository's refusal of a key that is not one.

## Timeline on the cloud cluster (idle time 2 min)

The control plane, with the GPU Operator and the autoscaler, was ready 1 min 40 s
after the script started (40 s of it the RKE2 server's first start). A pod that
needed a worker: job submitted 30 s after the pod was created, job running 4 min
30 s later (the instance's boot), node registered 15 s after that and Ready within
45 s of the job's start; on a GPU node the GPU was offered 50 s after the node
joined. An empty node was removed and its job cancelled about 2 min after its last
pod ended; the worker's own cleanup took 11 s, and the controller was clean 35 s
after the cluster's script ended.

## Connecting the cluster to the platform

- **The platform dials the registered `https` endpoint directly** and needs the CA
  certificate of a private CA (`/var/lib/rancher/rke2/server/tls/server-ca.crt`), a
  certificate SAN for the registered host (`tls-san`), and the binding of the group
  `parallelworks:cluster-admins` to `cluster-admin`. The cluster's ID, the OIDC
  audience, is assigned at registration and listed by `pw kube ls -o json`.
- **Registering does not dial the cluster**: the platform only checks that the
  endpoint is a public address (`CreateClusterHandler`), so a cluster can be
  registered before its port is open or its API server knows the ID.
- **A run on the cluster's controller can do the whole check with its own key**:
  `pw kube ls -o json` (the ID, and `cpus` above zero once the platform reaches the
  API server), `pw kube token <name>` (a token the API server must accept), `pw kube
  auth <name>` into a scratch `KUBECONFIG` (the registered endpoint and CA).
- **A cloud cluster's controller keeps its disk over a stop and start and gets a new
  public address** (canary.parallel.works, 2026-12-14), unless its definition names
  an address of the platform's (`ipAddress`, an IP resource created with `POST
  organizations/<org>/users/<user>/ips`; the definition only changes while the
  cluster is off). With one, the registration's endpoint and CA hold for every run
  until the cluster is destroyed.
- **The network's firewall decides who reaches port 6443**: by default only 22 is
  open from outside the cluster's network (`firewallRules` of the cloud account's
  network, changed with a `PATCH` that also carries the network's `regions`; the
  security group follows within seconds). A node that calls its own public address
  comes back in from outside too: a rule has to admit that address, and the NAT
  address of the compute nodes, for anything in the cluster that uses a public
  name (Run:ai's services).
- **Who calls the API server from the platform** (canary.parallel.works,
  2026-12-14, the SYNs on port 6443 during a series of Kubernetes workflow runs):
  the user workspace's address for every `kubectl` of a workflow's jobs, and one
  other address for the platform's own calls (the cluster's CPUs and memory on the
  Kubernetes page). The address the platform provisions controllers from never
  called it. With the rule narrowed to the workspace's address alone (2026-12-15),
  a JupyterLab run started from the CLI with its namespace given completed as
  before, its pod on a worker; the platform listed the cluster with 0 CPUs, `GET
  organizations/<org>/kubernetes/<name>/namespaces` (what a form's namespace field
  reads) answered 500 within three seconds, `kubectl` from a machine
  outside the rule timed out, and `connect_platform` stayed in its last wait, where
  it now fails the run at its time limit.
- **A registration's endpoint or CA certificate changes only while the platform
  reaches the cluster** (canary.parallel.works, 2026-12-15): `PATCH
  organizations/<org>/kubernetes/<name>` with `{"name", "endpoint", "caCert"}`
  (the PEM in base64; an organization administrator) answered 400
  `kubernetes_cluster_unreachable` while port 6443 admitted the workspace's address
  alone, and 204 seconds after the rule also admitted the address of the platform's
  own calls: it asks the new endpoint for its version under the new CA before it
  stores them. The ID stays, so a run already waiting connects without a restart.
- **The check of a stale registration needs `kubectl` on the PATH**: `pw kube auth`
  writes the kubeconfig by calling it, and RKE2's is under
  `/var/lib/rancher/rke2/bin` only. With its output discarded the check read an
  empty kubeconfig and said nothing about a registration that held the CA of a
  controller since destroyed; `connect-platform.sh` now passes that directory and
  says when it could not read the registration (2026-12-15, the warning seen on a
  run started before the registration was updated).
- **A run registers its cluster on the platform with its own key** (`permissions:
  ['*']`, the launcher an organization administrator; canary.parallel.works,
  2026-12-15, `connect-platform.sh`). `pw api -q .organizationAdmin auth/session`
  answers `true` or `false` in the first job, before anything is installed, and
  `.organization` names the organization of the routes. `POST
  organizations/<org>/kubernetes` with `{"name", "endpoint", "caCert"}` (the PEM as
  it is, where the `PATCH` wants it in base64) creates the registration without
  calling the cluster and answers its `id`; the `PATCH` is the one that needs the
  platform to reach the cluster, and the API server to accept the registration's ID
  already, so the audience is written first. An endpoint the platform cannot
  resolve is refused with `Unknown error`
  (`tests/general/fail-registration-refused.json`).
- **The registration's name is not a form input**: `k8s<SLURM cluster>-<its owner>`
  (`inputs.resource.name` and `inputs.resource.namespace`, lowercase, anything but
  letters, digits and hyphens made a hyphen). A name the user picks from the
  platform's clusters can be another cluster's, whose endpoint and certificate an
  update would replace; the owner, not the launcher, keeps one registration per
  SLURM cluster, which matters because the API server accepts one ID at a time.
- **Forcing each path of the registration on one controller** (2026-12-15): the
  create path by deleting the registration (`DELETE
  organizations/<org>/kubernetes/<name>`); the update path by creating it again
  with a throwaway self-signed certificate, which the creation does not check; the
  time limit with `kubernetes.api_address` set to a public address of the same
  network that answers nothing (the compute nodes' NAT address) and a limit of two
  minutes: the run retried, ended in `error` naming the firewall, left the
  registration as it was and the controller clean.
- **`pw cluster events <cluster>` shows what a "restart" was**: a `cluster:destroy`
  followed by `cluster:start` gives a new controller with an empty disk (its
  hostname carries the next number), so the CA is a new one, where `pw cluster
  stop` and `start` kept both.
- **Verified end to end on RKE2** (2026-12-14): with the cluster registered and the
  run started with its name, `connect_platform` wrote the registration's ID as the
  audience, the API server accepted the run's token ten seconds later as
  `https://canary.parallel.works/api/oidc#user:<user>` in
  `parallelworks:cluster-admins`, and within a minute of port 6443 opening the
  platform listed the cluster's CPUs and the job completed. The repository's
  Kubernetes workflows then ran on it unchanged (mlflow, openvscode, jupyterlab,
  kasmvnc, ollama-openwebui, metabase, pgadmin4 and postgres, standalone and
  hybrid; the test kept is
  `workflows/jupyterlab/tests/k8s/k8sclaudeawsrke2-alvaro-gpu.json`, on the
  registration the workflow makes): their pods make the autoscaler
  start a node, which fits their 600 s wait for the deployment when the instance
  boots in about five minutes, and a pod that asks for `nvidia.com/gpu` lands on a
  GPU pool's node without a toleration in the workflow.
- **The certificate authority can be carried to a controller provisioned anew**:
  `/var/lib/slurm-k8s/server-ca` copied there (root, mode 600) before the first run
  made RKE2 serve the certificate the registration already trusted, so a cluster
  moved to another cloud network kept its registration with its fixed address.
