#!/usr/bin/env python3
"""Cluster Autoscaler external gRPC cloud provider backed by SLURM.

A node group is a worker pool: one SLURM partition. A node is one exclusive
single-node job in it, named <job_prefix>-<pool>, whose script (worker.sh) runs
an RKE2 agent that registers as slurm-<pool>-<job id>. The autoscaler decides when
a pool grows and which node goes; this service only turns those decisions into
sbatch and scancel, and reports the jobs back as the pool's instances.
"""

import argparse
import getpass
import json
import logging
import os
import re
import subprocess
import threading
import time
from concurrent import futures

import grpc

import externalgrpc_pb2 as pb
import externalgrpc_pb2_grpc as pb_grpc
import node_pb2

log = logging.getLogger("slurm-provider")

LIVE_STATES = {
    "PENDING", "CONFIGURING", "RUNNING", "SUSPENDED", "RESIZING", "REQUEUED",
    "REQUEUE_FED", "REQUEUE_HOLD", "RESV_DEL_HOLD", "SPECIAL_EXIT", "STAGE_OUT",
    "SIGNALING", "STOPPED",
}
ENDING_STATES = {"COMPLETING"}
STARTING_STATES = {"PENDING", "CONFIGURING", "REQUEUED", "REQUEUE_FED", "REQUEUE_HOLD", "RESV_DEL_HOLD"}

POOL_LABEL = "slurm.parallel.works/pool"
JOB_LABEL = "slurm.parallel.works/job-id"
GPU_LABEL = "slurm.parallel.works/gpu"
# What NVIDIA's GPU Operator labels a GPU node with, and what GPU workloads select
GPU_PRESENT_LABEL = "nvidia.com/gpu.present"
GPU_RESOURCE = "nvidia.com/gpu"
# RKE2 gives a node the provider ID rke2://<node name>
PROVIDER_ID = "rke2://"
NODE_ID = re.compile(r"^(?:rke2://)?slurm-(?P<pool>.+)-(?P<job>\d+)$")

# cloudprovider.OtherErrorClass: a failure that is not the cloud running out of capacity
OTHER_ERROR_CLASS = 99
FAILED_JOB_TTL = 900
REAP_INTERVAL = 10


def run(cmd, timeout=30):
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])}... exited {done.returncode}: {done.stderr.strip()[:500]}")
    return done.stdout


class Slurm:
    def __init__(self, config):
        self.user = getpass.getuser()
        self.prefix = config["job_prefix"]
        self.worker_script = config["worker_script"]
        self.state_dir = config["state_dir"]
        self.workers_dir = config["workers_dir"]
        self.lock = threading.Lock()
        self.cached = None
        self.cached_at = 0.0

    def jobs(self, max_age=3.0):
        """This run's worker jobs as {job id: {"pool", "state", "node"}}.

        Raises when squeue fails: an empty answer would read as every node gone.
        """
        with self.lock:
            if self.cached is not None and time.time() - self.cached_at <= max_age:
                return self.cached
            out = run(["squeue", "--noheader", "--user", self.user, "--states", "all", "--format", "%i|%j|%T|%N"])
            jobs = {}
            for line in out.splitlines():
                parts = line.strip().split("|")
                if len(parts) != 4 or not parts[0].isdigit():
                    continue
                job_id, name, state, node = parts
                if not name.startswith(self.prefix + "-"):
                    continue
                jobs[int(job_id)] = {"pool": name[len(self.prefix) + 1:], "state": state, "node": node}
            self.cached, self.cached_at = jobs, time.time()
            return jobs

    def forget(self):
        with self.lock:
            self.cached = None

    def submit(self, pool):
        # sbatch keeps the last value of a repeated option: the pool's directives come
        # first, so none of them can rename the job or move it out of its pool. A
        # requeued job would come back under the same id, so the same node name.
        cmd = ["sbatch", "--parsable"] + pool.get("directives", []) + [
            f"--job-name={self.prefix}-{pool['id']}",
            f"--partition={pool['partition']}",
            "--nodes=1", "--exclusive", "--no-requeue",
            f"--output={self.workers_dir}/%j.out",
            f"--chdir={self.workers_dir}",
            self.worker_script, self.state_dir, pool["id"],
        ]
        out = run(cmd)
        self.forget()
        return int(out.strip().split(";")[0])

    def cancel(self, job_ids):
        if job_ids:
            run(["scancel"] + [str(j) for j in job_ids])
            self.forget()


