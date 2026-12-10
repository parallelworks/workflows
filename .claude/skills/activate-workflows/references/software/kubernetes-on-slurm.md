# Kubernetes on SLURM: k3s and Cluster Autoscaler (`workflows/slurm-k8s`)

> What building and running a Kubernetes cluster whose worker nodes are SLURM jobs
> taught, verified on an AWS SLURM cluster (Rocky 9.8, controller with SELinux
> enforcing, compute nodes permissive) in December 2026 with k3s v1.37.3+k3s1,
> Cluster Autoscaler 1.37.0, grpcio 1.80.1 on the system's Python 3.9.

## k3s

- **Install from the release's own script, pinned by the tag**:
  `https://raw.githubusercontent.com/k3s-io/k3s/<tag with + as %2B>/install.sh`.
  `INSTALL_K3S_SKIP_ENABLE=true` writes the unit and the uninstall script without
  enabling or starting it. With SELinux enforcing the script installs `k3s-selinux`
  with dnf, which took most of the install (over two minutes of three).
- **A worker needs no download**: copy the server's `/usr/local/bin/k3s` to the shared
  filesystem and run the same script on the node with `INSTALL_K3S_SKIP_DOWNLOAD=true
  INSTALL_K3S_SKIP_START=true INSTALL_K3S_SKIP_ENABLE=true ... install.sh agent`, the
  server and `token-file` in `/etc/rancher/k3s/config.yaml` so the token is never on a
  command line. The node was Ready 14 s after its job started.
- **Give the workers `agent-token-file`'s token, not the server token**: it joins
  agents only.
- **Name a worker after its job** (`--node-name slurm-<pool>-<job id>`): SLURM hands
  the same hostname to later jobs, and k3s refuses a node whose name it knows with
  another node password. The provider ID is `k3s://<node name>` whatever the kubelet
  is given.
- **The agent runs as a systemd service, outside the job's cgroup**, so `scancel`
  alone leaves it and its pods on a node SLURM believes free. A transient unit
  (`systemd-run`) that watches the batch script's pid and runs
  `k3s-agent-uninstall.sh` when it is gone covers every way a job ends, a `SIGKILL`
  included; a `trap` in the batch script covers `TERM` only, and has `KillWait` (30 s)
  to finish. The same on the controller: a guard unit removes the cluster when the
  workflow step that owns it is gone.
- **`--disable gateway-api-crd`** beside `traefik`: 1.37 installs the Gateway API
  CRDs with a Helm job that does not tolerate the control-plane taint, so on a
  cluster with no worker it stays Pending and makes the autoscaler start one.
- **Structured authentication (`--authentication-config`) is reloaded when the file
  changes**, in under 10 s (`reloaded authentication config` in `journalctl -u k3s`),
  so the OIDC audience is set after the cluster is up. `jwt: []` is accepted. k3s
  stops setting `--anonymous-auth=false` when the file is given: say
  `anonymous: {enabled: false}` in it. The equivalent of the platform's documented
  flags is `claimMappings.username: {claim: sub, prefix: "<issuer>#"}` and
  `groups: {claim: groups, prefix: "parallelworks:"}`.
- **A `umask 077` in the script reaches the installer through `sudo`**: the rancher
  repo file it writes is then unreadable to the user (`dnf repoquery --enablerepo
  'rancher-k3s-common*'`: `Unknown repo`), and `/etc/rancher/k3s` untraversable. Keep
  the run's secrets private with the mode of their directory instead.
- **`k3s kubectl` as a user warns on every call** (`open
  /etc/rancher/k3s/config.yaml.d: permission denied`) when `/etc/rancher/k3s` is not
  world-readable, which a `sudo mkdir` under `umask 077` makes it. Create it with
  `install -d -m 755`; nothing secret is in `config.yaml` when the token is a file.
