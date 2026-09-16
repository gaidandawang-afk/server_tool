"""Two live decode streams, coordinated forward fault, and KV audit."""
import concurrent.futures
import json
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.request

port, output, trigger, expectation = sys.argv[1:]
root = Path(output)
base = f"http://127.0.0.1:{port}"
decoded = [threading.Event(), threading.Event()]


def generate(rid, tokens=10, stream=False):
    return dict(rid=rid, text="Count upward slowly, writing one integer per line.",
                routed_dp_rank=1, stream=stream,
                sampling_params=dict(max_new_tokens=tokens, temperature=0.0, ignore_eos=True))


def request(payload):
    return urllib.request.Request(base + "/generate", data=json.dumps(payload).encode(),
                                  headers={"Content-Type": "application/json"})


def once(name):
    payload = generate(name)
    record = dict(request=payload)
    try:
        with urllib.request.urlopen(request(payload), timeout=180) as response:
            record.update(status=response.status, body=json.loads(response.read()))
    except Exception as exc:
        record["error"] = repr(exc)
    (root / f"{name}.json").write_text(json.dumps(record, indent=2))
    assert record.get("status") == 200, record
    assert len(record["body"]["output_ids"]) == 10, record
    return record["body"]["output_ids"]


def stream(index):
    rid = f"historical-stream-{index}"
    payload = generate(rid, 256, True)
    record = dict(request=payload, events=[])
    try:
        with urllib.request.urlopen(request(payload), timeout=180) as response:
            record["status"] = response.status
            with (root / f"{rid}.sse").open("w") as raw:
                for line in response:
                    text = line.decode()
                    raw.write(text)
                    raw.flush()
                    if not text.startswith("data: "):
                        continue
                    data = text[6:].strip()
                    if data == "[DONE]":
                        break
                    event = json.loads(data)
                    record["events"].append(event)
                    meta = event.get("meta_info", {})
                    if meta.get("completion_tokens", 0) >= 2 and not meta.get("finish_reason"):
                        decoded[index].set()
    except Exception as exc:
        record["error"] = repr(exc)
    (root / f"{rid}.json").write_text(json.dumps(record, indent=2))
    return record


baseline = once("baseline")
pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
futures = [pool.submit(stream, i) for i in range(2)]
try:
    deadline = time.monotonic() + 120
    pattern = re.compile(r"tbo_split_seq_index=1 .*bs=2 .*forward_mode=(?:ForwardMode.DECODE|2)\b")
    while time.monotonic() < deadline:
        log = (root / "server.log").read_text(errors="replace")
        if all(e.is_set() for e in decoded) and pattern.search(log):
            break
        if any(f.done() for f in futures):
            raise AssertionError("stream ended before two-request TBO window")
        time.sleep(0.1)
    else:
        raise AssertionError("two-request TBO decode window not observed")
    (root / "trigger-evidence.json").write_text(json.dumps(dict(
        both_streams_decoding=True, tbo_line=pattern.search(log).group(0)), indent=2))
    Path(trigger).write_text("inject\n")
    results = [f.result(timeout=180) for f in futures]
finally:
    pool.shutdown(wait=True)

for result in results:
    assert result.get("status") == 200 and "error" not in result, result
    terminals = [e.get("meta_info", {}).get("finish_reason") for e in result["events"]
                 if e.get("meta_info", {}).get("finish_reason")]
    assert len(terminals) == 1, terminals
    assert terminals[0]["type"] == "abort" and terminals[0]["status_code"] == 503, terminals
    assert terminals[0]["err_type"] == "SchedulerFault", terminals

deadline = time.monotonic() + 20
while not (root / "kv-audit.json").exists() and time.monotonic() < deadline:
    time.sleep(0.1)
audit = json.loads((root / "kv-audit.json").read_text())
assert audit["success"] and len(audit["before"]["requests"]) == 2, audit
assert all(r["row"] is None for r in audit["after"]["requests"]), audit
assert audit["after"]["free_pages_unique"], audit
assert all(r["committed"] > r["actual_tokens"] for r in audit["before"]["requests"]), audit
# Observe idle memory checks briefly; historical old code can otherwise spin.
time.sleep(2)
after = once("after")
assert after == baseline, (baseline, after)
log = (root / "server.log").read_text(errors="replace")
leaks = log.count("pool memory leak detected")
summary = dict(expectation=expectation, unaccounted=audit["after"]["unaccounted"],
               leak_log_occurrences=leaks, baseline=baseline, after=after,
               streams_aborted_once=2, audit=audit)
(root / "summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary), flush=True)
if expectation == "leak":
    assert audit["after"]["unaccounted"] == 2 and leaks > 0, summary
else:
    assert expectation == "clean"
    assert audit["after"]["unaccounted"] == 0 and leaks == 0, summary
