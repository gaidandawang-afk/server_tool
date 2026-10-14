"""Inject one coordinated recoverable ModelRunner forward fault."""

import importlib.abc
import os
import sys


ENV_RANKS = "SGLANG_TEST_FT_RECOVERABLE_FAULT_RANK"
ENV_TRIGGER = "SGLANG_TEST_FT_RECOVERABLE_FAULT_FILE"
ENV_DONE = "SGLANG_TEST_FT_RECOVERABLE_FAULT_DONE_FILE"
ENV_LOCAL_ONLY = "SGLANG_TEST_FT_RECOVERABLE_FAULT_LOCAL_ONLY"
TARGET_MODULE = "sglang.srt.model_executor.model_runner"


def resolve_model_runner_rank(model_runner):
    parallel_state = getattr(model_runner, "ps", None)
    dp_rank = getattr(model_runner, "dp_rank", None)
    if dp_rank is None and parallel_state is not None:
        dp_rank = getattr(parallel_state, "dp_rank", None)
    if dp_rank is not None:
        return dp_rank

    tp_rank = getattr(model_runner, "tp_rank", None)
    if tp_rank is None and parallel_state is not None:
        tp_rank = getattr(parallel_state, "tp_rank", None)
    if tp_rank is None:
        from sglang.srt.runtime_context import get_parallel

        return get_parallel().dp_rank
    return tp_rank


def local_only_fault_enabled():
    return os.environ.get(ENV_LOCAL_ONLY, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class FaultInjectLoader(importlib.abc.Loader):
    def __init__(self, real_loader):
        self.real_loader = real_loader

    def create_module(self, spec):
        return self.real_loader.create_module(spec)

    def exec_module(self, module):
        self.real_loader.exec_module(module)
        patch_forward(module)


class FaultInjectFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname != TARGET_MODULE:
            return None
        for finder in sys.meta_path:
            if finder is self:
                continue
            try:
                spec = finder.find_spec(fullname, path, target)
            except (ImportError, AttributeError):
                continue
            if spec is not None:
                spec.loader = FaultInjectLoader(spec.loader)
                return spec
        return None


def patch_forward(module):
    target_raw = os.environ.get(ENV_RANKS)
    if not target_raw:
        return
    try:
        target_ranks = {
            int(value.strip()) for value in target_raw.split(",") if value.strip()
        }
    except ValueError:
        return

    trigger_file = os.environ.get(ENV_TRIGGER, "")
    done_file = os.environ.get(ENV_DONE, "")
    model_runner = module.ModelRunner
    original_forward = model_runner.forward
    injected = [False]

    def patched_forward(self, forward_batch, **kwargs):
        if injected[0]:
            return original_forward(self, forward_batch, **kwargs)

        rank = resolve_model_runner_rank(self)
        local_trigger = rank in target_ranks and (
            not trigger_file or os.path.exists(trigger_file)
        )

        should_fault = local_trigger
        if not local_only_fault_enabled():
            import torch
            import torch.distributed as dist

            fault_flag = torch.tensor([int(local_trigger)], dtype=torch.int32)
            tp_group = getattr(self, "tp_group", None)
            if tp_group is None:
                from sglang.srt.runtime_context import get_parallel

                tp_group = get_parallel().tp_group
            if tp_group is not None and tp_group.world_size > 1:
                dist.all_reduce(
                    fault_flag,
                    op=dist.ReduceOp.MAX,
                    group=tp_group.cpu_group,
                )
            should_fault = bool(fault_flag.item())
        if not should_fault:
            return original_forward(self, forward_batch, **kwargs)

        # With a sparse committed topology, throwing before the model forward
        # would leave the other surviving DP ranks entering the EP collective
        # alone.  Complete the coordinated forward first, then inject the
        # Scheduler-local recoverable failure on the selected rank.
        if local_only_fault_enabled():
            original_forward(self, forward_batch, **kwargs)

        injected[0] = True
        if local_trigger and done_file:
            try:
                with open(done_file, "a", encoding="utf-8") as handle:
                    handle.write(
                        f"pid={os.getpid()} rank={rank} "
                        f"forward_pass_id={self.forward_pass_id}\n"
                    )
            except OSError:
                pass
        raise RuntimeError(
            "Injected coordinated recoverable FT forward fault for "
            f"model runner rank(s) {sorted(target_ranks)}"
        )

    model_runner.forward = patched_forward


def install_hook():
    if os.environ.get(ENV_RANKS):
        sys.meta_path.insert(0, FaultInjectFinder())
