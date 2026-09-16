---
name: install-environment
description: Install and validate shared runtime dependencies, including immutable parallel versions of ABI-sensitive Python packages selected by task profiles.
---

# Install Environment

Use this skill when the shared Python, CUDA-facing dependencies, stable Mooncake installation
or common caches need to be installed for the first time.

## Rules

1. Inspect the container, driver, CUDA, Python, disk and existing environment before writing.
2. Install only shared, task-independent dependencies under `/data2/iws`.
3. Reuse stable roots across tasks; do not create environment IDs, mutable version pointers or repair flows.
4. Do not place tested source code, task-specific builds, ports, GPU choices or service state in the shared environment.
5. Use isolated virtual environments where applicable; do not mutate system or user packages implicitly.
6. Record exact package versions, commands and acceptance output.
7. If an installed environment is inconsistent, stop and report it rather than inventing an automatic repair.

## Parallel package versions

Install ABI-sensitive versions that must coexist under distinct immutable paths such as
`/data2/iws/deps/sglang-kernel/cu130-cp312/<version>`. Select one exact root in the task
profile. Never overwrite a populated version root or switch a global `current` link.

Use `scripts/install-python-package-version.sh` for a new version root. After installation,
validate the distribution version, imported module path and branch-required symbols.

## Slow downloads: proxies and mirrors

When a wheel download stalls or its measured throughput will exceed the installation
budget, inspect downloaded bytes over a short interval before retrying. A reachable
index page does not prove the large wheel can be downloaded quickly.

- Inspect existing proxy and index settings without printing credentials. Probe from
  the remote container that performs the installation; a working local proxy may not
  be reachable there, and container `localhost` is not the user's workstation.
- Compare the current route with an available trusted HTTPS mirror or an already
  configured, reachable proxy. Use bounded requests and a small sample of the exact
  wheel (for example, at most 1 MiB), recording bytes and elapsed time. Tsinghua
  (`https://pypi.tuna.tsinghua.edu.cn/simple`) and Aliyun
  (`https://mirrors.aliyun.com/pypi/simple`) are candidates, not guaranteed defaults.
- Select the measured working route for this installation only. Pass a mirror as the
  install script's optional third `index-url` argument; scope proxy overrides to the
  command. Preserve exact package/version and Python/CUDA/ABI requirements. Do not
  rewrite global pip/proxy configuration or disable TLS verification.
- Before switching an active download, record and verify its task-owned PID/PGID,
  stop that attempt, and confirm it exited. Start a distinctly named attempt, retain
  both logs, and never run competing installers against the same version root.
- Keep the selected source, sanitized route, timing, pip install report and wheel
  SHA-256. Compare with the authoritative package-index hash or an existing trusted
  lock when available; a mirror's own hash alone is not independent verification.
  Then validate the installed version, import path and required symbols as usual.

Switch when the probe provides evidence; do not repeatedly restart the same slow
download. If no tested route works within the bounded budget, report the network
blocker and retain evidence rather than changing dependency versions to make it pass.

Mooncake is part of the shared environment only when it is an installed stable dependency.
A Mooncake branch being developed or tested belongs to a task. Use
`build-mooncake-wheel` when that task needs an isolated CUDA EP/PG development wheel.