class State:
    """What squeue cannot tell: which jobs this service released, and which ever joined."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.jobs = {}
        self.shapes = {}
        if os.path.exists(path):
            with open(path) as f:
                saved = json.load(f)
            self.jobs = {int(k): v for k, v in saved.get("jobs", {}).items()}
            self.shapes = saved.get("shapes", {})

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"jobs": self.jobs, "shapes": self.shapes}, f, indent=1)
            os.replace(tmp, self.path)

    def record(self, job_id, pool):
        with self.lock:
            return self.jobs.setdefault(job_id, {
                "pool": pool, "submitted": time.time(), "released": False, "joined": False,
                "failed": None, "acked": False,
            })

    def failed(self, pool_id):
        with self.lock:
            return {j: r for j, r in self.jobs.items() if r["pool"] == pool_id and r["failed"] and not r["acked"]}


class Provider(pb_grpc.CloudProviderServicer):
    def __init__(self, config):
        self.pools = {p["id"]: p for p in config["pools"]}
        self.kubectl = config["kubectl"]
        self.slurm = Slurm(config)
        self.state = State(config["state_file"])
        self.wake = threading.Event()

    # --- helpers ---------------------------------------------------------

    def pool(self, pool_id, context):
        pool = self.pools.get(pool_id)
        if pool is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"no worker pool {pool_id}")
        return pool

    def live_jobs(self, pool_id, context=None):
        try:
            jobs = self.slurm.jobs()
        except Exception as exc:
            if context is None:
                raise
            context.abort(grpc.StatusCode.UNAVAILABLE, f"squeue failed: {exc}")
        self.track(jobs)
        return {j: job for j, job in jobs.items() if job["pool"] == pool_id and job["state"] in LIVE_STATES}

    def track(self, jobs):
        # Only a job seen alive is tracked: squeue keeps listing one that is over for
        # MinJobAge, and one this service has already forgotten must not come back
        for job_id, job in jobs.items():
            if job["state"] in LIVE_STATES | ENDING_STATES:
                self.state.record(job_id, job["pool"])

    @staticmethod
    def node_name(pool_id, job_id):
        return f"slurm-{pool_id}-{job_id}"

    def resolve(self, node):
        """(pool id, job id) of a node the autoscaler names, or (None, None)."""
        for candidate in (node.providerID, node.name):
            found = NODE_ID.match(candidate or "")
            if found and found.group("pool") in self.pools:
                return found.group("pool"), int(found.group("job"))
        return None, None

    def template(self, pool):
        shape = dict(pool.get("shape", {}))
        shape.update(self.state.shapes.get(pool["id"], {}))
        name = self.node_name(pool["id"], "template")
        node = node_pb2.Node()
        node.metadata.name = name
        labels = {
            "kubernetes.io/hostname": name,
            "kubernetes.io/os": "linux",
            "kubernetes.io/arch": shape.get("arch", "amd64"),
            "node.kubernetes.io/instance-type": "rke2",
            POOL_LABEL: pool["id"],
            "slurm.parallel.works/partition": pool["partition"],
        }
        resources = {
            "cpu": str(shape["cpu"]),
            "memory": str(shape["memory"]),
            "pods": str(shape.get("pods", "110")),
            "ephemeral-storage": str(shape.get("ephemeral-storage", "20Gi")),
        }
        if str(shape.get(GPU_RESOURCE, "0")) not in ("0", ""):
            resources[GPU_RESOURCE] = str(shape[GPU_RESOURCE])
            labels[GPU_LABEL] = "true"
            labels[GPU_PRESENT_LABEL] = "true"
        for key, value in labels.items():
            node.metadata.labels[key] = value
        node.spec.providerID = PROVIDER_ID + name
        for taint in pool.get("taints", []):
            node.spec.taints.add(key=taint["key"], value=taint["value"], effect=taint["effect"])
        for key, value in resources.items():
            node.status.capacity[key].string = value
            node.status.allocatable[key].string = value
        ready = node.status.conditions.add()
        ready.type, ready.status, ready.reason = "Ready", "True", "KubeletReady"
        ready.lastHeartbeatTime.seconds = int(time.time())
        ready.lastTransitionTime.seconds = int(time.time()) - 3600
        node.status.nodeInfo.operatingSystem = "linux"
        node.status.nodeInfo.architecture = labels["kubernetes.io/arch"]
        return node

    # --- CloudProvider ---------------------------------------------------

    def NodeGroups(self, request, context):
        return pb.NodeGroupsResponse(nodeGroups=[
            pb.NodeGroup(id=p["id"], minSize=int(p.get("min_nodes", 0)), maxSize=int(p["max_nodes"]),
                         debug=f"SLURM partition {p['partition']}, {p.get('min_nodes', 0)} to {p['max_nodes']} nodes")
            for p in self.pools.values()
        ])

    def NodeGroupForNode(self, request, context):
        pool_id, _ = self.resolve(request.node)
        if pool_id is None:
            pool_id = request.node.labels.get(POOL_LABEL)
        pool = self.pools.get(pool_id)
        if pool is None:
            return pb.NodeGroupForNodeResponse(nodeGroup=pb.NodeGroup())
        return pb.NodeGroupForNodeResponse(
            nodeGroup=pb.NodeGroup(
                id=pool["id"], minSize=int(pool.get("min_nodes", 0)), maxSize=int(pool["max_nodes"])))

    @staticmethod
    def unimplemented(context, response):
        # The autoscaler reads this code as "the provider leaves it to me"
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details("not implemented by the SLURM provider")
        return response

    def PricingNodePrice(self, request, context):
        return self.unimplemented(context, pb.PricingNodePriceResponse())

    def PricingPodPrice(self, request, context):
        return self.unimplemented(context, pb.PricingPodPriceResponse())

    def NodeGroupGetOptions(self, request, context):
        return self.unimplemented(context, pb.NodeGroupAutoscalingOptionsResponse())

    def GPULabel(self, request, context):
        return pb.GPULabelResponse(label=GPU_LABEL)

    def GetAvailableGPUTypes(self, request, context):
        return pb.GetAvailableGPUTypesResponse()

    def Cleanup(self, request, context):
        return pb.CleanupResponse()

    def Refresh(self, request, context):
        self.slurm.forget()
        return pb.RefreshResponse()

    # --- NodeGroup -------------------------------------------------------

    def NodeGroupTargetSize(self, request, context):
        pool = self.pool(request.id, context)
        size = len(self.live_jobs(pool["id"], context)) + len(self.state.failed(pool["id"]))
        return pb.NodeGroupTargetSizeResponse(targetSize=size)

    def NodeGroupIncreaseSize(self, request, context):
        pool = self.pool(request.id, context)
        if request.delta <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "delta must be positive")
        current = len(self.live_jobs(pool["id"], context))
        if current + request.delta > int(pool["max_nodes"]):
            context.abort(grpc.StatusCode.FAILED_PRECONDITION,
                          f"pool {pool['id']} has {current} nodes and takes at most {pool['max_nodes']}")
        for _ in range(request.delta):
            try:
                job_id = self.slurm.submit(pool)
            except Exception as exc:
                log.error("sbatch for pool %s failed: %s", pool["id"], exc)
                context.abort(grpc.StatusCode.INTERNAL, f"sbatch failed: {exc}")
            self.state.record(job_id, pool["id"])
            log.info("pool %s: submitted job %s for node %s", pool["id"], job_id, self.node_name(pool["id"], job_id))
        self.state.save()
        return pb.NodeGroupIncreaseSizeResponse()

    def NodeGroupDeleteNodes(self, request, context):
        pool = self.pool(request.id, context)
        live = self.live_jobs(pool["id"], context)
        cancel = []
        for node in request.nodes:
            pool_id, job_id = self.resolve(node)
            if pool_id != pool["id"]:
                context.abort(grpc.StatusCode.INVALID_ARGUMENT,
                              f"node {node.name} ({node.providerID}) is not in pool {pool['id']}")
            with self.state.lock:
                record = self.state.jobs.get(job_id)
                if record is not None:
                    record["released"] = True
                    record["acked"] = True
            if job_id in live:
                cancel.append(job_id)
        try:
            self.slurm.cancel(cancel)
        except Exception as exc:
            context.abort(grpc.StatusCode.INTERNAL, f"scancel failed: {exc}")
        log.info("pool %s: released %s", pool["id"],
                 ", ".join(f"{self.node_name(pool['id'], j)} (job {j})" for j in cancel) or "nothing live")
        self.state.save()
        self.wake.set()
        return pb.NodeGroupDeleteNodesResponse()

    def NodeGroupDecreaseTargetSize(self, request, context):
        pool = self.pool(request.id, context)
        count = -request.delta
        if count <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "delta must be negative")
        live = self.live_jobs(pool["id"], context)
        with self.state.lock:
            waiting = sorted((j for j in live if not self.state.jobs[j]["joined"]), reverse=True)
            if len(waiting) < count:
                context.abort(grpc.StatusCode.FAILED_PRECONDITION,
                              f"pool {pool['id']} has {len(waiting)} nodes that have not joined, asked to drop {count}")
            for job_id in waiting[:count]:
                self.state.jobs[job_id]["released"] = True
        try:
            self.slurm.cancel(waiting[:count])
        except Exception as exc:
            context.abort(grpc.StatusCode.INTERNAL, f"scancel failed: {exc}")
        log.info("pool %s: cancelled jobs %s, whose nodes had not joined", pool["id"], waiting[:count])
        self.state.save()
        return pb.NodeGroupDecreaseTargetSizeResponse()

    def NodeGroupNodes(self, request, context):
        pool = self.pool(request.id, context)
        instances = []
        for job_id, job in sorted(self.live_jobs(pool["id"], context).items()):
            creating = job["state"] in STARTING_STATES
            instances.append(pb.Instance(
                id=PROVIDER_ID + self.node_name(pool["id"], job_id),
                status=pb.InstanceStatus(
                    instanceState=pb.InstanceStatus.instanceCreating if creating else pb.InstanceStatus.instanceRunning),
            ))
        for job_id, record in sorted(self.state.failed(pool["id"]).items()):
            instances.append(pb.Instance(
                id=PROVIDER_ID + self.node_name(pool["id"], job_id),
                status=pb.InstanceStatus(
                    instanceState=pb.InstanceStatus.instanceCreating,
                    errorInfo=pb.InstanceErrorInfo(
                        errorCode=record["failed"]["state"],
                        errorMessage=record["failed"]["message"],
                        instanceErrorClass=OTHER_ERROR_CLASS),
                ),
            ))
        return pb.NodeGroupNodesResponse(instances=instances)

    def NodeGroupTemplateNodeInfo(self, request, context):
        pool = self.pool(request.id, context)
        return pb.NodeGroupTemplateNodeInfoResponse(nodeBytes=self.template(pool).SerializeToString())

    # --- reconciliation --------------------------------------------------

    def reap(self):
        """Removes the Node of every job that is over, and notes the jobs that never got one."""
        jobs = self.slurm.jobs(max_age=0)
        self.track(jobs)
        listed = json.loads(run(self.kubectl + ["get", "nodes", "-l", POOL_LABEL, "-o", "json"]))
        for node in listed["items"]:
            name = node["metadata"]["name"]
            labels = node["metadata"].get("labels", {})
            pool_id, job_id = labels.get(POOL_LABEL), int(labels.get(JOB_LABEL, "0"))
            record = self.state.record(job_id, pool_id)
            ready = any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"].get("conditions", []))
            with self.state.lock:
                if not record["joined"]:
                    record["joined"] = True
                    log.info("pool %s: node %s joined", pool_id, name)
                if ready and pool_id in self.pools:
                    allocatable = node["status"].get("allocatable", {})
                    shape = {k: allocatable[k] for k in ("cpu", "memory", "pods", "ephemeral-storage", GPU_RESOURCE)
                             if k in allocatable}
                    shape["arch"] = labels.get("kubernetes.io/arch", "amd64")
                    known = self.state.shapes.get(pool_id, {})
                    # A GPU node lists its GPUs only while the device plugin runs on it:
                    # none is no news, and what the pool is known to have stays
                    if shape.get(GPU_RESOURCE, "0") == "0":
                        shape.pop(GPU_RESOURCE, None)
                        if GPU_RESOURCE in known:
                            shape[GPU_RESOURCE] = known[GPU_RESOURCE]
                    self.state.shapes[pool_id] = shape
            job = jobs.get(job_id)
            if job is None or job["state"] not in LIVE_STATES:
                log.info("pool %s: job %s is %s, deleting node %s", pool_id, job_id,
                         job["state"] if job else "gone", name)
                run(self.kubectl + ["delete", "node", name, "--wait=false", "--ignore-not-found"])
        now = time.time()
        with self.state.lock:
            for job_id in list(self.state.jobs):
                record = self.state.jobs[job_id]
                job = jobs.get(job_id)
                if job is not None and job["state"] in LIVE_STATES | ENDING_STATES:
                    continue
                state = job["state"] if job else "GONE"
                if not (record["released"] or record["joined"] or record["failed"]):
                    record["failed"] = {
                        "state": state, "at": now,
                        "message": f"SLURM job {job_id} ended {state} before its node joined: "
                                   f"see {self.slurm.workers_dir}/{job_id}.out",
                    }
                    log.error("pool %s: %s", record["pool"], record["failed"]["message"])
                elif not record["failed"] or record["acked"] or now - record["failed"]["at"] > FAILED_JOB_TTL:
                    del self.state.jobs[job_id]
        self.state.save()

    def reap_forever(self):
        while True:
            try:
                self.reap()
            except Exception as exc:
                log.warning("reconciliation skipped: %s", exc)
            self.wake.wait(REAP_INTERVAL)
            self.wake.clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with open(args.config) as f:
        config = json.load(f)

    provider = Provider(config)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb_grpc.add_CloudProviderServicer_to_server(provider, server)
    tls = config["tls"]
    with open(tls["key"], "rb") as key, open(tls["cert"], "rb") as cert, open(tls["ca"], "rb") as ca:
        credentials = grpc.ssl_server_credentials(
            [(key.read(), cert.read())], root_certificates=ca.read(), require_client_auth=True)
    server.add_secure_port(config["address"], credentials)
    server.start()
    log.info("serving %s for pools %s", config["address"], ", ".join(provider.pools))
    threading.Thread(target=provider.reap_forever, daemon=True).start()
    server.wait_for_termination()


if __name__ == "__main__":
    main()
