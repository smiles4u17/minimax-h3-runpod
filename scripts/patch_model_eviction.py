"""Protect ComfyUI 0.50 eviction from reentrant weakref cleanup during VAE load."""
import hashlib
from pathlib import Path
import sys


def patch(source):
    if hashlib.sha256(source.encode()).hexdigest() != "c365695f924ca67765ab629d63ec7d3ef581b086ba7ee57aa02ea65b3fdf7302":
        raise ValueError("Review model eviction against the updated ComfyUI source")
    start = source.index("    unloaded_model = []", source.index("def free_memory("))
    end = source.index("    if not for_dynamic and pins_required", start)
    block = source[start:end].replace("    unloaded_model = []", "    candidates = current_loaded_models.copy()")
    block = block.replace("len(current_loaded_models)", "len(candidates)")
    block = block.replace("shift_model = current_loaded_models[i]", "shift_model = candidates[i]")
    block = block.replace("if device is None or shift_model.device == device:",
                          "if shift_model.real_model is not None and shift_model.real_model() is not None and (device is None or shift_model.device == device):")
    block = block.replace("        i = x[-1]", """        candidate = candidates[x[-1]]
        # Model finalizers may have removed another entry since sorting.
        patcher = candidate.model
        if patcher is None or not any(entry is candidate for entry in current_loaded_models):
            continue""")
    block = block.replace("current_loaded_models[i].model.", "patcher.")
    block = block.replace("current_loaded_models[i].model_unload", "candidate.model_unload")
    block = block[:block.index("            unloaded_model.append")] + """            # Remove immediately, before another unload can trigger cleanup.
            current_loaded_models[:] = [m for m in current_loaded_models if m is not candidate]
            unloaded_models.append(candidate)

"""
    source = source[:start] + block + source[end:].replace("if len(unloaded_model) > 0:", "if unloaded_models:", 1)
    source = source.replace("return self.real_model() is not None and self.model is None",
                            "return self.real_model is not None and self.real_model() is not None and self.model is None")
    return source.replace("if current_loaded_models[i].real_model() is None:",
                          "if current_loaded_models[i].real_model is None or current_loaded_models[i].real_model() is None:")


if __name__ == "__main__":
    path = Path(sys.argv[1])
    result = patch(path.read_text())
    compile(result, str(path), "exec")
    path.write_text(result)
