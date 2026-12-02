"""Scheduler queries are paced per cluster, bounded on the cluster, and back off.

A monitor that sent the full set of Slurm queries to a shared system every
sweep, and kept sending them while the controller was not answering, added
load to a controller that was already struggling. These tests pin the
pacing, the backoff, the remote-side timeout and the QoS reuse.
"""

import os
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from src.collectors import _slurm_helpers as sh
from src.collectors.pw_cluster import PWClusterCollector
from src.server.config import Config

SITE = {"uri": "pw://u/sitesystem", "status": "active", "type": "existing"}
OWNED = {"uri": "pw://u/cloudcluster", "status": "active", "type": "aws-slurm"}
SLURM_CAPS = {"sinfo": True, "squeue": True, "scontrol": True, "sacctmgr": True}


class Clock:
    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def run_locally(command, timeout=20):
    """Run a remote snippet in a local shell, as pw ssh would on the cluster."""
    return subprocess.run(
        ["sh", "-c", command], capture_output=True, text=True, timeout=timeout
    )


# ---------------------------------------------------------------------------
# Remote-side bound
# ---------------------------------------------------------------------------


class TestBoundedRemote:
    def test_a_hung_query_is_stopped_on_the_cluster(self):
        started = time.monotonic()
        result = run_locally(sh.bounded_remote("echo start; sleep 30; echo never", 1))
        assert result.returncode in sh.REMOTE_TIMEOUT_CODES
        assert "start" in result.stdout
        assert "never" not in result.stdout
        assert time.monotonic() - started < 10

    def test_commands_started_by_the_snippet_end_with_it(self, tmp_path):
        """timeout signals the process group, so child commands die too."""
        marker = tmp_path / "late"
        script = f"sh -c 'sleep 2; touch {marker}'; echo done"
        run_locally(sh.bounded_remote(script, 1))
        time.sleep(2.5)
        assert not marker.exists()

    def test_quoting_survives_the_wrapper(self):
        script = (
            'echo "%i|%u|%C"; echo $(echo sub); '
            "printf '%s\\n' single; echo a 2>/dev/null"
        )
        result = run_locally(sh.bounded_remote(script, 10))
        assert result.returncode == 0
        assert result.stdout.splitlines() == ["%i|%u|%C", "sub", "single", "a"]

    def test_a_fast_query_keeps_its_exit_status(self):
        assert run_locally(sh.bounded_remote("exit 3", 10)).returncode == 3


