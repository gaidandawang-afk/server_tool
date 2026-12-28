"""FT v1 service checks for the fixed BF16 and elastic deployment profiles."""

import importlib
import importlib.metadata
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
import requests

from assert_output_ids import compare_generation

env = os.environ
out = Path(env["SERVER_TOOL_OUTPUT_ROOT"])
port = int(env["PORT_BASE"])
url = f"http://127.0.0.1:{port}"
api = url + "/v1/fault_tolerance/"
children = {}
baseline = None


def record(file, **fields):
    with (out / file).open("a") as f:
        print(json.dumps(dict(time=time.time(), **fields)), file=f)


def gate(label, ok, **fields):
    record("assertions.jsonl", label=label, **{"pass": bool(ok)}, **fields)
    print(label, ok, fields)
    if not ok:
        raise AssertionError(label)


def check_environment(n):
    gate("gpu_count", len(env["GPU_IDS"].split(",")) >= n)
    gate("ports", int(env["PORT_COUNT"]) >= 12)
    for idx in (0, 1, 2, 4, 11):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port + idx))
    for module, package, root, version in [
        ("sglang", None, "SERVER_TOOL_PROJECT_ROOT", None),
        (
            "mooncake.ep",
            "mooncake-transfer-engine",
            "MOONCAKE_ROOT",
            "MOONCAKE_VERSION",
        ),
        ("sgl_kernel", "sglang-kernel", "SGLANG_KERNEL_ROOT", "SGLANG_KERNEL_VERSION"),
    ]:
        path = Path(importlib.import_module(module).__file__).resolve()
        actual = importlib.metadata.version(package) if package else None
        gate(
            module,
            path.is_relative_to(Path(env[root]).resolve())
            and actual == env.get(version or ""),
            path=str(path),
            version=actual,
        )


