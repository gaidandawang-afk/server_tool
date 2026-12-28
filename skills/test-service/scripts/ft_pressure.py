"""Keep round-robin and one companion workload active across a DP1 failure."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests


def pressure(ft, mode):
    extra = mode.removeprefix("pressure-")
    stop = threading.Event()
    active = {}
    lock = threading.Lock()
    futures = []
    phase = "before"

    def request(kind, i):
        rid = f"{kind}-{i}"
        stream = kind == "stream"
        row = dict(client_id=rid, kind=kind, phase=phase, start=time.time())
        try:
            if kind == "health":
                q = requests.get(ft.url + "/health_generate", timeout=(5, 65))
                row.update(code=q.status_code, terminal="health")
                return row
            body = dict(
                text="The answer is",
                rid=rid,
                stream=stream,
                sampling_params=dict(
                    temperature=0, ignore_eos=True, max_new_tokens=1024 if stream else 8
                ),
            )
            if kind == "pin":
                body["routed_dp_rank"] = 1
            row["rid"] = rid
            with requests.post(
                ft.url + "/generate",
                json=body,
                stream=stream,
                timeout=(5, 85 if stream else 65),
            ) as q:
                row["code"] = q.status_code
                if q.status_code != 200:
                    row.update(terminal="http_error", error=q.text[:500])
                    if "DP rank 1 is unavailable." in q.text:
                        row["terminal"] = "send_failed"
                    return row
                if not stream:
                    meta = q.json()["meta_info"]
                    row.update(
                        dp=meta["dp_rank"],
                        terminal=meta["finish_reason"]["type"],
                        response_id=meta["id"],
                    )
                    return row
                row["terminal"] = "incomplete"
                for data in q.iter_lines(chunk_size=1):
                    if data == b"data: [DONE]":
                        row["done"] = True
                        break
                    if not data.startswith(b"data: "):
                        continue
                    meta = json.loads(data[6:])["meta_info"]
                    if "dp" not in row and meta.get("completion_tokens", 0):
                        row.update(
                            dp=meta["dp_rank"],
                            response_id=meta["id"],
                            first=time.time(),
                        )
                        with lock:
                            active[rid] = row["dp"]
                    if meta["finish_reason"]:
                        row.update(
                            terminal=meta["finish_reason"]["type"],
                            reason=meta["finish_reason"],
                        )
                    elif row["terminal"] != "incomplete":
                        raise AssertionError(f"token after terminal event for {rid}")
        except requests.RequestException as exc:
            row["terminal"] = (
                "timeout" if "read timed out" in str(exc).lower() else "transport_error"
            )
            row["error"] = str(exc)
        finally:
            with lock:
                active.pop(rid, None)
                ft.record("requests.jsonl", **row)
        return row

    def feed():
        i = 0
        start = time.monotonic()
        while not stop.is_set():
            for kind in ("rr", extra):
                futures.append(pool.submit(request, kind, i))
            i += 1
            stop.wait(max(0, start + i / 10 - time.monotonic()))

    with ThreadPoolExecutor(max_workers=128) as pool:
        feeder = threading.Thread(target=feed)
        feeder.start()
        try:
            for i in range(40):
                futures.append(pool.submit(request, "stream", i))
            deadline = time.monotonic() + 45
            while len(active) < 40 and time.monotonic() < deadline:
                time.sleep(0.02)
            with lock:
                ft.gate(
                    "streams_in_decode",
                    len(active) == 40 and set(active.values()) == {0, 1},
                    routes=active.copy(),
                )
                phase = "incident"
                ft.kill_scheduler(1)
            ft.wait({0: "unhealthy", 1: "dead"})
            phase = "recovery"
            ft.apply("scale_down", "pressure", removed_dp_ranks=[1])
            ft.wait({0: "healthy", 1: "dead"}, "pressure")
            phase = "after"
            time.sleep(3.2)
        finally:
            stop.set()
            feeder.join()
    rows = [f.result() for f in futures]
    for kind, code in (("rr", 200), (extra, 503 if extra == "pin" else 200)):
        group = [r for r in rows if r["kind"] == kind]
        after = [r for r in group if r["phase"] == "after"]
        ft.gate(
            kind + "_continuous",
            {r["phase"] for r in group} == {"before", "incident", "recovery", "after"},
        )
        ft.gate(
            kind + "_after",
            bool(after)
            and all(
                r.get("code") == code
                and (kind != "rr" or (r.get("dp") == 0 and r["terminal"] == "length"))
                for r in after
            ),
            count=len(after),
        )
    streams = [r for r in rows if r["kind"] == "stream"]
    ft.gate(
        "streams_terminal",
        len(streams) == 40
        and all(
            (
                r["terminal"] == "abort"
                and r.get("done")
                and r["reason"].get("status_code") == 503
            )
            if r["dp"] == 0
            else r["terminal"] == "timeout"
            for r in streams
        ),
    )
    failed = [r for r in rows if r["terminal"] == "send_failed"]
    if failed:
        ft.gate(
            "dispatch_errors", all(r["code"] == 503 for r in failed), count=len(failed)
        )
    ft.record(
        "coverage.jsonl",
        dispatch_rejections=len(failed),
        short_unattributed_timeouts=sum(
            r["kind"] in ("pin", "rr") and r["terminal"] == "timeout" for r in rows
        ),
    )
    ft.gate(
        "request_ids",
        all(r["rid"] == r["response_id"] for r in rows if "response_id" in r),
    )
    ft.probe("final", [0], graph=False)
