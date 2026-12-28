"""Check group isolation, FT completion and precision without a live cluster."""

import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/test-service"
SCRIPTS = SKILL / "scripts"
sys.path[:0] = [str(ROOT / "tools"), str(SCRIPTS)]
try:
    from parallel import Resources, run_groups, validate
    from ft_pressure import cadence, valid_short_response
    from server_tool import Profile, ToolError
    from assert_output_ids import compare_generation
finally:
    del sys.path[:2]


def profile(name, port):
    return Profile(
        Path(name),
        {
            "REMOTE_TASK_ROOT": "/tasks/" + name,
            "REMOTE_PROJECT_ROOT": "/projects/" + name,
            "LOCAL_ARTIFACT_ROOT": "work/" + name,
            "PORT_BASE": str(port),
            "PORT_COUNT": "12",
        },
    )


class GroupTests(unittest.TestCase):
    def test_isolation(self):
        a, b = profile("a", 6100), profile("b", 6111)
        users = [("one", a), ("two", b)]
        resources = {
            a.path: Resources("net1", {"gpu1"}),
            b.path: Resources("net1", {"gpu2"}),
        }
        with self.assertRaisesRegex(ToolError, "ports"):
            validate(users, resources)
        resources[b.path] = Resources("net2", {"gpu1"})
        with self.assertRaisesRegex(ToolError, "GPU"):
            validate(users, resources)
        resources[b.path] = Resources("net2", {"gpu2"})
        validate(users, resources)
        validate([("one", a), ("one", a)], resources)
        for key in ["REMOTE_TASK_ROOT", "REMOTE_PROJECT_ROOT", "LOCAL_ARTIFACT_ROOT"]:
            b = profile("b", 6200)
            b.values[key] = a.values[key] + "/child"
            with self.assertRaisesRegex(ToolError, "roots"):
                validate([("one", a), ("two", b)], resources)

    def test_parallel_start_serial_reuse_and_block(self):
        barrier = threading.Barrier(2, timeout=3)
        ran = []

        def execute(job):
            ran.append(job)
            if job in (1, 3):
                barrier.wait()
            if job == 1:
                raise OSError("connection lost")
            return job != 3, True

        self.assertEqual(
            run_groups({"a": [1, 2], "b": [3, 4]}, execute),
            {"a": ["failed", "blocked"], "b": ["failed", "passed"]},
        )
        self.assertNotIn(2, ran)
        self.assertLess(ran.index(3), ran.index(4))
        self.assertEqual(
            run_groups({"a": [1, 2]}, lambda _: (True, False)),
            {"a": ["failed", "blocked"]},
        )


class FTTests(unittest.TestCase):
    def test_pressure_cannot_pass_on_queued_work_alone(self):
        evenly_spaced = [dict(sent=i / 10) for i in range(401)]
        self.assertTrue(cadence(evenly_spaced)[0])
        # Same count and mean rate but a 19-second stall followed by a burst.
        for row in evenly_spaced[10:200]:
            row["sent"] = 20
        self.assertFalse(cadence(evenly_spaced)[0])

    def test_pressure_rejects_one_bad_response_in_each_phase(self):
        for kind in ("rr", "pin", "health"):
            for phase in ("before", "incident", "recovery", "after"):
                with self.subTest(kind=kind, phase=phase):
                    row = dict(kind=kind, phase=phase)
                    terminal = "health" if kind == "health" else "http_error"
                    self.assertFalse(
                        valid_short_response(dict(row, code=500, terminal=terminal))
                    )
                    if phase != "after":
                        self.assertTrue(
                            valid_short_response(dict(row, code=503, terminal=terminal))
                        )
                    self.assertEqual(
                        valid_short_response(dict(row, terminal="timeout")),
                        kind != "health" and phase != "after",
                    )

    def test_pressure_checks_each_successful_pin_destination(self):
        for phase in ("before", "incident", "recovery"):
            row = dict(kind="pin", phase=phase, code=200, terminal="length")
            self.assertTrue(valid_short_response(dict(row, dp=1)))
            self.assertFalse(valid_short_response(dict(row, dp=0)))
            self.assertFalse(valid_short_response(row))
            self.assertTrue(valid_short_response(dict(row, kind="rr", dp=0)))
            self.assertTrue(
                valid_short_response(dict(row, kind="health", terminal="health"))
            )
            self.assertTrue(
                valid_short_response(dict(row, code=503, terminal="send_failed"))
            )

    def test_completion_requires_current_id_and_state(self):
        ops = (SCRIPTS / "sglang_ft_ops.sh").read_text(encoding="utf-8")
        parser = (
            ops.split("sg_wait_ft_status() {", 1)[1]
            .split("<<'PY'\n", 1)[1]
            .split("\nPY\n", 1)[0]
        )
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "status.json"
            for request, fields, prefix in [
                ("other", {}, "pending_request_id="),
                ("same", {"ft_state": "recovering"}, "pending_state="),
                ("same", {"ft_state": "failed", "ft_error": "bad"}, "error\tbad"),
                ("same", {}, "0=healthy"),
                ("", {"ft_state": "failed", "ft_error": "old"}, "0=healthy"),
            ]:
                data.write_text(
                    json.dumps(
                        dict(
                            schema_version=1,
                            total_engines=1,
                            engines=[dict(id=0, status="healthy")],
                            last_ft_request_id="same",
                            **fields,
                        )
                    )
                )
                output = subprocess.check_output(
                    [sys.executable, "-c", parser, str(data), request], text=True
                )
                self.assertTrue(output.startswith(prefix), output)

    def test_token_aligned_precision(self):
        def result(x):
            return dict(
                output_ids=[25, 185],
                meta_info=dict(output_token_logprobs=[[x, 25], [0, 185]]),
            )

        self.assertEqual(compare_generation(result(0), result(-0.05)), 0.05)
        for x in (-0.1755, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                compare_generation(result(0), result(x))
        for rows in ([[0, 25]], [[0, 25], [0, 186]]):
            bad = result(0)
            bad["meta_info"]["output_token_logprobs"] = rows
            with self.assertRaises(ValueError):
                compare_generation(result(0), bad)
        bad = result(0)
        bad["output_ids"][0] = 42
        with self.assertRaises(ValueError):
            compare_generation(result(0), bad)

    def test_v1_inventory_and_baseline_before_injection(self):
        folder = SKILL / "cases/sglang"
        index = (folder / "INDEX.md").read_text(encoding="utf-8")
        v1 = {p.name for p in folder.glob("fault-v1-*") if p.is_dir()}
        self.assertEqual(len(v1), 12)
        self.assertEqual(set(re.findall(r"\((fault-v1-[a-z-]+)/TEST.md\)", index)), v1)
        for name in v1:
            case = folder / name
            self.assertIn(
                "codex/ft-40078-v1-review",
                (case / "TEST.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "/units/ft_v1.sh", (case / "run.sh").read_text(encoding="utf-8")
            )
        driver = (
            (SCRIPTS / "ft_v1.py")
            .read_text(encoding="utf-8")
            .split("def main(mode, backend):")[1]
        )
        for call in ("fixed(ids,", "growth(mode,", "node_loss(mode,", "pressure(sys."):
            self.assertLess(driver.index('probe("before"'), driver.index(call))