def start(
    index,
    n,
    backend,
    strategy,
    *,
    nodes=1,
    elastic=False,
    join=False,
    recover=False,
    pressure=False,
):
    size = 1 if join else n
    tag = "replacement" if recover else f"node{index}"
    cmd = [
        sys.executable,
        "-m",
        "sglang.launch_server",
        "--model-path",
        env["MODEL_PATH"],
        "--host",
        "127.0.0.1",
        "--port",
        str(port + index),
        "--device",
        "cuda",
        "--trust-remote-code",
        "--tp",
        str(size),
        "--attn-dp-size",
        str(size),
        "--nnodes",
        str(nodes),
        "--node-rank",
        str(1 if join else index),
        "--base-gpu-id",
        str(index),
        "--dist-init-addr",
        f"127.0.0.1:{port + 4}",
        "--moe-a2a-backend",
        backend,
        "--elastic-ep-backend",
        "mooncake",
        "--disable-custom-all-reduce",
        "--extra-metric-labels",
        json.dumps({"ep_cohort_offset": str(index if join else 0)}),
        "--deepep-mode",
        "low_latency",
        "--enable-dp-lm-head",
        "--enable-eplb",
        "--ep-num-redundant-experts",
        "64" if elastic or n == 2 else "128",
        "--load-balance-method",
        "round_robin",
        "--moe-dense-tp-size",
        "1",
        "--mem-fraction-static",
        env["SGLANG_FT_MEM_FRACTION_STATIC"],
        "--chunked-prefill-size",
        "512",
        "--max-running-requests",
        "64" if pressure else "4",
        "--enable-metrics",
        "--cuda-graph-backend-decode",
        "full",
        "--cuda-graph-backend-prefill",
        "disabled",
        "--cuda-graph-bs-decode",
        "1",
        "--moe-runner-backend",
        "deep_gemm",
        "--attention-backend",
        "triton",
        "--sampling-backend",
        "pytorch",
        "--random-seed",
        "468112651",
        "--context-length",
        "8192",
        "--max-total-tokens",
        "65536" if pressure else "8192",
        "--watchdog-timeout",
        "240",
        "--ep-dispatch-algorithm",
        "static",
    ]
    if nodes == 1 or join:
        cmd += ["--eplb-rebalance-num-iterations", "4096"]
    if elastic:
        cmd += [
            "--elastic-ep-initial-size",
            "2",
            "--max-ep-size",
            "4",
            "--elastic-ep-reuse-cuda-graph",
        ]
    if join:
        cmd += [
            "--elastic-ep-join-mode",
            "scale",
            "--elastic-ep-join-rank-offset",
            str(index),
        ]
    if recover:
        cmd += ["--elastic-ep-join-mode", "recover"]
    if strategy:
        cmd += [
            "--enable-fault-tolerance",
            "--fault-tolerance-on-error-strategy",
            strategy,
            "--fault-tolerance-timeout",
            "90",
            "--fault-tolerance-pause-timeout",
            "240",
        ]
    if env.get("SGLANG_FT_OVERLAP_SCHEDULE", "1") == "0":
        cmd.append("--disable-overlap-schedule")
    with (out / f"{tag}.log").open("w") as log:
        child = subprocess.Popen(
            cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    children[tag] = child
    record("launch.jsonl", tag=tag, pid=child.pid, cmd=cmd)
    return child


def members(tag):
    sid = children[tag].pid
    for p in psutil.process_iter():
        try:
            if (
                os.getsid(p.pid) == sid
                and p.status() != psutil.STATUS_ZOMBIE
                and p.environ().get("SERVER_TOOL_RUN_ID") == env["SERVER_TOOL_RUN_ID"]
            ):
                yield p
        except (psutil.Error, OSError):
            continue


def stop(tag):
    procs = list(members(tag))
    for op in ("suspend", "kill"):
        for p in procs:
            try:
                getattr(p, op)()
            except psutil.NoSuchProcess:
                pass
    children[tag].wait(timeout=15)
    deadline = time.monotonic() + 10
    while list(members(tag)) and time.monotonic() < deadline:
        time.sleep(0.1)
    gate("stopped_" + tag, not list(members(tag)), pids=[p.pid for p in procs])


def kill_scheduler(rank, tag="node0"):
    procs = [p for p in members(tag) if "sglang::scheduler" in " ".join(p.cmdline())]
    if len(procs) > 1:
        logs = (out / f"{tag}.log").read_text(errors="replace")
        pids = set(
            map(
                int,
                re.findall(
                    rf" DP{rank}(?: TP[0-9]+ EP[0-9]+)? PID([0-9]+)\] Init parallel begin",
                    logs,
                ),
            )
        )
        procs = [p for p in procs if p.pid in pids]
    gate("scheduler_target", len(procs) == 1, rank=rank, pids=[p.pid for p in procs])
    procs[0].kill()


def status():
    q = requests.get(api + "status", timeout=5)
    q.raise_for_status()
    data = q.json()
    record("status.jsonl", **data)
    return data


def states(data):
    return {e["id"]: e["status"] for e in data["engines"]}


def wait(expected, request_id=None, error=None, seconds=125):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        data = status()
        if not request_id or data.get("last_ft_request_id") == request_id:
            if request_id and data.get("ft_state") == "failed":
                gate(
                    request_id,
                    bool(error)
                    and data.get("ft_error") == error
                    and states(data) == expected,
                    observed=data,
                )
                return data
            if states(data) == expected and (
                not request_id
                or ("ft_state" not in data and "ft_error" not in data and not error)
            ):
                gate(request_id or "states", True, observed=data)
                return data
        time.sleep(0.4)
    raise TimeoutError((expected, data))


def apply(op, request_id, **params):
    body = dict(instruction=op, request_id=request_id, params=params)
    q = requests.post(api + "apply", json=body, timeout=10)
    gate(
        "apply_" + request_id,
        q.status_code == 202 and q.json()["request_id"] == request_id,
        body=body,
        code=q.status_code,
    )


def pause(ids, expected, request_id):
    previous = status().get("last_ft_request_id")
    apply("pause", request_id, target_dp_ranks=ids)
    data = wait(expected, seconds=60)
    gate("pause_keeps_id", data.get("last_ft_request_id") == previous)


def generate(label, rank=None, expected=200, precision=True):
    body = {
        "text": "The answer is",
        "sampling_params": {"temperature": 0, "max_new_tokens": 3, "ignore_eos": True},
        "return_logprob": True,
        "logprob_start_len": 0,
    }
    if rank is not None:
        body["routed_dp_rank"] = rank
    q = requests.post(url + "/generate", json=body, timeout=170)
    (out / f"{label}.json").write_text(q.text)
    gate(label + "_http", q.status_code == expected, code=q.status_code)
    if expected != 200:
        return
    data = q.json()
    dp = data["meta_info"]["dp_rank"]
    gate(
        label + "_route",
        (rank is None or dp == rank)
        and data["meta_info"]["finish_reason"]["type"] == "length",
        dp=dp,
    )
    if precision:
        delta = compare_generation(baseline if baseline is not None else data, data)
        gate(
            label + "_precision",
            data["output_ids"] == [25, 185, 185],
            max_logprob_delta=delta,
            ids=data["output_ids"],
        )
    return data


def controls(label, live):
    for method, op in (("GET", "server_info"), ("POST", "flush_cache")):
        q = requests.request(method, url + "/" + op, timeout=20)
        (out / f"{label}-{op}.json").write_text(q.text)
        gate(label + "_" + op, q.status_code == 200, code=q.status_code)
        if op == "server_info":
            rows = q.json()["internal_states"]
            senders = [row.get("node_rank") for row in rows]
            gate(label + "_reply_count", len(rows) == len(live), count=len(rows))
            if (
                None not in senders
                and len(set(senders)) > 1
                and not any(row.get("ep_join_rank_offset") for row in rows)
            ):
                gate(label + "_reply_set", set(senders) == set(live), senders=senders)


def replay():
    q = requests.get(url + "/metrics", timeout=12)
    q.raise_for_status()
    result = {}
    for line in q.text.splitlines():
        if (
            line.startswith("sglang:cuda_graph_passes_total{")
            and 'mode="decode_cuda_graph"' in line
        ):
            dp = int(re.search(r'dp_rank="(\d+)"', line)[1])
            result[dp] = result.get(dp, 0) + float(line.split()[-1])
    return result


def probe(label, live, graph=True, precision=True):
    before = replay() if graph else {}
    for i in live:
        generate(f"{label}-dp{i}", i, precision=precision)
    controls(label, live)
    if graph:
        deadline = time.monotonic() + 16
        while True:
            after = replay()
            if (
                all(after.get(i, 0) > before.get(i, 0) for i in live)
                or time.monotonic() > deadline
            ):
                break
            time.sleep(0.5)
        gate(
            label + "_graph",
            all(after.get(i, 0) > before.get(i, 0) for i in live),
            before=before,
            after=after,
        )


def round_robin(label, live, precision=True):
    seen = [
        generate(f"{label}-rr{i}", precision=precision)["meta_info"]["dp_rank"]
        for i in range(2 * len(live))
    ]
    gate(
        label + "_rr",
        all(
            set(seen[i : i + len(live)]) == set(live)
            for i in range(0, len(seen), len(live))
        ),
        observed=seen,
    )


def healthy(ids):
    return {i: "healthy" for i in ids}


def shrink(ids, removed, tag="node0"):
    live = [i for i in ids if i != removed]
    pause(ids, {i: "unhealthy" for i in ids}, "before-loss")
    kill_scheduler(removed, tag)
    wait({**{i: "unhealthy" for i in live}, removed: "dead"})
    apply("scale_down", "shrink", removed_dp_ranks=[removed])
    expected = {**healthy(live), removed: "dead"}
    wait(expected, "shrink")
    probe("shrunk", live)
    pause(live, {**{i: "unhealthy" for i in live}, removed: "dead"}, "pause-remaining")
    apply("retry", "retry-after-shrink")
    wait(expected, "retry-after-shrink")
    probe("retry-shrunk", live)
    generate("dead", removed, 503)
    round_robin("after", live)


def fixed(ids, removed):
    apply("retry", "early")
    wait(healthy(ids), "early", "retry_requires_all_expected_dp_paused", 15)
    pause(ids, {i: "unhealthy" for i in ids}, "pause-all")
    generate("closed", 0, 503)
    apply("retry", "resume")
    wait(healthy(ids), "resume")
    probe("resumed", ids)
    shrink(ids, removed)


def main(mode, backend):
    elastic = mode in ("grow", "grow-fault")
    n = (
        2
        if elastic or mode in ("idle", "node", "pressure-health", "pressure-pin")
        else 3
    )
    nodes = n if mode in ("continue", "native", "idle", "node") else 1
    strategy = {"continue": "continue", "native": None}.get(mode, "pause")
    check_environment(3 if elastic else n)
    for i in range(nodes):
        start(
            i,
            n,
            backend,
            strategy,
            nodes=nodes,
            elastic=elastic,
            pressure=mode.startswith("pressure"),
        )
    end = time.monotonic() + 360
    while time.monotonic() < end:
        if any(child.poll() is not None for child in children.values()):
            raise RuntimeError("server exited during startup")
        try:
            if requests.get(url + "/health", timeout=4).ok:
                break
        except requests.RequestException:
            pass
        time.sleep(1)
    else:
        raise TimeoutError("startup")
    ids = list(range(n))
    if strategy:
        wait(healthy(ids), seconds=30)
    else:
        gate(
            "ft_disabled",
            requests.get(api + "status", timeout=5).status_code in (404, 503),
        )
    global baseline
    baseline = generate("baseline", 0)
    probe("before", ids, graph=nodes == 1)
    if mode not in ("middle", "tail"):
        raise ValueError(mode)
    fixed(ids, 1 if mode == "middle" else 2)


if __name__ == "__main__":

    def on_term(*_):
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, on_term)
    try:
        main(*sys.argv[1:])
    except BaseException as exc:
        record(
            "assertions.jsonl", label="exception", error=repr(exc), **{"pass": False}
        )
        raise
    finally:
        for tag in reversed(children):
            stop(tag)
