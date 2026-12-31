from __future__ import annotations

import base64
import copy
import ipaddress
import json
import math
import mimetypes
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import runpod
from h3_workflow_options import reference_frame_cap, runtime_options, SOL_VAES
from telemetry import JobTelemetry, is_oom, runtime_inventory, redact
from output_naming import copy_flat_output
from h3_attention_profiles import apply_profile as apply_attention_profile, validate_attention
from h3_acceleration import recipe as acceleration_recipe


COMFY_ROOT = Path(os.environ.get("COMFY_ROOT", "/comfyui"))
INPUT_DIR = COMFY_ROOT / "input"
OUTPUT_DIR = COMFY_ROOT / "output"
FLAT_OUTPUT_DIR = Path("/runpod-volume/outputs")
VOLUME_ROOT = Path(os.environ.get("RUNPOD_VOLUME_ROOT", "/runpod-volume"))
TEMPLATE_DIR = Path(os.environ.get("WORKFLOW_DIR", "/opt/minimax-h3/workflows"))
COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_HOST = os.environ.get("COMFY_HOST", "127.0.0.1")
COMFY_PORT = int(os.environ.get("COMFY_PORT", "8188"))
COMFY_START_TIMEOUT = int(os.environ.get("COMFY_START_TIMEOUT_SECONDS", "180"))
JOB_TIMEOUT = int(os.environ.get("JOB_TIMEOUT_SECONDS", "3600"))
MAX_ASSET_BYTES = int(os.environ.get("MAX_ASSET_MB", "250")) * 1024 * 1024
MAX_BASE64_BYTES = int(os.environ.get("MAX_RETURN_BASE64_MB", "6")) * 1024 * 1024
LOW_VRAM_THRESHOLD_GB = float(os.environ.get("H3_LOW_VRAM_THRESHOLD_GB", "48"))

BLACKWELL_ENCODER = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
UNIVERSAL_ENCODER = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
SAGE_CAPABILITIES = {(8, 9), (12, 0)}
SAMPLERS = set(json.loads((Path(__file__).parent / 'h3_sampling.json').read_text())['samplers'])
SCHEDULERS = {"simple", "beta", "normal", "sgm_uniform", "karras", "exponential", "ddim_uniform", "linear_quadratic", "kl_optimal"}

_COMFY_PROCESS: subprocess.Popen[Any] | None = None
_COMFY_LOCK = threading.Lock()
_WORKER_STARTED = time.monotonic()
WORKER_MAX_SECONDS = 7200


def worker_refresh_due():
    # Retire at a completed-job boundary rather than starting a long job with too little life left.
    return time.monotonic() - _WORKER_STARTED >= WORKER_MAX_SECONDS - 5400


def runtime_limits(payload):
    maximum = min(int(payload.get('max_runtime_seconds', os.environ.get('H3_MAX_RUNTIME_SECONDS', '5400'))), 5400)
    idle = min(int(payload.get('idle_timeout_seconds', os.environ.get('H3_IDLE_TIMEOUT_SECONDS', '900'))), 900, maximum)
    if not 60 <= idle <= maximum:
        raise InputError('Timeouts require 60 <= inactivity <= maximum runtime; hard caps are 900/5400 seconds')
    remaining = int(WORKER_MAX_SECONDS - (time.monotonic() - _WORKER_STARTED))
    if remaining < 60:
        raise TimeoutError('H3 worker lifetime reached; refresh required')
    return min(maximum, remaining), min(idle, remaining)

TASKS = {
    "fl2v": {
        "template": "fl2v.json",
        "conditioning": "182",
        "save": "900",
    },
    "r2v": {
        "template": "r2v.json",
        "conditioning": "136",
        "save": "92",
    },
}


class ComfySubmissionFailure(RuntimeError):
    """The HTTP server answered, but the prompt worker may have stopped."""

class InputError(ValueError):
    pass


def _load_template(name: str) -> dict[str, Any]:
    return json.loads((TEMPLATE_DIR / name).read_text(encoding="utf-8"))


def _comfy_ready() -> bool:
    try:
        response = requests.get(f"{COMFY_URL}/system_stats", timeout=5)
        return response.status_code < 400
    except requests.RequestException:
        return False


def _ensure_comfy_ready(timeout: int = COMFY_START_TIMEOUT) -> None:
    """Recover ComfyUI if FlashBoot or a process crash left only the handler alive."""
    global _COMFY_PROCESS
    if _comfy_ready():
        return
    with _COMFY_LOCK:
        if _comfy_ready():
            return
        if _COMFY_PROCESS is None or _COMFY_PROCESS.poll() is not None:
            command = [
                sys.executable,
                str(COMFY_ROOT / "main.py"),
                "--listen",
                COMFY_HOST,
                "--port",
                str(COMFY_PORT),
                "--extra-model-paths-config",
                "/opt/minimax-h3/extra_model_paths.yaml",
                *_comfy_launch_args(),
            ]
            print("ComfyUI is unavailable; starting a replacement process.", flush=True)
            with open(os.environ.get('H3_COMFY_LOG', '/tmp/h3-comfy.log'), 'ab', buffering=0) as log_file:
                _COMFY_PROCESS = subprocess.Popen(command, cwd=str(COMFY_ROOT), stdout=log_file, stderr=subprocess.STDOUT)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if _comfy_ready():
                print("ComfyUI replacement is ready.", flush=True)
                return
            if _COMFY_PROCESS.poll() is not None:
                raise RuntimeError(f"ComfyUI restart exited with code {_COMFY_PROCESS.returncode}.")
            time.sleep(1)
        raise RuntimeError(f"ComfyUI did not become ready within {timeout} seconds.")


def _gpu_info() -> tuple[str, tuple[int, int] | None]:
    try:
        import torch

        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0), tuple(torch.cuda.get_device_capability(0))
    except Exception:
        pass
    return "unknown", None


def _gpu_total_vram_gb() -> float | None:
    configured_mb = os.environ.get("H3_GPU_MEMORY_MB")
    if configured_mb:
        try:
            return float(configured_mb) / 1024
        except ValueError:
            pass
    try:
        import torch

        if torch.cuda.is_available():
            return float(torch.cuda.get_device_properties(0).total_memory) / (1024**3)
    except Exception:
        pass
    return None


def _low_vram_worker(total_vram_gb: float | None = None) -> bool:
    mode = os.environ.get("H3_LOW_VRAM_MODE", "auto").strip().lower()
    if mode in {"1", "true", "yes", "on", "force"}:
        return True
    if mode in {"0", "false", "no", "off", "disabled"}:
        return False
    if mode != "auto":
        raise RuntimeError("H3_LOW_VRAM_MODE must be auto, on, or off")
    memory = _gpu_total_vram_gb() if total_vram_gb is None else total_vram_gb
    return memory is not None and memory <= LOW_VRAM_THRESHOLD_GB


def _comfy_launch_args() -> list[str]:
    args = shlex.split(os.environ.get("COMFY_ARGS", ""))
    # Async allocator crashed in free_impl while releasing H3 cache tensors.
    # Keep cache/Sage acceleration, but use PyTorch's native allocator by default.
    allocator = [] if any(x in args for x in ("--cuda-malloc", "--disable-cuda-malloc")) else ["--disable-cuda-malloc"]
    if not _low_vram_worker():
        return [*allocator, *args]
    automatic = [
        "--reserve-vram",
        os.environ.get("H3_LOW_VRAM_RESERVE_GB", "1"),
        "--vram-headroom",
        os.environ.get("H3_LOW_VRAM_HEADROOM_GB", "1"),
        "--disable-smart-memory",
        "--cache-none",
    ]
    return [*automatic, *allocator, *args]