- **`k3s-uninstall.sh` leaves `/etc/rancher/node`** (the node's k3s password) and
  removes the `k3s-selinux` package again.
- **A step cancelled while `install.sh` runs kills the installer too**, root or not,
  before it has written `k3s-uninstall.sh`: the binary, `/var/lib/rancher/k3s` (the
  binary unpacks itself there the first time it is called), `/var/lib/kubelet`, the
  rancher repo file and a half-installed `k3s-selinux` stay, and the next install
  finds them. The teardown removes that list itself when the uninstall script is
  missing (`app/teardown.sh`; recorded by `tests/general/claudeawsgpu-cancel-during-install.json`,
  whose first run reported `leftover:files`).
- **The API server's CA can be given back to a new install**: `server-ca.crt` and
  `server-ca.key` placed in `/var/lib/rancher/k3s/server/tls` before the first start
  are kept and the other authorities are created anew, so two installs serve the
  same CA (same fingerprint across two runs) and a registration that trusts it stays
  valid.
- **`sudo journalctl --follow` started by a step outlives the step**, and its user
  cannot signal it (it is root's): end it with `sudo pkill -f "[j]ournalctl -u <unit>
  --follow"` from the script's exit trap and from the teardown.
- **The packaged local-path provisioner takes a shared filesystem**
  (`"sharedFileSystemPath"` with `"nodePathMap": []` in its config, a storage class
  with `volumeBindingMode: Immediate`): volumes without node affinity, which is what
  a cluster whose nodes come and go needs. A second provisioner needs its own
  `--provisioner-name`, `--configmap-name` and `--service-account-name`, and
  `--allow-unsafe-helper-pod-template` to give the helper pod a node selector and
  tolerations. With SELinux enforcing, label the directory `container_file_t`.
- **A pod scheduled on a node in its first seconds logs one `FailedCreatePodSandBox
  ... /run/flannel/subnet.env: no such file`** and starts on the retry.

## Cluster Autoscaler with the external gRPC provider

- **The protocol is `cloudprovider/externalgrpc/protos/externalgrpc.proto` of the
  release's tag.** Since 1.3x the node template travels as `bytes nodeBytes`, a
  serialized core/v1 `Node`: a ten-message proto that keeps the upstream field
  numbers produces it (`app/autoscaler/node.proto`), with no Kubernetes dependency.
  Generate the Python code at install time with `grpcio-tools`.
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
  `squeue`, instances = those jobs as `k3s://<node name>`. What `squeue` cannot say
  is which jobs the provider cancelled itself and which ended before their node
  joined; the latter are reported as instances with `errorInfo` until the autoscaler
  deletes them, which is what makes it back the pool off instead of submitting
  again at once.
- **The autoscaler never deletes a Node object**: the provider does, for every node
  whose job is over, or the node stays `NotReady` and its pods are never rescheduled.
- **Flags that matter on a small cluster**: `--unremovable-node-recheck-timeout`
  (default 5 m: a node found busy once is not looked at again for that long, which
  comes on top of `--scale-down-unneeded-time`), `--scale-down-delay-after-add`
  (default 10 m), `--skip-nodes-with-system-pods=false` (or a `kube-system` pod that
  lands on a worker keeps it forever), `--enforce-node-group-min-size=true` for a
  pool minimum above zero, `--expander=priority,least-waste` with the
  `cluster-autoscaler-priority-expander` ConfigMap for an order between pools.
- **A cloud partition's SLURM node says 1 MB of memory**; the platform's catalog has
  the truth: `pw api auth/whoami/organization`, `pw cluster definition get <cluster>`
  (`partitions[].instanceType`, `region`) and `pw api
  organizations/<org>/clouds/<PW_CSP>/regions/<region>/instance-types` (a map of
  type to `memoryGb`, `vcpus`, `gpus`). The catalog counts vCPUs; a node with
  hyperthreading off has half of them, which SLURM reports right.

- **GPU pools are verified up to the job** (2026-12-10): the pool's GPU count from the
  catalog, the `nvidia.com/gpu=present:NoSchedule` taint in the template, the
  toleration `ExtendedResourceToleration` adds to a pod that asks for a GPU, and the
  autoscaler choosing the GPU pool for it (`pod triggered scale-up: [{gpu 0->1}]`).
  The node never came: the zone had no capacity for the instance type (`pw cluster
  nodes` showed it `failed`, the job stayed `CF`), so the device plugin and a pod
  seeing its GPU are not verified.

## Timeline on the cloud cluster (c5.4xlarge workers, idle time 2 min)

The control plane was ready 2 min 26 s after the run was launched. A pod that needed
a worker: job submitted 11 s after the pod was created, node Ready 4 min 54 s later
(the instance's boot; 14 s on a node SLURM had not powered down yet), pod running
seconds after. With `--unremovable-node-recheck-timeout=1m` and an idle time of 2
minutes the empty node was removed and its job cancelled 165 s after the pod was
deleted (7 min with the default recheck timeout); the worker's own cleanup took 11 s,
a cancelled run reached `canceled` in 15 to 30 s and left nothing.

## Connecting the cluster to the platform

- **The platform dials the registered `https` endpoint directly** and needs the CA
  certificate of a private CA (`/var/lib/rancher/k3s/server/tls/server-ca.crt`), a
  certificate SAN for the registered host (`tls-san`), and the binding of the group
  `parallelworks:cluster-admins` to `cluster-admin`. The cluster's ID, the OIDC
  audience, is assigned at registration and listed by `pw kube ls -o json`.
- **A run on the cluster's controller can do the whole check with its own key**:
  `pw kube ls -o json` (the ID, and `cpus` above zero once the platform reaches the
  API server), `pw kube token <name>` (a token the API server must accept), `pw kube
  auth <name>` into a scratch `KUBECONFIG` (the registered endpoint and CA).
