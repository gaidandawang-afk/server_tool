"""Drive both workloads on a fixed clock, independent of outstanding responses."""

import asyncio
import gc
import json
import time


def cadence(rows):
    sent = sorted(r["sent"] for r in rows)
    gaps = [b - a for a, b in zip(sent, sent[1:])]
    gap, rate = max(gaps), (len(sent) - 1) / (sent[-1] - sent[0])
    return gap <= 0.2 and abs(rate - 10) <= 0.1, gap, rate


async def send(session, row):
    import aiohttp

    kind = row["kind"]
    stream = kind == "stream"
    options = dict(
        trace_request_ctx=row,
        timeout=aiohttp.ClientTimeout(
            total=None, connect=5, sock_read=85 if stream else 65
        ),
    )
    if kind == "health":
        async with session.get("/health_generate", **options) as q:
            row.update(code=q.status, terminal="health")
            await q.read()
        return
    rid = row["client_id"]
    row["rid"] = rid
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
    async with session.post("/generate", json=body, **options) as q:
        row["code"] = q.status
        if q.status != 200:
            row.update(terminal="http_error", error=(await q.text())[:500])
            if "DP rank 1 is unavailable." in row["error"]:
                row["terminal"] = "send_failed"
            return
        if not stream:
            meta = (await q.json())["meta_info"]
            row.update(
                dp=meta["dp_rank"],
                terminal=meta["finish_reason"]["type"],
                response_id=meta["id"],
            )
            return
        async for data in q.content:
            if data.strip() == b"data: [DONE]":
                row["done"] = True
                break
            if not data.startswith(b"data: "):
                continue
            meta = json.loads(data[6:])["meta_info"]
            if "dp" not in row and meta.get("completion_tokens", 0):
                row.update(
                    dp=meta["dp_rank"], response_id=meta["id"], first=time.time()
                )
            if "reason" in row:
                raise AssertionError(f"token after terminal event for {rid}")
            if meta["finish_reason"]:
                row.update(
                    terminal=meta["finish_reason"]["type"], reason=meta["finish_reason"]
                )


async def run(ft, extra):
    import aiohttp

    rows = []
    tasks = []
    phase = "before"
    trace = aiohttp.TraceConfig()

    async def sent(_, ctx, params):
        ctx.trace_request_ctx.update(phase=phase, sent=time.time())

    trace.on_request_headers_sent.append(sent)

    async def request(kind, i):
        row = dict(
            client_id=f"{kind}-{i}", kind=kind, start=time.time(), terminal="incomplete"
        )
        rows.append(row)
        try:
            await send(session, row)
        except aiohttp.SocketTimeoutError as exc:
            row.update(terminal="timeout", error=str(exc))
        except (aiohttp.ClientError, TimeoutError) as exc:
            row.update(terminal="transport_error", error=str(exc))
        finally:
            ft.record("requests.jsonl", **row)

    async def feed():
        start = time.monotonic()
        i = 0
        while True:
            for kind in ("rr", extra):
                tasks.append(asyncio.create_task(request(kind, i)))
            i += 1
            await asyncio.sleep(max(0, start + i / 10 - time.monotonic()))

    async with aiohttp.ClientSession(
        base_url=ft.url, connector=aiohttp.TCPConnector(limit=0), trace_configs=[trace]
    ) as session:
        feeder = asyncio.create_task(feed())
        try:
            await asyncio.sleep(1)
            streams = [asyncio.create_task(request("stream", i)) for i in range(40)]
            tasks.extend(streams)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                routes = {
                    r["rid"]: r["dp"]
                    for r in rows
                    if r["kind"] == "stream" and "dp" in r
                }
                if len(routes) == 40 or any(t.done() for t in streams):
                    break
                await asyncio.sleep(0.01)
            ft.gate(
                "streams_in_decode",
                len(routes) == 40
                and set(routes.values()) == {0, 1}
                and not any(t.done() for t in streams),
                routes=routes,
            )
            phase = "incident"
            await asyncio.to_thread(ft.kill_scheduler, 1)
            await asyncio.to_thread(ft.wait, {0: "unhealthy", 1: "dead"})
            phase = "recovery"
            await asyncio.to_thread(
                ft.apply, "scale_down", "pressure", removed_dp_ranks=[1]
            )
            await asyncio.to_thread(ft.wait, {0: "healthy", 1: "dead"}, "pressure")
            phase = "after"
            await asyncio.sleep(3.2)
        finally:
            feeder.cancel()
            await asyncio.gather(feeder, return_exceptions=True)
            await asyncio.gather(*tasks)
    return rows


def valid_short_response(row):
    # Phase records when headers were sent. An earlier request can finish during recovery.
    code, terminal = row.get("code"), row["terminal"]
    if row["kind"] == "health":
        return code in (200, 503) and terminal == "health"
    if terminal == "timeout":
        return code is None and row["phase"] != "after"
    if code == 503:
        return terminal in ("http_error", "send_failed")
    return (
        code == 200
        and terminal == "length"
        and (row["kind"] != "pin" or row.get("dp") == 1)
    )


def pressure(ft, mode):
    extra = mode.removeprefix("pressure-")
    # Keep the launcher's imported model libraries out of timed GC scans.
    # Request objects allocated during the run remain collectible.
    gc.freeze()
    try:
        rows = asyncio.run(run(ft, extra))
    finally:
        gc.unfreeze()
    ft.gate(
        "request_transport",
        all(
            "sent" in r and r["terminal"] not in ("transport_error", "incomplete")
            for r in rows
        ),
    )
    for kind, code in (("rr", 200), (extra, 503 if extra == "pin" else 200)):
        group = [r for r in rows if r["kind"] == kind]
        invalid = [r["client_id"] for r in group if not valid_short_response(r)]
        ft.gate(kind + "_responses", not invalid, invalid=invalid)
        after = [r for r in group if r["phase"] == "after"]
        steady, gap, rate = cadence(group)
        ft.gate(
            kind + "_continuous",
            {r["phase"] for r in group} == {"before", "incident", "recovery", "after"}
            and steady,
            max_interval=gap,
            per_second=rate,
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