def _check_comfy_process() -> None:
    if _COMFY_PROCESS is not None:
        code = _COMFY_PROCESS.poll()
        if code is not None:
            raise RuntimeError(f"ComfyUI process exited with code {code}")
    else:
        # Initial ComfyUI is launched by start.sh, before the handler exec.
        pid = os.environ.get("H3_COMFY_PID")
        if pid and sys.platform == "linux":
            try:
                stat = Path(f"/proc/{int(pid)}/stat").read_text()
            except (FileNotFoundError, ProcessLookupError):
                raise RuntimeError("ComfyUI process exited") from None
            if stat.rsplit(")", 1)[1].strip().split()[0] in {"Z", "X"}:
                raise RuntimeError("ComfyUI process exited (zombie)")


def _model_exists(folder: str, name: str) -> bool:
    candidates = [
        COMFY_ROOT / "models" / folder / name,
        Path("/runpod-volume/models") / folder / name,
    ]
    return any(path.is_file() for path in candidates)


def _effective_beta5_model(requested: str, payload: dict[str, Any], total_vram_gb: float | None) -> str:
    """Opt-in migration for retained requests that named the full beta5 weights."""
    full = '10Eros_Max_h3_TURBO-hybrid_beta5.safetensors'
    quantized = '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors'
    if (requested != full or not _low_vram_worker(total_vram_gb)
            or not _payload_bool(os.environ.get('H3_PREFER_BETA5_INT8'), default=False)
            or _payload_bool(payload.get('use_original_model'), default=False)):
        return requested
    if not _model_exists('diffusion_models', quantized):
        raise InputError('Verified beta5 INT8 model must be installed before enabling H3_PREFER_BETA5_INT8')
    return quantized


def _select_encoder(capability: tuple[int, int] | None, requested: str = '') -> str:
    forced = os.environ.get("TEXT_ENCODER_FILE")
    if forced:
        return forced
    # Standard names historically came from the console's saved default, not
    # an intentional GPU pin. Resolve either member of that pair per worker.
    if requested and requested.lower() != 'auto' and requested not in {BLACKWELL_ENCODER, UNIVERSAL_ENCODER}:
        return requested
    is_blackwell = bool(capability and capability[0] >= 10)
    if is_blackwell and _model_exists("text_encoders", BLACKWELL_ENCODER):
        return BLACKWELL_ENCODER
    if _model_exists("text_encoders", UNIVERSAL_ENCODER):
        return UNIVERSAL_ENCODER
    if _model_exists("text_encoders", BLACKWELL_ENCODER):
        raise RuntimeError(
            "Only the Blackwell NVFP4 text encoder is installed, but this GPU is not "
            "Blackwell. Populate the volume with MODEL_PROFILE=dual or universal."
        )
    raise RuntimeError("No MiniMax H3 text encoder is installed.")


def _sage_available() -> bool:
    try:
        import sageattention  # noqa: F401
        from sageattention import _fused, _qattn_sm89  # noqa: F401

        return True
    except Exception:
        return False


def _attention_mode(requested: str, capability: tuple[int, int] | None) -> str:
    configured = (requested or os.environ.get("ATTENTION_MODE", "auto")).lower()
    if configured not in {"auto", "spark-attn", "sage", "native", "sla", "sol-attn", "vsa"}:
        raise InputError("attention must be auto, spark-attn, sage, native, sla, sol-attn, or vsa")
    if configured in {"sage", "spark-attn"}:
        if capability not in SAGE_CAPABILITIES:
            raise RuntimeError(f"SageAttention is not compiled for CUDA capability {capability}.")
        if not _sage_available():
            raise RuntimeError("SageAttention was requested but is not importable.")
        return configured
    if configured in {"native", "sla", "sol-attn", "vsa"}:
        return configured
    if capability in SAGE_CAPABILITIES and _sage_available() and _sparse_available():
        return "spark-attn"
    return "native"


def _sparse_available():
    try:
        import torch
        import comfy_kitchen
        return torch.cuda.is_available() and comfy_kitchen.sol_attn_is_available(torch.device('cuda:0'))
    except Exception:
        return False


def _normalize_lora_name(name: str) -> str:
    normalized = name.replace("\\", "/").strip("/")
    if not normalized or ".." in Path(normalized).parts or Path(normalized).is_absolute():
        raise InputError(f"Invalid LoRA name: {name!r}")
    return normalized


def _payload_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    raise InputError(f"Invalid boolean value: {value!r}")


def _model_name(payload: dict[str, Any], key: str, folder: str, fallback: str, *, validate_exists: bool = True) -> str:
    name = str(payload.get(key) or fallback).replace("\\", "/").strip("/")
    if not name or ".." in Path(name).parts or Path(name).is_absolute():
        raise InputError(f"Invalid {key} model name: {name!r}")
    if validate_exists and not _model_exists(folder, name):
        raise InputError(f"{key} model is not installed in models/{folder}: {name}")
    return name


def _lora_strength(value: Any) -> float:
    try:
        strength = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise InputError("LoRA strength must be a finite number") from exc
    if not math.isfinite(strength):
        raise InputError("LoRA strength must be a finite number")
    return strength


def _strength_input(workflow, loader_id, strength, widget_limit):
    # ComfyUI limits literal widget values. A linked FLOAT carries the full
    # numeric strength. Only serialize an already validated float as a constant.
    if abs(strength) <= widget_limit:
        return strength
    node_id = f"strength_{loader_id}"
    workflow[node_id] = {"class_type": "ComfyMathExpression", "inputs": {"expression": repr(strength)}}
    return [node_id, 0]


def _apply_loras(
    workflow: dict[str, Any],
    loras: list[dict[str, Any]],
    model: list[Any] | None = None,
) -> list[Any]:
    previous: list[Any] = model or ["127", 0]
    for index, item in enumerate(loras):
        if not isinstance(item, dict) or "name" not in item:
            raise InputError("Each LoRA must contain name and may contain strength.")
        name = _normalize_lora_name(str(item["name"]))
        strength = _lora_strength(item.get("strength", 1.0))
        node_id = str(9100 + index)
        workflow[node_id] = {
            "inputs": {"model": previous, "lora_name": name, "strength_model": _strength_input(workflow, node_id, strength, 100)},
            "class_type": "LoraLoaderModelOnly",
            "_meta": {"title": f"API LoRA {index + 1}"},
        }
        previous = [node_id, 0]
    return previous


def _apply_power_loras(workflow: dict[str, Any], payload: dict[str, Any], model: list[Any]) -> list[Any]:
    """Apply the PowerLoraStack node once for every H3 workflow variant."""
    rows = payload.get("power_loras") or []
    if not isinstance(rows, list):
        raise InputError("power_loras must be a list")
    if not rows:
        return model
    quantized = str(payload.get("power_lora_quantized") or "auto")
    adaln = str(payload.get("power_lora_adaln") or "auto")
    if quantized not in {"auto", "branch", "merge"} or adaln not in {"auto", "strip", "off"}:
        raise InputError("Invalid Power LoRA stack options")
    entries = []
    for item in rows:
        if not isinstance(item, dict) or "name" not in item:
            raise InputError("Each Power LoRA needs a name and strength")
        name = _normalize_lora_name(str(item["name"]))
        strength = _lora_strength(item.get("strength", 1.0))
        if not _model_exists("loras", name):
            raise InputError(f"Power LoRA is not installed in models/loras: {name}")
        entries.append({"name": name, "strength": strength})
    if _payload_bool(payload.get("power_lora_balance")):
        try:
            response = requests.post(COMFY_URL + "/h3_power_lora_stack/balance",
                                     json={"loras": [entry["name"] for entry in entries]}, timeout=180)
            response.raise_for_status()
            results = response.json()["results"]
        except Exception as exc:
            raise InputError(f"Power LoRA balance measurement failed: {exc}") from exc
        for entry in entries:
            measured = results.get(entry["name"])
            if not measured or measured.get("note") in {"not found", "unreadable", "no measurable layers"}:
                raise InputError(f"Cannot balance Power LoRA {entry['name']}: {measured}")
            factor = float(measured.get("factor", 1.0))
            if not math.isfinite(factor) or not 0 < factor <= 1:
                raise InputError(f"Invalid balance factor for {entry['name']}")
            entry["strength"] *= factor
    inputs: dict[str, Any] = {"model": model, "quantized_layers": quantized, "adaln_port": adaln}
    for index, entry in enumerate(entries, 1):
        inputs[f"lora_{index}"] = {"on": True, "lora": entry["name"], "strength": entry["strength"]}
    workflow["9171"] = {"class_type": "H3PowerLoraStack", "inputs": inputs,
                         "_meta": {"title": "API H3 Power LoRA Stack"}}
    return ["9171", 0]


