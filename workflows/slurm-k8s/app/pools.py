#!/usr/bin/env python3
"""Turns the form's worker pools into what the run needs.

check   validates the pools against SLURM (the partition exists, sbatch accepts the
        directives) and prints one line per pool.
render  writes the autoscaler provider's config, the RKE2 agent config of each pool
        and the autoscaler's pool priorities, and prints what a node of each pool
        is taken to offer.

A pool's node shape is what the autoscaler compares pending pods with while the
pool has no node. CPUs come from SLURM; memory and GPUs from the platform's
instance catalog for a cloud partition, else from SLURM, else from an estimate.
Once a node of the pool has joined, the provider uses what that node reported.
"""

import argparse
import json
import re
import shlex
import subprocess
import sys


GPU = "nvidia.com/gpu"


def fail(message):
    print(f"::error title=Error::{message}")
    sys.exit(1)


def load_pools(path):
    try:
        with open(path) as f:
            rows = json.load(f)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not rows:
        fail("The form has no worker pool: add at least one partition")
    pools = []
    for row in rows:
        partition = str(row.get("partition") or "").strip()
        if not partition:
            fail("A worker pool has no partition")
        pool_id = re.sub(r"[^a-z0-9]+", "-", partition.lower()).strip("-")
        if not pool_id:
            fail(f"Partition {partition} gives no usable pool name")
        if any(p["id"] == pool_id for p in pools):
            fail(f"Partition {partition} is listed twice: a partition makes one worker pool")
        try:
            max_nodes = int(row.get("max_nodes") or 0)
        except ValueError:
            max_nodes = 0
        if max_nodes < 1:
            fail(f"Worker pool {partition}: the maximum number of nodes must be at least 1")
        try:
            min_nodes = int(row.get("min_nodes") or 0)
        except ValueError:
            min_nodes = -1
        if not 0 <= min_nodes <= max_nodes:
            fail(f"Worker pool {partition}: the minimum number of nodes must be between 0 and the maximum, {max_nodes}")
        directives = []
        for line in str(row.get("scheduler_directives") or "").splitlines():
            line = re.sub(r"^\s*#SBATCH\s*", "", line).strip()
            if line and not line.startswith("#"):
                directives += shlex.split(line)
        pools.append({"id": pool_id, "partition": partition, "min_nodes": min_nodes, "max_nodes": max_nodes,
                      "directives": directives})
    return pools


def slurm_facts(partition):
    done = subprocess.run(
        ["sinfo", "--noheader", "--partition", partition, "--format", "%c|%m|%G|%f"],
        capture_output=True, text=True)
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 or not lines:
        fail(f"SLURM has no partition {partition} on this cluster (sinfo: {done.stderr.strip() or 'no nodes'})")
    cpus, memory, gpus, shape = [], [], [], None
    for line in lines:
        fields = line.split("|")
        cpus.append(int(re.sub(r"\D.*", "", fields[0]) or 0))
        memory.append(int(re.sub(r"\D.*", "", fields[1]) or 0))
        found = re.search(r"gpu(?::[^:,(]+)?:(\d+)", fields[2])
        gpus.append(int(found.group(1)) if found else 0)
        found = re.search(r"(?:^|,)shape=([^,]+)", fields[3])
        shape = shape or (found.group(1) if found else None)
    return {"cpus": min(cpus), "memory_mb": min(memory), "gpus": min(gpus), "shape": shape}


def check(args):
    for pool in load_pools(args.workers):
        facts = slurm_facts(pool["partition"])
        if facts["cpus"] < 1:
            fail(f"SLURM reports no CPUs for partition {pool['partition']}")
        test = subprocess.run(
            ["sbatch", "--test-only"] + pool["directives"]
            + [f"--partition={pool['partition']}", "--nodes=1", "--exclusive", "--no-requeue", "--wrap", "true"],
            capture_output=True, text=True)
        if test.returncode != 0:
            fail(f"SLURM refuses a worker job in partition {pool['partition']}: {test.stderr.strip()}")
        print(f"Worker pool {pool['id']}: partition {pool['partition']}, {pool['min_nodes']} to {pool['max_nodes']} nodes")


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def node_shape(pool, facts, definition, catalog):
    instance = None
    for partition in (definition or {}).get("partitions", []):
        if partition.get("name") == pool["partition"]:
            instance = partition.get("instanceType")
    instance = instance or facts["shape"]
    entry = (catalog or {}).get(instance) if instance else None
    shape = {"cpu": str(facts["cpus"]), "arch": "amd64"}
    gpus = facts["gpus"]
    if isinstance(entry, dict) and entry.get("memoryGb"):
        shape["memory"] = f"{int(float(entry['memoryGb']) * 1024 * 0.93)}Mi"
        gpus = int(entry.get("gpus") or gpus)
        shape["arch"] = entry.get("arch") or "amd64"
        source = f"memory from the platform's catalog entry for {instance}"
    elif facts["memory_mb"] >= 1024:
        shape["memory"] = f"{int(facts['memory_mb'] * 0.95)}Mi"
        source = "memory from SLURM"
    else:
        shape["memory"] = f"{facts['cpus'] * 2048}Mi"
        source = "memory estimated at 2 GiB per CPU, since SLURM reports none for this partition"
    if gpus:
        shape[GPU] = str(gpus)
    return shape, source


