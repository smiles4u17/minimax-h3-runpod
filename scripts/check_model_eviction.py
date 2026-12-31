"""Exercise the actual ComfyUI function without loading CUDA or model weights."""
import logging
from pathlib import Path
import sys


def check(source):
    active = []
    namespace = dict(current_loaded_models=active, logging=logging, sys=sys,
                     detail=lambda *args: None, cleanup_models_gc=lambda: None, DISABLE_SMART_MEMORY=False,
                     soft_empty_cache=lambda: None, get_free_memory=lambda device: 0)
    exec(source[source.index("def free_memory("):source.index("def load_models_gpu(")], namespace)
    evicted = []

    class Entry:
        device = "cuda"

        def __init__(self, rank):
            self.rank = rank
            self.model = self
            self.real_model = lambda: self

        def model_memory(self):
            return 100

        def model_offloaded_memory(self):
            return self.rank

        def is_dynamic(self):
            return False

        def is_dead(self):
            return False

        def model_unload(self, amount):
            if self.rank == 4:
                active.pop(0)  # a finalizer removed an earlier entry
            if self.rank == 2:
                return False  # partial offload
            self.real_model = None
            evicted.append(self.rank)
            return True

    active.extend(Entry(i) for i in [1, 4, 3, 2, 5])
    freed = namespace["free_memory"](1024, "cuda", keep_loaded=[active[-1]])
    assert evicted == [4, 3]
    assert [m.rank for m in freed] == [4, 3]
    assert [m.rank for m in active] == [2, 5]


if __name__ == "__main__":
    check(Path(sys.argv[1]).read_text())