def _apply_refmods(workflow: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Append saved RefMods to every sampling pass's conditioning."""
    rows = payload.get("refmods") or []
    if not isinstance(rows, list) or len(rows) > 8:
        raise InputError("refmods must be an array of at most eight items")
    active: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict) or "name" not in item:
            raise InputError("Each RefMod needs a name")
        if item.get("enabled") is False:
            continue
        name = _normalize_lora_name(str(item["name"]))
        if not name.lower().endswith(".safetensors"):
            raise InputError("RefMods must use .safetensors files")
        try:
            strength = float(item.get("strength", 1))
            raw_copies = item.get("copies", 1)
            copies = int(raw_copies)
            if str(raw_copies) not in {str(copies), f"{copies}.0"}:
                raise ValueError("copies must be a whole number")
        except (TypeError, ValueError, OverflowError) as exc:
            raise InputError("Invalid RefMod strength or copies") from exc
        components = str(item.get("components") or "All")
        if not math.isfinite(strength) or not 0 <= strength <= 1:
            raise InputError("RefMod strength must be between 0 and 1")
        if not 1 <= copies <= 10 or components not in {"All", "Visual", "Audio"}:
            raise InputError("Invalid RefMod copies or components")
        if strength == 0:
            continue
        if not _model_exists("refmods", name):
            raise InputError(f"RefMod is not installed in models/refmods: {name}")
        active.append({"name": name, "strength": strength, "copies": copies,
                       "components": components})
    if not active:
        return []  # No loader or apply node: the original conditioning is unchanged.
    inputs: dict[str, Any] = {"show_info": False, "max_total_tokens": 0}
    for index in range(1, 9):
        row = active[index - 1] if index <= len(active) else None
        inputs.update({f"mod_{index}": row["name"][:-12] if row else "(none)",
                       f"strength_{index}": row["strength"] if row else 1.0,
                       f"copies_{index}": row["copies"] if row else 1})
        if row:
            inputs.update({f"components_{index}": row["components"],
                           f"visual_strength_{index}": 1.0,
                           f"audio_strength_{index}": 1.0})
    workflow["9700"] = {"class_type": "MiniMaxH3RefModsLoader", "inputs": inputs,
                        "_meta": {"title": "API H3 RefMods"}}
    applied: dict[tuple[str, int], list[Any]] = {}

    def append(source: list[Any]) -> list[Any]:
        key = (str(source[0]), int(source[1]))
        if key in applied:
            return applied[key]
        source_node = workflow[key[0]]
        if source_node["class_type"] == "MiniMaxH3AddGuide":
            source_node["inputs"]["positive"] = append(source_node["inputs"]["positive"])
            return source
        if source_node["class_type"] == "ComfySwitchNode":
            for branch in ("on_false", "on_true"):
                source_node["inputs"][branch] = append(source_node["inputs"][branch])
            return source
        node_id = str(9701 + len(applied))
        workflow[node_id] = {"class_type": "MiniMaxH3RefModApply", "inputs": {
            "conditioning": source, "mods": ["9700", 0], "override": False,
            "retention": 1.0, "curve_direction": "constant", "scramble_seed": -1,
            "curve_shape": "linear", "curve_value": 1.0, "graph_preset": "(none)",
            "scramble_mode": "shuffle", "scramble_keep": 1, "max_total_tokens": 0,
            "save_preset_as": ""}, "_meta": {"title": "API H3 RefMods before sampler"}}
        applied[key] = [node_id, 0]
        return applied[key]

    for node in list(workflow.values()):
        if node["class_type"] == "BasicGuider":
            node["inputs"]["conditioning"] = append(node["inputs"]["conditioning"])
    return active