def render(args):
    pools = load_pools(args.workers)
    definition = read_json(args.definition)
    catalog = read_json(args.catalog)
    sources = {}
    for pool in pools:
        pool["shape"], sources[pool["id"]] = node_shape(pool, slurm_facts(pool["partition"]), definition, catalog)
    # With a pool that has no GPUs to take the rest, the nodes of a GPU pool are kept
    # for the pods that ask for one: those get the toleration from the API server
    # (ExtendedResourceToleration), whatever created them. A pod that asks for a
    # fraction of a GPU in an annotation does not, which is why the form can turn
    # this off.
    reserve_gpus = args.reserve_gpus == "true" and any(GPU not in pool["shape"] for pool in pools)
    for pool in pools:
        gpus = pool["shape"].get(GPU)
        labels = [f"slurm.parallel.works/pool={pool['id']}", f"slurm.parallel.works/partition={pool['partition']}"]
        pool["taints"] = []
        if gpus:
            labels.append("slurm.parallel.works/gpu=true")
            if reserve_gpus:
                pool["taints"].append({"key": GPU, "value": "present", "effect": "NoSchedule"})
        with open(f"{args.state_dir}/agent-{pool['id']}.yaml", "w") as f:
            f.write(f"server: {json.dumps(args.server_url)}\n")
            f.write("token-file: /etc/rancher/rke2/agent-token\n")
            f.write("node-label:\n")
            for label in labels:
                f.write(f"  - {json.dumps(label)}\n")
            if pool["taints"]:
                f.write("node-taint:\n")
                for taint in pool["taints"]:
                    f.write(f"  - {json.dumps(taint['key'] + '=' + taint['value'] + ':' + taint['effect'])}\n")
        print(f"Worker pool {pool['id']}: partition {pool['partition']}, {pool['min_nodes']} to {pool['max_nodes']} nodes of "
              f"{pool['shape']['cpu']} CPUs and {pool['shape']['memory']}"
              + (f" with {gpus} GPU" + (", kept for pods that ask for one" if pool["taints"] else "") if gpus else "")
              + f" ({sources[pool['id']]})")

    config = {
        "address": args.address,
        "tls": {
            "cert": f"{args.state_dir}/autoscaler/tls/server.crt",
            "key": f"{args.state_dir}/autoscaler/tls/server.key",
            "ca": f"{args.state_dir}/autoscaler/tls/ca.crt",
        },
        "job_prefix": args.job_prefix,
        "worker_script": f"{args.state_dir}/worker.sh",
        "state_dir": args.state_dir,
        "workers_dir": f"{args.state_dir}/workers",
        "state_file": f"{args.state_dir}/autoscaler/state.json",
        "kubectl": [args.kubectl, "--kubeconfig", f"{args.state_dir}/kubeconfig"],
        "pools": pools,
    }
    with open(f"{args.state_dir}/autoscaler/config.json", "w") as f:
        json.dump(config, f, indent=1)

    # The autoscaler grows the first pool listed that fits the pending pods
    with open(f"{args.state_dir}/priority-expander.yaml", "w") as f:
        f.write("apiVersion: v1\nkind: ConfigMap\nmetadata:\n")
        f.write("  name: cluster-autoscaler-priority-expander\n  namespace: kube-system\n")
        f.write("data:\n  priorities: |-\n")
        for index, pool in enumerate(pools):
            f.write(f"    {(len(pools) - index) * 10}:\n      - ^{re.escape(pool['id'])}$\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "render"):
        command = commands.add_parser(name)
        command.add_argument("--workers", required=True)
        if name == "render":
            command.add_argument("--state-dir", required=True)
            command.add_argument("--server-url", required=True)
            command.add_argument("--job-prefix", required=True)
            command.add_argument("--address", required=True)
            command.add_argument("--kubectl", required=True)
            command.add_argument("--reserve-gpus", default="true")
            command.add_argument("--definition", default="")
            command.add_argument("--catalog", default="")
    args = parser.parse_args()
    {"check": check, "render": render}[args.command](args)


if __name__ == "__main__":
    main()
