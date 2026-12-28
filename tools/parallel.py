"""Run explicitly grouped jobs. Callers own their commands and acceptance criteria."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import combinations
from pathlib import PurePosixPath

from server_tool import Remote, ToolError, require_idle_profile_gpus


@dataclass(frozen=True)
class Resources:
    network: str
    gpus: frozenset[str]


def inspect(profile):
    with Remote(profile) as remote:
        devices = require_idle_profile_gpus(remote, profile)
        _, network, _ = remote.run(
            f"""set -e
cat /proc/sys/kernel/random/boot_id
readlink /proc/self/ns/net
python3 - <<'PY'
import socket
for port in range({_ports(profile).start}, {_ports(profile).stop}):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("", port))
        except OSError as exc:
            raise SystemExit(f"TCP port {{port}} unavailable: {{exc}}")
PY"""
        )
    return Resources(network.strip(), frozenset(g["uuid"] for g in devices))


def _ports(profile):
    start = int(profile.require("PORT_BASE"))
    return range(start, start + int(profile.require("PORT_COUNT")))


def validate(groups, resources):
    for (a, left), (b, right) in combinations(groups, 2):
        if left is not right:
            for label, p, q in (
                ("task", PurePosixPath(left.task_root), PurePosixPath(right.task_root)),
                (
                    "project",
                    PurePosixPath(left.project_root),
                    PurePosixPath(right.project_root),
                ),
                ("artifacts", left.artifact_root, right.artifact_root),
            ):
                if p == q or p in q.parents or q in p.parents:
                    raise ToolError(f"overlapping {label} roots: {p}, {q}")
        if a == b:
            continue
        x, y = resources[left.path], resources[right.path]
        if x.gpus & y.gpus:
            raise ToolError(f"groups {a} and {b} share a GPU")
        if x.network == y.network and set(_ports(left)).intersection(_ports(right)):
            raise ToolError(f"groups {a} and {b} share network ports")


def run_groups(groups, execute):
    """execute returns (passed, released). Never reuse a group on uncertain cleanup."""

    def run(jobs):
        results = []
        released = True
        for job in jobs:
            if not released:
                results.append("blocked")
                continue
            try:
                ok, released = execute(job)
                results.append("passed" if ok and released else "failed")
            except Exception as exc:
                print(f"job failed: {exc}", flush=True)
                released = False
                results.append("failed")
        return results

    with ThreadPoolExecutor(max_workers=len(groups)) as pool:
        return dict(zip(groups, pool.map(run, groups.values())))