class TestSiteWrappersOffPath:
    def test_the_probe_finds_wrappers_outside_a_login_path(self, tmp_path, monkeypatch):
        tool = tmp_path / "show_queues"
        tool.write_text("#!/bin/sh\necho queues\n")
        tool.chmod(0o755)
        monkeypatch.setattr(sh, "SITE_TOOL_DIRS", (str(tmp_path),))
        result = subprocess.run(
            ["sh", "-c", sh.build_capability_probe()],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        caps = sh.parse_capability_probe(result.stdout)
        assert caps["show_queues"] is True

    def test_queries_run_with_the_same_path(self, tmp_path, monkeypatch):
        tool = tmp_path / "show_queues"
        tool.write_text("#!/bin/sh\necho queues\n")
        tool.chmod(0o755)
        monkeypatch.setattr(sh, "SITE_TOOL_DIRS", (str(tmp_path),))
        result = subprocess.run(
            ["sh", "-c", sh.bounded_remote("show_queues", 10)],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        assert result.stdout.strip() == "queues"

    def test_site_directories_are_appended_never_prepended(self):
        assert sh.site_path_prefix().startswith('export PATH="$PATH:')


# ---------------------------------------------------------------------------
# Pacing and backoff
# ---------------------------------------------------------------------------


def make_collector(clock, **kwargs):
    kwargs.setdefault("scheduler_interval", 60)
    kwargs.setdefault("shared_scheduler_interval", 900)
    kwargs.setdefault("scheduler_max_backoff", 3600)
    return PWClusterCollector(clock=clock, **kwargs)


class Harness:
    """Drive _process_cluster with the SSH layer replaced."""

    def __init__(self, collector):
        self.collector = collector
        self.queries = 0
        self.fail = False

    def _queues(self, uri, caps):
        self.queries += 1
        if self.fail:
            self.collector._flag_scheduler_trouble(uri, "Slurm queue query timed out")
            return None
        return {"queues": [{"name": "standard"}], "source": "slurm", "n": self.queries}

    def sweep(self, cluster):
        c = self.collector
        with patch.object(c, "probe_login", return_value=(10, "login1")), \
             patch.object(c, "_get_capabilities", return_value=SLURM_CAPS), \
             patch.object(c, "_get_cluster_usage", return_value={"systems": [{"x": 1}]}), \
             patch.object(c, "_get_cluster_queues", side_effect=self._queues), \
             patch.object(c, "_get_gpu_info", return_value={}), \
             patch.object(c, "_get_system_info", return_value={}), \
             patch.object(c, "_get_storage_info", return_value={}):
            return c._process_cluster(cluster)


class TestPacing:
    def test_a_site_system_is_queried_at_most_every_shared_interval(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        first = h.sweep(SITE)
        assert h.queries == 1
        assert first["cluster_metadata"]["scheduler_query"]["status"] == "fresh"

        clock.advance(120)
        held = h.sweep(SITE)
        assert h.queries == 1, "a site system must not be queried every sweep"
        assert held["cluster_metadata"]["scheduler_query"]["status"] == "held"
        assert held["queue_data"] == first["queue_data"]
        assert held["cluster_metadata"]["has_queue_data"] is True

        clock.advance(780)
        h.sweep(SITE)
        assert h.queries == 2

    def test_a_provisioned_cluster_keeps_the_short_interval(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        h.sweep(OWNED)
        clock.advance(60)
        h.sweep(OWNED)
        assert h.queries == 2

    def test_clusters_are_paced_independently(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        h.sweep(SITE)
        h.sweep(OWNED)
        clock.advance(120)
        h.sweep(SITE)
        h.sweep(OWNED)
        assert h.queries == 3


class TestBackoff:
    def test_failures_double_the_wait_up_to_the_cap(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        h.sweep(SITE)
        h.fail = True
        waits = []
        for _ in range(4):
            clock.advance(10_000)
            meta = h.sweep(SITE)["cluster_metadata"]["scheduler_query"]
            assert meta["status"] == "backoff"
            waits.append(h.collector._sched_state[SITE["uri"]]["next_at"] - clock.now)
        assert waits == [1800, 3600, 3600, 3600]

    def test_no_queries_while_backing_off_and_last_good_data_is_held(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        good = h.sweep(SITE)["queue_data"]
        clock.advance(900)
        h.fail = True
        h.sweep(SITE)
        assert h.queries == 2
        for _ in range(6):
            clock.advance(275)
            out = h.sweep(SITE)
            assert out["queue_data"] == good
            assert out["cluster_metadata"]["scheduler_query"]["status"] == "backoff"
        assert h.queries == 2

    def test_recovery_returns_to_the_normal_interval(self):
        clock = Clock()
        h = Harness(make_collector(clock))
        h.fail = True
        h.sweep(SITE)
        clock.advance(1800)
        h.fail = False
        meta = h.sweep(SITE)["cluster_metadata"]["scheduler_query"]
        assert meta["status"] == "fresh"
        assert meta["failures"] == 0
        assert h.collector._sched_state[SITE["uri"]]["next_at"] - clock.now == 900

    def test_a_six_hour_outage_sees_a_handful_of_attempts(self):
        """Sweeps every ~275 s for ~5 h 53 min with no answer.

        Unpaced, every one of those sweeps sent a queue query.
        """
        clock = Clock()
        h = Harness(make_collector(clock))
        h.sweep(SITE)
        clock.advance(900)
        h.fail = True
        before = h.queries
        elapsed = 0
        while elapsed < 21_180:
            h.sweep(SITE)
            clock.advance(275)
            elapsed += 275
        assert h.queries - before <= 7

    def test_a_healthy_day_queries_a_site_system_far_less_often(self):
        """Seventeen hours of ~193 s sweeps: unpaced, 318 queries; now 64."""
        clock = Clock()
        h = Harness(make_collector(clock))
        elapsed = 0
        while elapsed < 17 * 3600:
            h.sweep(SITE)
            clock.advance(193)
            elapsed += 193
        assert h.queries <= 70


class TestNoScheduler:
    def test_a_failed_probe_is_not_paced(self):
        """A probe that failed reports no commands; retry next sweep."""
        clock = Clock()
        c = make_collector(clock)
        out = c._collect_scheduler_data(SITE, {}, "sitesystem")
        assert out == (None, None, {"status": "none"})
        assert SITE["uri"] not in c._sched_state


class TestRunScheduler:
    def completed(self, rc, out=""):
        return subprocess.CompletedProcess(["pw"], rc, stdout=out, stderr="")

    def test_local_timeout_flags_the_cluster(self):
        c = PWClusterCollector()
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("pw", 60)):
            with pytest.raises(subprocess.TimeoutExpired):
                c._run_scheduler("pw://u/x", "squeue", label="squeue")
        assert "timed out" in c._sched_trouble["pw://u/x"]

    def test_remote_timeout_flags_the_cluster(self):
        c = PWClusterCollector()
        with patch("subprocess.run", return_value=self.completed(124)):
            c._run_scheduler("pw://u/x", "sreport", label="sreport")
        assert "on the cluster" in c._sched_trouble["pw://u/x"]

    def test_a_failed_queue_query_flags_the_cluster(self):
        c = PWClusterCollector()
        with patch("subprocess.run", return_value=self.completed(1)):
            c._run_scheduler("pw://u/x", "squeue", label="queue", primary=True)
        assert "rc=1" in c._sched_trouble["pw://u/x"]

    def test_a_failed_enrichment_query_does_not(self):
        """sreport refusing a user is a fact about the account, not load."""
        c = PWClusterCollector()
        with patch("subprocess.run", return_value=self.completed(1)):
            c._run_scheduler("pw://u/x", "sreport", label="sreport")
        assert "pw://u/x" not in c._sched_trouble

    def test_the_remote_bound_is_below_the_local_timeout(self):
        c = PWClusterCollector(ssh_timeout=60)
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["timeout"] = kwargs["timeout"]
            return self.completed(0)

        with patch("subprocess.run", side_effect=fake_run):
            c._run_scheduler("pw://u/x", "squeue", label="squeue")
        assert "timeout -k 5 50 sh -c" in seen["cmd"][-1]
        assert seen["timeout"] == 60


class TestQosReuse:
    def test_the_qos_list_is_fetched_once_an_hour(self):
        clock = Clock()
        c = PWClusterCollector(clock=clock)
        commands = []

        def fake_run(cmd, **kwargs):
            commands.append(cmd[-1])
            out = ""
            if "sacctmgr" in cmd[-1]:
                out += "---QOS---\nnormal|10|||||\n"
            out += "---NODES---\n---PARTS---\n---SINFO---\n---JOBS---\n"
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            c._get_cluster_queues_via_slurm("pw://u/x")
            clock.advance(900)
            c._get_cluster_queues_via_slurm("pw://u/x")
            clock.advance(2700)
            c._get_cluster_queues_via_slurm("pw://u/x")
        assert ["sacctmgr" in cmd for cmd in commands] == [True, False, True]

    def test_an_empty_qos_answer_is_not_kept(self):
        clock = Clock()
        c = PWClusterCollector(clock=clock)
        out = "---QOS---\n---NODES---\n---PARTS---\n---SINFO---\n---JOBS---\n"
        with patch(
            "subprocess.run",
            return_value=subprocess.CompletedProcess(["pw"], 0, stdout=out, stderr=""),
        ):
            c._get_cluster_queues_via_slurm("pw://u/x")
        assert "pw://u/x" not in c._qos_cache


class TestStorageDoesNotBypassPacing:
    def test_storage_reuses_any_cached_saccount_params(self):
        c = PWClusterCollector()
        from datetime import datetime, timedelta

        parsed = ([], {"/home": {"used": 1}}, {})
        c._saccount_cache["pw://u/x"] = (parsed, datetime.utcnow() - timedelta(hours=2))
        with patch("subprocess.run") as run:
            out = c._get_storage_info("pw://u/x", caps={"saccount_params": True})
        run.assert_not_called()
        assert out == {"/home": {"used": 1}}


class TestConfig:
    def test_the_shipped_configs_set_a_site_system_floor(self):
        configs = Path(__file__).resolve().parents[3] / "app" / "configs"
        for name in ("config.yaml", "config.hpcmp.yaml", "config.noaa.yaml"):
            cfg = Config.from_yaml(configs / name)
            assert cfg.rate_limiting.shared_system_min_interval >= 900, name
            assert cfg.rate_limiting.scheduler_max_backoff >= 3600, name