def _patch_common(workflow: dict[str, Any], spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    gpu_name, capability = _gpu_info()
    total_vram_gb = _gpu_total_vram_gb()
    workflow["138"]["inputs"]["value"] = str(payload.get("prompt", "")).strip()
    if not workflow["138"]["inputs"]["value"]:
        raise InputError("prompt is required")

    duration = float(payload.get("duration", 15.0))
    megapixels = float(payload.get("megapixels", 0.6))
    steps = int(payload.get("steps", 6))
    if not math.isfinite(duration) or duration < 1:
        raise InputError("duration must be a finite number of at least 1 second")
    if not 0.2 <= megapixels <= 2.0:
        raise InputError("megapixels must be between 0.2 and 2.0")
    turbo_enabled = _payload_bool(payload.get("turbo_enabled"), default=True)
    sampler = str(payload.get("sampler") or ("h3_turbo" if turbo_enabled else "res_multistep")).lower()
    scheduler = str(payload.get("scheduler") or ("simple" if turbo_enabled else "beta")).lower()
    if sampler not in SAMPLERS:
        raise InputError(f"Unsupported sampler: {sampler}")
    if scheduler not in SCHEDULERS:
        raise InputError(f"Unsupported scheduler: {scheduler}")
    if sampler == "h3_turbo" and not turbo_enabled:
        raise InputError("The dedicated H3 Turbo sampler requires turbo_enabled=true")
    if steps < 1 or isinstance(payload.get("steps"), bool) or float(payload.get("steps", 6)) != steps:
        raise InputError("steps must be a positive whole number")

    workflow["132"]["inputs"]["value"] = duration
    workflow["115"]["inputs"]["megapixels"] = megapixels
    workflow["115"]["inputs"]["aspect_ratio"] = str(payload.get("aspect_ratio", "16:9 (Widescreen)"))
    workflow["124"]["inputs"]["steps"] = steps
    raw_seed = payload.get("seed")
    seed = -1 if raw_seed is None or str(raw_seed).strip() == "" else int(raw_seed)
    if seed < 0:
        seed = secrets.randbelow(2**53)
    workflow["129"]["inputs"]["noise_seed"] = seed
    default_model = workflow["127"]["inputs"]["unet_name"]
    default_video_vae = workflow["119"]["inputs"]["vae_name"]
    default_audio_vae = workflow["120"]["inputs"]["vae_name"]
    selected_encoder = _select_encoder(capability, str(payload.get("clip") or "").strip())
    requested_model = _model_name(payload, "model", "diffusion_models", default_model, validate_exists=False)
    effective_model = _effective_beta5_model(requested_model, payload, total_vram_gb)
    workflow["127"]["inputs"]["unet_name"] = _model_name({"model": effective_model}, "model", "diffusion_models", default_model)
    selected_decoder = str(payload.get('video_decoder') or 'sol_int8')
    selected_video_vae = (SOL_VAES[selected_decoder] if selected_decoder in SOL_VAES
                          else str(payload.get('video_vae') or default_video_vae))
    workflow["119"]["inputs"]["vae_name"] = _model_name(
        {'video_vae': selected_video_vae}, "video_vae", "vae", default_video_vae)
    workflow["120"]["inputs"]["vae_name"] = _model_name(payload, "audio_vae", "vae", default_audio_vae)
    workflow["128"]["inputs"]["clip_name"] = _model_name({"clip": selected_encoder}, "clip", "text_encoders", selected_encoder)

    low_vram = _low_vram_worker(total_vram_gb)
    model: list[Any] = ["127", 0]
    low_vram_profile: str | None = None
    low_vram_prefetch: str | None = None
    if low_vram:
        int8_beta5 = workflow["127"]["inputs"]["unet_name"] == '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors'
        low_vram_profile = os.environ.get("H3_LOW_VRAM_PROFILE", "balanced" if int8_beta5 else "minimum_vram")
        if low_vram_profile not in {"balanced", "low_vram", "minimum_vram", "maximum_speed"}:
            raise RuntimeError("H3_LOW_VRAM_PROFILE must be balanced, low_vram, minimum_vram, or maximum_speed")
        low_vram_prefetch = os.environ.get("H3_LOW_VRAM_PREFETCH", "keep" if int8_beta5 else "disable")
        if low_vram_prefetch not in {"keep", "disable"}:
            raise RuntimeError("H3_LOW_VRAM_PREFETCH must be keep or disable")
        workflow["9140"] = {
            "inputs": {
                "model": model,
                "enabled": True,
                "memory_profile": low_vram_profile,
                "custom_chunk_tokens": 8192,
                "block_prefetch": low_vram_prefetch,
                "verbose": True,
            },
            "class_type": "MiniMaxH3LowVRAM",
            "_meta": {"title": f"API H3 low VRAM: {low_vram_profile}"},
        }
        model = ["9140", 0]

    model = _apply_loras(workflow, list(payload.get("loras", [])), model)
    model = _apply_power_loras(workflow, payload, model)
    turbo_family = "none"
    if turbo_enabled:
        turbo_name = _normalize_lora_name(str(payload.get("turbo_lora") or "H3/minimax_h3_turbo_v4_step600_ema.safetensors"))
        turbo_strength = _lora_strength(payload.get("turbo_strength", 1.0))
        if not _model_exists("loras", turbo_name):
            raise InputError(f"Turbo LoRA is not installed in models/loras: {turbo_name}")
        lightx = "_comfyui_" in turbo_name.lower() and "minimax_h3_" in turbo_name.lower()
        turbo_family = str(payload.get("turbo_family") or "auto").lower()
        if turbo_family == "auto":
            turbo_family = "lightx2v" if lightx else "larry"
        if turbo_family not in {"larry", "lightx2v"}:
            raise InputError("turbo_family must be auto, larry or lightx2v")
        if lightx and turbo_family == "larry":
            raise InputError("The selected LightX2V LoRA requires the LightX2V loader")
        if turbo_family == "lightx2v":
            is_ref = spec["conditioning"] == "136"
            if ("_fl2v_" in turbo_name and is_ref) or ("_ref2v_" in turbo_name and not is_ref):
                raise InputError("LightX2V LoRA does not match the current FL2V/Ref2V task")
            if sampler == "h3_turbo":
                raise InputError("Choose Euler or another regular sampler for the LightX2V LoRA")
            workflow["152"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": model, "lora_name": turbo_name, "strength_model": _strength_input(workflow, "152", turbo_strength, 100)}}
            workflow["9162"] = {"class_type": "MiniMaxH3SigmaShift", "inputs": {
                "model": ["152", 0], "shift_video": 12.0 if is_ref or "_768p_" not in turbo_name else 6.0, "shift_audio": 3.0}}
            model = ["9162", 0]
        else:
            workflow["152"]["inputs"].update(model=model, lora_name=turbo_name, strength=_strength_input(workflow, "152", turbo_strength, 10))
            model = ["152", 0]
    else:
        workflow.pop("152", None)

    if sampler == "h3_turbo":
        workflow["125"]["inputs"]["sampler"] = ["154", 0]
    else:
        workflow["9150"] = {
            "inputs": {"sampler_name": sampler},
            "class_type": "KSamplerSelect",
            "_meta": {"title": f"API sampler: {sampler}"},
        }
        workflow["125"]["inputs"]["sampler"] = ["9150", 0]
        workflow.pop("154", None)
    workflow["124"]["inputs"]["scheduler"] = scheduler

    if "shift_video" in payload or "shift_audio" in payload:
        video_shift = float(payload.get("shift_video", 12.0))
        audio_shift = float(payload.get("shift_audio", 3.0))
        if not (0.01 <= video_shift <= 100 and 0.01 <= audio_shift <= 100):
            raise InputError("H3 flow shifts must be between 0.01 and 100")
        workflow["9161"] = {"class_type": "MiniMaxH3SigmaShift", "inputs": {
            "model": model, "shift_video": video_shift, "shift_audio": audio_shift}}
        model = ["9161", 0]

    if _payload_bool(payload.get('pdd_enabled')):
        if str(payload.get('acceleration_recipe') or '') != 'pdd8':
            raise InputError('Use the PDD recipe with the full original head-bank checkpoint; trunk-only LoRA loading is unsupported')
        if turbo_enabled or sampler != 'euler' or scheduler != 'simple' or steps != 8:
            raise InputError('PDD requires 8-step Euler/simple and separate Turbo disabled')

    requested = str(payload.get("attention") or os.environ.get("ATTENTION_MODE", "auto")).lower()
    pdd = _payload_bool(payload.get("pdd_enabled"))
    if pdd and requested == "spark-attn":
        raise InputError("PDD requires dense attention")
    attention = _attention_mode(requested, capability)
    if pdd and attention in {"sage", "spark-attn"}:
        attention = "sage-dense"
    try:
        validate_attention({**payload, 'attention': attention, 'cache_enabled': False, 'model': effective_model,
                            'turbo_enabled': turbo_enabled, 'sampler': sampler, 'scheduler': scheduler, 'steps': steps},
                           capability, _sparse_available() if attention in {'spark-attn', 'sol-attn', 'sla', 'vsa'} else None)
    except (TypeError, ValueError) as exc:
        raise InputError(str(exc)) from exc
    if attention in {"native", "sla", "sol-attn", "vsa"}:
        workflow.pop("145", None)
    else:
        workflow["145"]["inputs"]["model"] = model
        model = ["145", 0]

    if attention == "sage":
        workflow["9151"] = {"class_type": "MiniMaxH3MemoryEfficientSolAttentionPatch", "inputs": {
            "model": model, "enabled": True, "tau": float(payload.get("sparse_tau", 1.3)),
            "min_tokens": 4096, "strict": False, "thresh_type": "diag",
            "int8_qk": False, "int8_pv": False,
            "sink_conditioning": "exact_kv_and_rows", "dense_blocks": ""},
            "_meta": {"title": "MiniMax H3 Memory Efficient Sol Attention after Sage"}}
        model = ["9151", 0]

    if attention in {"spark-attn", "sla", "sol-attn", "vsa"}:
        if attention == "vsa" and not _payload_bool(payload.get("sparse_trained_weights")):
            raise InputError("VSA requires matching trained model weights; confirm sparse_trained_weights")
        keep = float(payload.get("sparse_keep_percent", 20.0 if attention == "spark-attn" else 10.0))
        tau = float(payload.get("sparse_tau", 1.3))
        start = float(payload.get("sparse_start_percent", 0.0 if attention == "spark-attn" else 0.2))
        end = float(payload.get("sparse_end_percent", 1.0))
        if attention == "spark-attn":
            # Auto ignores stale SLA/Sol settings. Explicit Spark exposes the sampling window.
            if requested == "auto":
                keep, start, end = 20.0, 0.0, 1.0
            tau = 0.0
        if not (0.5 <= keep <= 95 and 0 <= tau <= 4 and 0 <= start <= end <= 1):
            raise InputError("Invalid sparse attention percentage, threshold, or sampling window")
        inputs = {"model": model, "selection": attention, "start_percent": start,
                  "end_percent": end, "dense_blocks": "", "min_tokens": 12288,
                  "extra_tokens": 0 if attention == "spark-attn" else 256, "sink_conditioning": "exact_kv_and_rows", "verbose": True}
        inputs["selection.tau" if attention == "sol-attn" else "selection.keep_percent"] = tau if attention == "sol-attn" else keep
        workflow["9160"] = {"class_type": "BlockSparseAttention", "inputs": inputs}
        model = ["9160", 0]

    # Legacy cache switches are ignored; no generation path uses FirstBlockCache.
    workflow.pop("226", None)
    workflow.pop("210", None)
    workflow["124"]["inputs"]["model"] = model
    workflow["126"]["inputs"]["model"] = model
    if _payload_bool(payload.get('pdd_enabled')):
        # Preserve the dense base chain for independent low-noise refinement.
        pdd_name = _normalize_lora_name(str(payload.get('pdd_lora') or ''))
        if not _model_exists('loras', pdd_name):
            raise InputError('PDD head-bank checkpoint is missing: ' + pdd_name)
        workflow['9170'] = {'class_type': 'H3PDDAcceleration', 'inputs': {
            'model': model, 'pdd_lora_name': pdd_name, 'hybrid_mode': 'Off (matching full model)',
            'strict_schedule': True, 'allow_experimental_shifts': False}}
        workflow['126']['inputs']['model'] = ['9170', 0]
        workflow['125']['inputs']['sigmas'] = ['9170', 1]

    prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(payload.get("filename_prefix", "H3"))).strip("._")
    legacy = "RunPod_Media_Console_H3"
    if prefix.startswith(legacy):
        prefix = "H3" + prefix[len(legacy):]
    workflow[spec["save"]]["inputs"]["filename_prefix"] = f"video/{prefix or 'H3'}"
    return {
        "gpu": gpu_name,
        "gpu_vram_gb": round(total_vram_gb, 2) if total_vram_gb is not None else None,
        "compute_capability": capability,
        "low_vram_profile": low_vram_profile,
        "low_vram_prefetch": low_vram_prefetch,
        "attention": attention,
        "attention_profile": payload.get('attention_profile', 'custom'),
        "text_encoder": workflow["128"]["inputs"]["clip_name"],
        "model": workflow["127"]["inputs"]["unet_name"],
        "requested_model": requested_model,
        "model_substitution": 'beta5_int8_low_vram' if requested_model != workflow["127"]["inputs"]["unet_name"] else None,
        "video_vae": workflow["119"]["inputs"]["vae_name"],
        "audio_vae": workflow["120"]["inputs"]["vae_name"],
        "turbo_enabled": turbo_enabled,
        "turbo_family": turbo_family,
        "steps": steps,
        "sampler": sampler,
        "acceleration_recipe": payload.get('acceleration_recipe', 'custom'),
        "pdd_lora": payload.get('pdd_lora') if payload.get('pdd_enabled') else None,
        "scheduler": scheduler,
        "cache_enabled": False,
        "cache_threshold": None,
        "loras": [
            {"name": _normalize_lora_name(str(item["name"])), "strength": float(item.get("strength", 1.0))}
            for item in list(payload.get("loras", []))
        ],
        "power_loras": list(payload.get("power_loras") or []),
        "power_lora_balance": _payload_bool(payload.get("power_lora_balance")),
        "seed": workflow["129"]["inputs"]["noise_seed"],
    }


def _safe_name(name: str, fallback: str) -> str:
    candidate = Path(name or fallback).name
    if candidate in {"", ".", ".."}:
        candidate = fallback
    return f"{uuid.uuid4().hex[:12]}_{candidate}"


def _validate_remote_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise InputError("Asset URLs must use HTTPS.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443)}
    except socket.gaierror as exc:
        raise InputError(f"Could not resolve asset host: {parsed.hostname}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise InputError("Asset URL resolves to a non-public address.")


def _decode_data(value: str) -> bytes:
    encoded = value.split(",", 1)[1] if value.startswith("data:") and "," in value else value
    try:
        data = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise InputError("Asset data is not valid base64.") from exc
    if len(data) > MAX_ASSET_BYTES:
        raise InputError("Asset exceeds MAX_ASSET_MB.")
    return data


def _materialize_asset(spec: dict[str, Any], fallback_name: str, *, preserve_name: bool = False) -> str:
    if not isinstance(spec, dict):
        raise InputError("Assets must be objects containing data, url, or volume_path.")
    supplied_name = str(spec.get("name", ""))
    if preserve_name:
        if not supplied_name:
            raise InputError("Raw-workflow assets require a name.")
        filename = Path(supplied_name).name
    else:
        filename = _safe_name(supplied_name, fallback_name)
    destination = INPUT_DIR / filename
    if "data" in spec:
        destination.write_bytes(_decode_data(str(spec["data"])))
    elif "volume_path" in spec:
        root = VOLUME_ROOT.resolve()
        source = Path(str(spec["volume_path"])).resolve()
        try:
            source.relative_to(root)
        except ValueError as exc:
            raise InputError(f"Asset volume_path is outside the attached network volume: {root}") from exc
        if not source.is_file():
            raise InputError(f"Asset volume_path does not exist: {source}")
        if source.stat().st_size > MAX_ASSET_BYTES:
            raise InputError("Asset exceeds MAX_ASSET_MB.")
        shutil.copy2(source, destination)
    elif "url" in spec:
        url = str(spec["url"])
        _validate_remote_url(url)
        with requests.get(url, stream=True, timeout=(15, 300), allow_redirects=True) as response:
            response.raise_for_status()
            total = 0
            with destination.open("wb") as handle:
                for chunk in response.iter_content(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_ASSET_BYTES:
                        raise InputError("Asset exceeds MAX_ASSET_MB.")
                    handle.write(chunk)
    else:
        raise InputError("Asset must contain data, url, or volume_path.")
    return filename


def _patch_fl2v(workflow: dict[str, Any], payload: dict[str, Any]) -> None:
    first = payload.get("first_frame")
    if not first:
        raise InputError("first_frame is required for fl2v")
    workflow["139"]["inputs"]["image"] = _materialize_asset(first, "first_frame.png")
    workflow["182"]["inputs"]["first_frame"] = ["139", 0]
    workflow.pop("233", None)
    last = payload.get("last_frame")
    if last:
        workflow["901"] = {
            "inputs": {"image": _materialize_asset(last, "last_frame.png")},
            "class_type": "LoadImage",
            "_meta": {"title": "LAST FRAME"},
        }
        workflow["182"]["inputs"]["last_frame"] = ["901", 0]


def _output_frame_count(payload: dict[str, Any]) -> int:
    raw = max(5, round(float(payload.get("duration", 15)) * 24))
    return raw + (5 - (raw % 17)) % 17


def _patch_r2v(workflow: dict[str, Any], payload: dict[str, Any]) -> None:
    workflow["136"]["inputs"]["ref_image_size"] = "max"
    references = payload.get("references") or []
    videos = payload.get("reference_videos") or []
    audios = payload.get("reference_audios") or ([] if not payload.get("audio") else [payload["audio"]])
    video_audio = payload.get("reference_video_audio") or []
    passthrough_audio = payload.get("passthrough_video_audio") or []
    video_settings = payload.get("reference_video_settings") or []
    if not isinstance(references, list) or len(references) > 9:
        raise InputError("references must contain up to 9 images")
    if not isinstance(videos, list) or len(videos) > 3:
        raise InputError("reference_videos must contain up to 3 videos")
    if not isinstance(audios, list) or len(audios) > 3:
        raise InputError("reference_audios must contain up to 3 audio clips")
    if not isinstance(video_settings, list):
        raise InputError("reference_video_settings must be a list")
    if not isinstance(passthrough_audio, list) or len(passthrough_audio) > len(videos) or sum(map(bool, passthrough_audio)) > 1:
        raise InputError("Choose at most one reference video for original output audio")
    if not references and not videos and not audios:
        raise InputError("r2v requires at least one image, video, or audio reference")
    for index, asset in enumerate(references):
        node_id = str(8000 + index)
        workflow[node_id] = {
            "inputs": {"image": _materialize_asset(asset, f"reference_{index + 1}.png")},
            "class_type": "LoadImage",
            "_meta": {"title": f"REFERENCE {index + 1}"},
        }
        workflow["136"]["inputs"][f"ref_images.ref_image_{index}"] = [node_id, 0]

    output_audio = None
    for index, asset in enumerate(videos):
        load_id = str(8200 + index)
        settings = video_settings[index] if index < len(video_settings) else {}
        if not isinstance(settings, dict):
            raise InputError(f"reference video {index + 1} settings must be an object")
        force_rate = float(settings.get("force_rate", 24))
        skip_first_frames = int(settings.get("skip_first_frames", settings.get("start_frame", 0)))
        select_every_nth = int(settings.get("select_every_nth", 1))
        if not 0 <= force_rate <= 120:
            raise InputError(f"reference video {index + 1} force_rate must be between 0 and 120")
        if skip_first_frames < 0:
            raise InputError(f"reference video {index + 1} skip_first_frames cannot be negative")
        if not 1 <= select_every_nth <= 1000:
            raise InputError(f"reference video {index + 1} select_every_nth must be between 1 and 1000")
        try:
            frame_cap = reference_frame_cap(settings, _output_frame_count(payload))
        except ValueError as exc:
            raise InputError(str(exc)) from exc
        workflow[load_id] = {
            "inputs": {
                "video": _materialize_asset(asset, f"reference_video_{index + 1}.mp4"),
                "force_rate": force_rate,
                "custom_width": 0,
                "custom_height": 0,
                "frame_load_cap": frame_cap,
                "skip_first_frames": skip_first_frames,
                "select_every_nth": select_every_nth,
            },
            "class_type": "VHS_LoadVideo",
            "_meta": {"title": f"REFERENCE VIDEO {index + 1}"},
        }
        workflow["136"]["inputs"][f"ref_videos.ref_video_{index}"] = [load_id, 0]
        as_reference = index >= len(video_audio) or bool(video_audio[index])
        if index < len(passthrough_audio) and bool(passthrough_audio[index]):
            if as_reference:
                raise InputError("Video audio cannot be both a reference and the output track")
            output_audio = [load_id, 2]
        if as_reference:
            workflow["136"]["inputs"][f"ref_video_audios.ref_video_audio_{index}"] = [load_id, 2]

    first_output_audio: list[Any] | None = None
    for index, asset in enumerate(audios):
        load_id = str(8500 + index * 2)
        trim_id = str(8501 + index * 2)
        workflow[load_id] = {
            "inputs": {"audio": _materialize_asset(asset, f"reference_audio_{index + 1}.wav")},
            "class_type": "LoadAudio",
            "_meta": {"title": f"REFERENCE AUDIO {index + 1}"},
        }
        workflow[trim_id] = {
            "inputs": {"start_index": 0.0, "duration": ["132", 0], "audio": [load_id, 0]},
            "class_type": "TrimAudioDuration",
            "_meta": {"title": f"Trim Reference Audio {index + 1}"},
        }
        reference = [trim_id, 0]
        workflow["136"]["inputs"][f"ref_audios.ref_audio_{index}"] = reference
        if first_output_audio is None:
            first_output_audio = reference
    if bool(payload.get("mute_output_audio", False)):
        workflow["130"]["inputs"].pop("audio", None)
    elif output_audio:
        workflow["130"]["inputs"]["audio"] = output_audio
    elif first_output_audio and bool(payload.get("use_reference_audio_as_output", False)):
        workflow["130"]["inputs"]["audio"] = first_output_audio

    edit = payload.get("masked_edit")
    if edit is not None:
        if not isinstance(edit, dict) or not edit.get("source") or not edit.get("mask") or not references:
            raise InputError("masked_edit requires source video, subject mask, and identity images")
        if videos or audios:
            raise InputError("Masked source is the target latent; supply only identity image references")
        width, height = int(edit.get("width", 0)), int(edit.get("height", 0))
        if min(width, height) < 32 or max(width, height) > 4096 or width % 32 or height % 32:
            raise InputError("Masked H3 canvas must be multiples of 32, between 32 and 4096")
        if width * height > 2_000_000:
            raise InputError("Masked H3 canvas exceeds 2 megapixels")
        workflow["136"]["inputs"].update(width=width, height=height)
        for node_id, key in (("8700", "source"), ("8701", "mask")):
            workflow[node_id] = {"class_type": "VHS_LoadVideo", "inputs": {
                "video": _materialize_asset(edit[key], f"samimate_{key}.mkv"),
                "force_rate": 24, "custom_width": 0, "custom_height": 0,
                "frame_load_cap": _output_frame_count(payload), "skip_first_frames": 0,
                "select_every_nth": 1}}
        workflow["8702"] = {"class_type": "SAMimateH3MaskedTarget", "inputs": {
            "target": ["136", 1], "source": ["8700", 0], "mask_frames": ["8701", 0], "vae": ["119", 0]}}
        workflow["125"]["inputs"]["latent_image"] = ["8702", 0]
        workflow["130"]["inputs"].pop("audio", None)


def build_preset(payload: dict[str, Any], variant_builder=None) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = dict(payload)
    if payload.get('task') == 't2v_pdd_20261028':
        payload['task'] = 't2v'
    if payload.get('task') in ('fl2v_pdd_20261028', 'r2v_pdd_20261028'):
        payload['task'] = 'fl2v_20260920' if payload['task'].startswith('fl2v') else 'r2v_20260920'
    try:
        payload = acceleration_recipe(payload)
        payload = apply_attention_profile(payload)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    from h3_workflow_options import workflow_options, variant_defaults, validate_reference_photos
    if variant_builder is None:
        from workflow_variants import apply_variant
        variant_builder = apply_variant
    try:
        options = workflow_options(payload)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    if options['workflow_variant'] != 'legacy':
        payload = dict(payload)
        for field, default in variant_defaults(options).items():
            payload.setdefault(field, default)
        expected = 'fl2v' if options['workflow_variant'].startswith('fflf') else 'r2v'
        if payload.get('task') not in (expected, expected + '_20260920') or payload.get('masked_edit'):
            raise InputError('Workflow selection does not match task')
        payload['task'] = expected
        photos = payload.get('photos', [])
        if expected == 'r2v' and not options['use_multi_image']:
            validate_reference_photos(photos)
        if photos:
            if expected == 'fl2v':
                payload['first_frame'] = next((p for p in photos if p), None) if options['use_multi_image'] else photos[0]
                payload['last_frame'] = photos[1] if len(photos) > 1 else None
            else:
                payload['references'] = [p for p in photos if p]
        payload.update(turbo_enabled=options['turbo_enabled'], turbo_family='larry' if options['use_larry'] else 'lightx2v')
        if options['use_larry'] and options['turbo_enabled']:
            payload['sampler'] = 'h3_turbo'
        elif payload.get('sampler') == 'h3_turbo':
            raise InputError('LightX2V requires a normal sampler')
    task = str(payload.get("task", "")).lower()
    if task == "r2v_masked":
        if not payload.get("masked_edit"):
            raise InputError("r2v_masked requires masked_edit")
        task = "r2v"
    requested_task = task
    if task == "t2v":
        task = "fl2v"
    if task not in TASKS:
        raise InputError("task must be t2v, fl2v or r2v")
    spec = TASKS[task]
    workflow = _load_template(spec["template"])
    metadata = _patch_common(workflow, spec, payload)
    if requested_task == "t2v":
        for key in ("first_frame", "last_frame"):
            workflow["182"]["inputs"].pop(key, None)
        for node in ("139", "233", "902", "903"):
            workflow.pop(node, None)
    elif options['workflow_variant'] != 'legacy' and options.get('use_multi_image'):
        # H3Keyframes owns the selected photo slots. Do not stage copies as
        # first/last frames or Ref2V images before replacing the conditioner.
        if payload.get('reference_videos') or payload.get('reference_audios') or payload.get('audio'):
            raise InputError("Percentage keyframes cannot be combined with video/audio references; disable Use Multi IMG")
    elif task == "fl2v":
        _patch_fl2v(workflow, payload)
    else:
        _patch_r2v(workflow, payload)
    try:
        metadata.update(variant_builder(workflow, payload, _materialize_asset, _model_name))
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    metadata["refmods"] = _apply_refmods(workflow, payload)
    # Use one selected video VAE throughout reference encoding and every decode.
    decoder = options['video_decoder']
    if decoder != 'original':
        workflow['119'].setdefault('_meta', {})['title'] = 'Sol VAE - all video passes'
        metadata['video_vae'] = workflow['119']['inputs']['vae_name']
    else:
        workflow['119'].setdefault('_meta', {})['title'] = 'Original video VAE - all passes'
    metadata.update(options)
    metadata['video_decoder_model'] = workflow['119']['inputs']['vae_name']
    metadata["task"] = requested_task
    # Only generated presets have a known set of output roots. Preserve user
    # supplied API graphs, including custom output classes, verbatim.
    keep = set()
    pending = [k for k, n in workflow.items() if n["class_type"] in {"SaveVideo", "SaveImage"}]
    while pending:
        key = pending.pop()
        if key in keep:
            continue
        keep.add(key)
        for link in workflow[key]["inputs"].values():
            if isinstance(link, list) and len(link) == 2 and isinstance(link[0], str) and isinstance(link[1], int):
                if link[0] not in workflow:
                    raise InputError(f"Missing node {link[0]} referenced by {key}")
                pending.append(link[0])
    return {k: n for k, n in workflow.items() if k in keep}, metadata


def _submit(workflow: dict[str, Any], client_id: str | None = None) -> str:
    request_body = {"prompt": workflow, "client_id": client_id or uuid.uuid4().hex,
                    "extra_data": {"preview_method": "none"}}
    try:
        response = requests.post(f"{COMFY_URL}/prompt", json=request_body, timeout=60)
    except requests.ConnectionError:
        _ensure_comfy_ready()
        response = requests.post(f"{COMFY_URL}/prompt", json=request_body, timeout=60)
    if response.status_code >= 500:
        # A dead ComfyUI event loop can still serve /system_stats. Do not
        # replay the POST, since the queue may already contain the prompt.
        raise ComfySubmissionFailure(f"ComfyUI submission failed: {response.status_code} {response.text[:4000]}")
    if response.status_code >= 400:
        raise RuntimeError(f"ComfyUI rejected the workflow: {response.text[:4000]}")
    body = response.json()
    if "prompt_id" not in body:
        raise RuntimeError(f"ComfyUI did not return a prompt_id: {body}")
    return str(body["prompt_id"])


def _comfy_http_stall(exc: BaseException) -> bool:
    """A connected ComfyUI that does not answer is busy, not dead."""
    timeout_type = getattr(requests, "Timeout", None)
    if timeout_type is not None and isinstance(exc, timeout_type):
        return True
    return type(exc).__name__ in {"Timeout", "ReadTimeout", "ConnectTimeout"}


def _wait_for_history(prompt_id: str, telemetry=None) -> dict[str, Any]:
    deadline = time.monotonic() + JOB_TIMEOUT
    while telemetry is not None or time.monotonic() < deadline:
        _check_comfy_process()
        if telemetry is not None:
            telemetry.check()
        try:
            response = requests.get(f"{COMFY_URL}/history/{prompt_id}", timeout=30)
        except requests.RequestException as exc:
            _check_comfy_process()
            if telemetry is not None:
                telemetry.check()
            if not _comfy_http_stall(exc):
                raise
            print(f"ComfyUI history poll did not answer; sampling may still be running: {type(exc).__name__}", flush=True)
            time.sleep(2)
            continue
        response.raise_for_status()
        body = response.json()
        if prompt_id in body:
            history = body[prompt_id]
            status = history.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI execution failed: {status}")
            return history
        time.sleep(1)
    try:
        requests.post(f"{COMFY_URL}/interrupt", timeout=10)
    except requests.RequestException:
        pass
    raise TimeoutError(f"ComfyUI job exceeded {JOB_TIMEOUT} seconds")


def _find_file_descriptors(value: Any) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    if isinstance(value, dict):
        if isinstance(value.get("filename"), str):
            found.append({
                "filename": value["filename"],
                "subfolder": str(value.get("subfolder", "")),
                "type": str(value.get("type", "output")),
            })
        else:
            for child in value.values():
                found.extend(_find_file_descriptors(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_find_file_descriptors(child))
    return found


def _descriptor_path(item: dict[str, str]) -> Path:
    roots = {"output": OUTPUT_DIR, "input": INPUT_DIR, "temp": COMFY_ROOT / "temp"}
    root = roots.get(item["type"], OUTPUT_DIR).resolve()
    path = (root / item["subfolder"] / Path(item["filename"]).name).resolve()
    if root not in path.parents and path != root:
        raise RuntimeError("ComfyUI returned an unsafe output path.")
    if not path.is_file():
        raise RuntimeError(f"ComfyUI output is missing: {path.name}")
    return path


def _s3_config() -> dict[str, str] | None:
    bucket = os.environ.get("S3_BUCKET") or os.environ.get("BUCKET_NAME")
    if not bucket:
        return None
    return {
        "bucket": bucket,
        "endpoint": os.environ.get("S3_ENDPOINT_URL") or os.environ.get("BUCKET_ENDPOINT_URL", ""),
        "access": os.environ.get("S3_ACCESS_KEY_ID") or os.environ.get("BUCKET_ACCESS_KEY_ID", ""),
        "secret": os.environ.get("S3_SECRET_ACCESS_KEY") or os.environ.get("BUCKET_SECRET_ACCESS_KEY", ""),
        "region": os.environ.get("S3_REGION") or os.environ.get("BUCKET_REGION", "us-east-1"),
        "prefix": os.environ.get("S3_PREFIX", "minimax-h3"),
        "public": os.environ.get("S3_PUBLIC_URL", "").rstrip("/"),
    }


def _upload_s3(path: Path, job_id: str) -> dict[str, Any]:
    import boto3

    config = _s3_config()
    if not config:
        raise RuntimeError("S3 is not configured.")
    kwargs: dict[str, Any] = {"region_name": config["region"]}
    if config["endpoint"]:
        kwargs["endpoint_url"] = config["endpoint"]
    if config["access"]:
        kwargs["aws_access_key_id"] = config["access"]
        kwargs["aws_secret_access_key"] = config["secret"]
    client = boto3.client("s3", **kwargs)
    key = f"{config['prefix'].strip('/')}/{job_id}/{path.name}"
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    client.upload_file(str(path), config["bucket"], key, ExtraArgs={"ContentType": content_type})
    if config["public"]:
        url = f"{config['public']}/{key}"
    else:
        url = client.generate_presigned_url(
            "get_object", Params={"Bucket": config["bucket"], "Key": key}, ExpiresIn=86400
        )
    return {"filename": path.name, "type": "s3_url", "data": url, "size": path.stat().st_size}


def _deliver(path: Path, payload: dict[str, Any], job_id: str, index: int) -> dict[str, Any]:
    upload_urls = payload.get("output_upload_urls") or []
    if not isinstance(upload_urls, list):
        raise InputError("output_upload_urls must be an array")
    if index < len(upload_urls):
        url = str(upload_urls[index])
        _validate_remote_url(url)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with path.open("rb") as handle:
            response = requests.put(url, data=handle, headers={"Content-Type": content_type}, timeout=1800)
        response.raise_for_status()
        return {"filename": path.name, "type": "presigned_upload", "size": path.stat().st_size}
    if _s3_config():
        return _upload_s3(path, job_id)
    if path.stat().st_size <= MAX_BASE64_BYTES and not (payload.get("output_layout") == "flat_outputs" and os.environ.get("OUTPUT_VOLUME_DIR")):
        return {
            "filename": path.name,
            "type": "base64",
            "mime_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
            "data": base64.b64encode(path.read_bytes()).decode("ascii"),
            "size": path.stat().st_size,
        }
    volume_dir = os.environ.get("OUTPUT_VOLUME_DIR")
    if volume_dir:
        flat = payload.get("output_layout") == "flat_outputs"
        target_dir = FLAT_OUTPUT_DIR if flat else Path(volume_dir) / job_id
        target_dir.mkdir(parents=True, exist_ok=True)
        if flat:
            target = copy_flat_output(path, target_dir)
        else:
            target = target_dir / path.name
            shutil.copy2(path, target)
        return {"filename": target.name, "type": "volume_path", "data": str(target), "size": path.stat().st_size}
    raise RuntimeError(
        f"Output {path.name} is too large for base64. Configure S3, OUTPUT_VOLUME_DIR, "
        "or provide output_upload_urls."
    )


def handler(job: dict[str, Any]) -> dict[str, Any]:
    payload = job.get("input")
    if not isinstance(payload, dict):
        return {"error": "input must be an object"}
    monitor = None
    try:
        max_seconds, idle_seconds = runtime_limits(payload)
        monitor = JobTelemetry(job, VOLUME_ROOT, COMFY_URL, max_seconds, idle_seconds)
        monitor.stage('sam3_received' if payload.get('action') == 'sam3_track' else 'worker_received')
        monitor.start_watchdog()
        _ensure_comfy_ready()
        if payload.get('action') == 'sam3_track':
            import tempfile
            label = str(payload.get("subject") or "").strip()
            if not 1 <= len(label) <= 256:
                raise InputError("SAM3 requires a subject of 1 to 256 characters")
            checkpoint = VOLUME_ROOT / "models/sam3/sam3.pt"
            if checkpoint.stat().st_size != 3450062241:
                raise InputError("SAM3 checkpoint size mismatch")
            monitor.stage("sam3_preparing")
            requests.post(COMFY_URL + "/free", json={"unload_models": True, "free_memory": True}, timeout=15).raise_for_status()
            source = INPUT_DIR / _materialize_asset(payload.get("source"), "sam3_source.mp4")
            try:
                with tempfile.TemporaryDirectory() as temp:
                    mask = Path(temp) / "subject_mask.mp4"
                    monitor.stage("sam3_tracking")
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name("sam3_track.py")),
                         str(checkpoint), str(source), str(mask)], input=label, text=True,
                        stderr=subprocess.PIPE, errors="replace", timeout=max_seconds,
                        env=dict(os.environ, PYTHONPATH="/opt/sam3"))
                    if result.returncode:
                        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
                        detail = redact(lines[-1][-600:]) if lines else "No diagnostic output"
                        if "SAM3_NO_MATCH:" in detail or "SAM3 propagation incomplete" in detail:
                            raise InputError(detail)
                        raise RuntimeError(f"SAM3 tracking exited {result.returncode}: {detail}")
                    # A late asynchronous exporting progress packet can replace
                    # the terminal result. Publish only the durable completion.
                    file = _deliver(mask, {}, job["id"], 0)
                    monitor.stage("completed", files=[{"filename": mask.name, "size": file["size"]}])
                    return {"sam3_mask": file, "backend": "sam3_video", "refresh_worker": worker_refresh_due()}
            finally:
                source.unlink(missing_ok=True)
        if payload.get('action') == 'attention_check':
            monitor.stage('attention_address_check')
            checked = requests.post(COMFY_URL + '/h3/attention-check', json={'mode': payload.get('attention_check_mode', 'address')}, timeout=120)
            checked.raise_for_status()
            return {'attention_validation': checked.json()}
        inventory = runtime_inventory(COMFY_URL, VOLUME_ROOT)
        global SAMPLERS, SCHEDULERS
        SAMPLERS = set(inventory['samplers'])
        SCHEDULERS = set(inventory['schedulers'])
        monitor.state['capabilities'] = inventory
        monitor.start()
        if payload.get('action') == 'diagnostics':
            monitor.stage('diagnostics_complete')
            return {'diagnostics': inventory, 'worker_id': monitor.state['worker_id']}
        monitor.stage('preparing_inputs')
        if "workflow" in payload:
            workflow = payload["workflow"]
            if not isinstance(workflow, dict):
                raise InputError("workflow must be an API-format object")
            metadata = {"task": "custom"}
            for index, asset in enumerate(payload.get("assets", [])):
                _materialize_asset(asset, f"asset_{index}", preserve_name=True)
        else:
            workflow, metadata = build_preset(payload)
        # Resolve exactly what the assembled graph will load, including GPU-specific encoder substitution.
        fields = {'unet_name': 'diffusion_models', 'ckpt_name': 'checkpoints',
                  'clip_name': 'text_encoders', 'clip_name1': 'text_encoders',
                  'clip_name2': 'text_encoders', 'vae_name': 'vae', 'lora_name': 'loras'}
        models = [{'category': fields[k], 'name': v} for node in workflow.values()
                  for k, v in node.get('inputs', {}).items() if k in fields and isinstance(v, str)]
        models.extend({'category': 'latent_upscale_models', 'name': node['inputs']['model_name']}
                      for node in workflow.values() if node.get('class_type') == 'LatentUpscaleModelLoader')
        resolved = requests.post(COMFY_URL + '/h3/resolve-models', json={'models': models}, timeout=30)
        if resolved.status_code >= 400:
            raise InputError(resolved.text[:2000])
        monitor.state['models'] = resolved.json()['models']
        monitor.node_names = {str(k): v.get('class_type', str(k)) for k, v in workflow.items()}
        monitor.stage('submitting_to_comfy', metadata=metadata)
        prompt_id = _submit(workflow, monitor.client_id)
        monitor.prompt_id = prompt_id
        monitor.stage('comfy_accepted', prompt_id=prompt_id)
        history = _wait_for_history(prompt_id, monitor)
        monitor.stage('exporting')
        descriptors = _find_file_descriptors(history.get("outputs", {}))
        unique: list[Path] = []
        seen: set[Path] = set()
        for descriptor in descriptors:
            path = _descriptor_path(descriptor)
            if path not in seen:
                seen.add(path)
                unique.append(path)
        if not unique:
            raise RuntimeError("The workflow completed but returned no output files.")
        job_id = str(job.get("id") or prompt_id)
        files = []
        for index, path in enumerate(unique):
            monitor.check()
            files.append(_deliver(path, payload, job_id, index))
        monitor.check()
        monitor.stage('completed', files=[{'filename': f['filename'], 'size': f['size']} for f in files])
        return {"files": files, "metadata": metadata, "prompt_id": prompt_id,
                'refresh_worker': worker_refresh_due()}
    except InputError as exc:
        if monitor:
            monitor.stage('invalid_input', error=str(exc)[:2000])
        return {"error": str(exc), "error_type": "invalid_input"}
    except Exception as exc:
        oom = is_oom(exc) or bool(monitor and monitor.state.get('oom'))
        stalled = _comfy_http_stall(exc)
        if not stalled:
            try:
                requests.post(COMFY_URL + '/interrupt', timeout=5)
            except Exception:
                pass
        # A failed CUDA/Comfy process must not poison the next queued request.
        # A read timeout means Comfy accepted the connection and is busy sampling.
        fatal = bool(monitor and monitor.state.get('fatal_process_error'))
        refresh = fatal or oom or isinstance(exc, (TimeoutError, ComfySubmissionFailure)) or (not stalled and not _comfy_ready())
        if monitor:
            monitor.stage('failed', error=str(exc)[:2000], oom=oom, refresh_worker=refresh)
        return {"error": str(exc), "error_type": 'out_of_memory' if oom else type(exc).__name__,
                'refresh_worker': refresh, 'recovery': 'Worker refresh requested; job was not resubmitted' if refresh else 'Inspect diagnostics before retrying'}
    finally:
        if monitor:
            monitor.close()


if __name__ == "__main__":
    # Covers a warm worker between requests as well as an unresponsive handler.
    lifetime = threading.Timer(WORKER_MAX_SECONDS + 40, os._exit, args=(1,))
    lifetime.daemon = True
    lifetime.start()
    runpod.serverless.start({"handler": handler})
