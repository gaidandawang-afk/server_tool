#!/usr/bin/env python3
"""Run a single committed contract or independent groups of contracts."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TOOLS = SKILL.parents[1] / "tools"


def contract(case):
    root = (SKILL / "cases").resolve()
    folder = (root / case).resolve()
    if root not in folder.parents or not all(
        (folder / f).is_file() for f in ("run.sh", "TEST.md")
    ):
        raise ValueError(f"invalid committed case: {case}")
    return folder / "run.sh"


def execute(job, args):
    profile, case, name = job
    cli = [
        sys.executable,
        str(TOOLS / "server_tool.py"),
        "--profile",
        str(profile.path),
    ]
    command = cli + [
        "run",
        "--name",
        name,
        "--script",
        str(contract(case)),
        "--attach",
        f"{SKILL / 'scripts'}:units",
        "--attach",
        f"{SKILL / 'assets' / 'sglang'}:assets",
        "--timeout",
        str(args.timeout),
    ]
    if args.allow_busy_gpus:
        command.append("--allow-busy-gpus")
    if subprocess.call(command):
        return False, False
    code = subprocess.call(
        cli + ["wait", "--name", name, "--timeout", str(args.timeout + 120)]
    )
    if code not in (0, 1) or subprocess.call(cli + ["fetch", "--name", name]):
        return False, False
    folder = profile.artifact_root / name
    result = json.loads((folder / "output/result.json").read_text(encoding="utf-8"))
    released = (folder / "control/released").is_file()
    return code == 0 and result["pass"] is True, released


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile")
    parser.add_argument("--case")
    parser.add_argument("--name")
    parser.add_argument(
        "--job", nargs=4, action="append", metavar=("GROUP", "PROFILE", "CASE", "NAME")
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--allow-busy-gpus", action="store_true")
    args = parser.parse_args()
    single = (args.profile, args.case, args.name)
    if args.job:
        if any(single) or args.repeat != 1:
            parser.error("--job cannot be combined with single-case options")
    elif not all(single) or args.repeat < 1:
        parser.error("specify --profile --case --name and a positive repeat count")
    sys.path.insert(0, str(TOOLS))
    from parallel import inspect, run_groups, validate
    from server_tool import Profile, ToolError, safe_name

    try:
        if not args.job:
            profile = Profile.load(args.profile)
            for i in range(1, args.repeat + 1):
                name = args.name if args.repeat == 1 else f"{args.name}-{i:02d}"
                if not all(execute((profile, args.case, name), args)):
                    return 1
            return 0

        groups, profiles, targets = {}, {}, set()
        for group, path, case, name in args.job:
            contract(case)
            path = Path(path).resolve()
            if path not in profiles:
                profiles[path] = Profile.load(str(path))
                profiles[path].source_identity()
            profile = profiles[path]
            dest = profile.artifact_root / safe_name(name, "run name")
            if dest in targets or dest.exists():
                parser.error(f"duplicate artifact destination: {dest}")
            targets.add(dest)
            groups.setdefault(group, []).append((profile, case, name))
        validate(
            [(g, job[0]) for g, jobs in groups.items() for job in jobs],
            {path: inspect(p) for path, p in profiles.items()},
        )
        results = run_groups(groups, lambda job: execute(job, args))
        report = [
            dict(group=g, case=c, name=n, status=s, artifacts=str(p.artifact_root / n))
            for g, jobs in groups.items()
            for (p, c, n), s in zip(jobs, results[g])
        ]
        print(json.dumps(report, indent=2))
        return int(any(row["status"] != "passed" for row in report))
    except (ToolError, ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
