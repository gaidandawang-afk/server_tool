"""Collect matched greedy outputs and logprobs without a circular accuracy oracle."""
import ast
import json
import math
import os
from pathlib import Path
import sys
import urllib.request

port, output, phase = sys.argv[1:]
root = Path(output)
log = (root / "server.log").read_text(errors="replace")
args = ast.literal_eval(next(line.split("server_args=", 1)[1]
                             for line in log.splitlines() if "server_args=" in line))
assert args["eplb_algorithm"] == "elasticity_aware", args["eplb_algorithm"]
assert args["ep_dispatch_algorithm"] == os.environ["SGLANG_FT_EP_DISPATCH_ALGORITHM"]
(root / "resolved-dispatch.json").write_text(json.dumps({k: args[k] for k in
    ("eplb_algorithm", "ep_dispatch_algorithm", "random_seed", "enable_deterministic_inference")}, indent=2))
prompts = ["Count upward slowly, writing one integer per line.",
           "Calculate 17 times 23. Explain the calculation briefly.",
           "Explain why the sky appears blue in two sentences."]
for repeat in range(2):
    for rank in (0, 2, 3):
        for index, prompt in enumerate(prompts):
            payload = dict(text=prompt, routed_dp_rank=rank, return_logprob=True,
                           top_logprobs_num=5,
                           sampling_params=dict(temperature=0.0, max_new_tokens=16, ignore_eos=True))
            record = dict(request=payload)
            name = f"{phase}-r{rank}-p{index}-repeat{repeat}"
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{port}/generate",
                    data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=180) as response:
                    record.update(status=response.status, body=json.loads(response.read()))
            except Exception as exc:
                record["error"] = repr(exc)
            (root / f"{name}.json").write_text(json.dumps(record, indent=2))
            assert record.get("status") == 200, record
            body = record["body"]
            assert len(body["output_ids"]) == 16, body
            assert body["meta_info"]["finish_reason"]["type"] != "abort", body
            scores = body["meta_info"]["output_token_logprobs"]
            assert len(scores) == 16 and all(math.isfinite(x[0]) for x in scores), scores
            print(name, body["output_ids"], flush=True)
