"""Instrumentation for the historical overlap/TBO KV reproduction only."""
import importlib.abc
import importlib.machinery
import json
import logging
import os
import sys

import ft_forward_fault

ft_forward_fault.install_hook()


def patch_scheduler(module):
    original = module.Scheduler._ft_discard_inflight_window

    def audited(self, *args, **kwargs):
        rank = getattr(getattr(self, "ps", None), "dp_rank", getattr(self, "dp_rank", None))
        if rank != 1 or getattr(self, "_historical_kv_audited", False):
            return original(self, *args, **kwargs)
        self._historical_kv_audited = True
        batches = [getattr(self, "cur_batch_for_debug", getattr(self, "cur_batch", None)),
                   self.last_batch, self.running_batch]
        batches += [batch for batch, _ in getattr(self, "result_queue", [])]
        reqs = {r.rid: r for b in batches if b is not None for r in b.reqs}
        if self.chunked_req is not None:
            reqs[self.chunked_req.rid] = self.chunked_req

        def state():
            allocator = self.token_to_kv_pool_allocator
            pages = allocator.free_pages.cpu().tolist() + allocator.release_pages.cpu().tolist()
            free = allocator.available_size()
            evictable = self.tree_cache.evictable_size()
            protected = self.tree_cache.protected_size()
            def request_state(r):
                kv = getattr(r, "kv", r)
                return dict(rid=r.rid, row=kv.req_pool_idx, committed=kv.kv_committed_len,
                            allocated=kv.kv_allocated_len,
                            actual_tokens=len(r.origin_input_ids)+len(r.output_ids),
                            finished=r.finished())
            return dict(capacity=allocator.size, free=free, evictable=evictable,
                        protected=protected, unaccounted=allocator.size-free-evictable-protected,
                        free_pages_unique=len(pages) == len(set(pages)),
                        free_rows=len(self.req_to_token_pool.free_slots),
                        requests=[request_state(r) for r in reqs.values()])

        before = state()
        success = original(self, *args, **kwargs)
        record = dict(before=before, after=state(), success=success, exception=str(args),
                      release_mode=os.environ.get("SGLANG_TEST_FT_KV_RELEASE", "fixed"),
                      pop_before=os.environ.get("SGLANG_TEST_FT_POP_BEFORE", "0"))
        with open(os.path.join(os.environ["SERVER_TOOL_OUTPUT_ROOT"], "kv-audit.json"), "w") as f:
            json.dump(record, f, indent=2)
        logging.getLogger(__name__).warning("HISTORICAL_KV_AUDIT %s", json.dumps(record))
        return success

    module.Scheduler._ft_discard_inflight_window = audited


class Loader(importlib.abc.Loader):
    def __init__(self, original):
        self.original = original

    def create_module(self, spec):
        return self.original.create_module(spec)

    def exec_module(self, module):
        self.original.exec_module(module)
        patch_scheduler(module)


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname != "sglang.srt.managers.scheduler":
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is not None:
            spec.loader = Loader(spec.loader)
        return spec


sys.meta_path.insert(0, Finder())
