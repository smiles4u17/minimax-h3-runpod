ARG WORKER_BASE=runpod/comfyui:1.4.7-cuda13.0
ARG SAGEATTENTION_WHEEL_URL=https://huggingface.co/harryming/sageattention-blackwell-wheels/resolve/main/wheels/torch2.10.0-cu130-cp312-blackwell/sageattention-2.2.0-cp312-cp312-linux_x86_64.whl
ARG SAGEATTENTION_WHEEL_SHA256=b6a1c65287a1e7d802c98bf1b7267446823a15dc160b4beed3046d118bc45570
ARG SAGEATTENTION_ADA_WHEEL_URL=https://github.com/Comfy-Org/wheels/releases/download/sageattention-latest/sageattention-2.2.0%2Bcu130torch2.10-cp312-cp312-manylinux_2_34_x86_64.manylinux_2_35_x86_64.whl
ARG SAGEATTENTION_ADA_WHEEL_SHA256=f0f8a1b9ba89719ab69c4481c1c94e959c4950d53f92bf0c96e3652e81544b21

FROM ${WORKER_BASE} AS runtime
ARG SAGEATTENTION_WHEEL_URL
ARG SAGEATTENTION_WHEEL_SHA256
ARG SAGEATTENTION_ADA_WHEEL_URL
ARG SAGEATTENTION_ADA_WHEEL_SHA256
ARG COMFYUI_REF=908b255d84823bcd8449ce149bdd1ef3706a6490
ARG KJNODES_REF=35e5956193769d18a13136cdedb73a36a05c73e6
ARG TURBO_REF=55fee864dd7b2976b1c4ce3c3d5f7968f181409f
ARG VHS_REF=4ee72c065db22c9d96c2427954dc69e7b908444b
ARG H3_LOWVRAM_REF=f34cb9b8311ab1a1df31e9aa3c74bcd851c7bd36
ARG H3_POWER_LORA_REF=016b4b3f9ff1580bc31272dc82f986a7e47af8db
ARG H3_SOL_ATTN_REF=930a4d6e432ff8b8ed5e30ff2f72519b92d69bdf
ARG H3_REFMOD_REF=517e8c419a8584fbf69fceb487bc39d83e6a6ec8

ENV COMFY_ROOT=/comfyui \
    COMFY_URL=http://127.0.0.1:8188 \
    WORKFLOW_DIR=/opt/minimax-h3/workflows \
    ATTENTION_MODE=auto \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_ENABLE_HF_TRANSFER=1

# Update only ComfyUI-owned support libraries; retain the image's Torch/CUDA
# and attention constraints. The pinned core requires these exact versions.
RUN python3.12 - <<'PY'
from pathlib import Path
import re
p = Path('/opt/comfyui-runtime-constraints.txt')
lines = p.read_text().splitlines()
versions = {'comfy-aimdo': '0.6.2', 'comfy-kitchen': '0.2.45'}
lines = [line for line in lines if not any(re.match(r'^' + name + r'\s*[=<>~!]', line) for name in versions)]
p.write_text('\n'.join(lines + [f'{name}=={version}' for name, version in versions.items()]) + '\n')
PY

RUN cp -a /opt/comfyui-baked /comfyui \
    && rm -rf /comfyui/custom_nodes/* \
    && git -C /comfyui fetch --depth 1 origin "${COMFYUI_REF}" \
    && git -C /comfyui checkout --force FETCH_HEAD \
    && python3.12 -m pip install --no-cache-dir \
      --constraint /opt/comfyui-runtime-constraints.txt \
      -r /comfyui/requirements.txt \
      "transformers>=4.50.3,<5" \
      "huggingface-hub[hf_transfer]<1"

RUN set -eux; \
    install_node() { \
      destination="$1"; repository="$2"; revision="$3"; \
      git init "$destination"; \
      git -C "$destination" remote add origin "$repository"; \
      git -C "$destination" fetch --depth 1 origin "$revision"; \
      git -C "$destination" checkout --detach FETCH_HEAD; \
    }; \
    install_node /comfyui/custom_nodes/ComfyUI-KJNodes \
      https://github.com/kijai/ComfyUI-KJNodes.git "$KJNODES_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-MiniMax-H3-Turbo \
      https://github.com/Larryvrh/ComfyUI-MiniMax-H3-Turbo.git "$TURBO_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-VideoHelperSuite \
      https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git "$VHS_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-MiniMaxH3-LowVRAM \
      https://github.com/lericogit/ComfyUI-MiniMaxH3-LowVRAM.git "$H3_LOWVRAM_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-H3-PowerLoraStack \
      https://github.com/cicalooo/ComfyUI-H3-PowerLoraStack.git "$H3_POWER_LORA_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-sol-attn \
      https://github.com/Saganaki22/ComfyUI-sol-attn.git "$H3_SOL_ATTN_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-MiniMaxH3Mod \
      https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod.git "$H3_REFMOD_REF"; \
    install_node /comfyui/custom_nodes/ComfyUI-H3-Multishot \
      https://github.com/jlucasmcrell/ComfyUI-H3-Multishot.git d7d197709fc93c1afb125e3db1dfd4ac0ae28c60; \
    install_node /comfyui/custom_nodes/Nvidia_RTX_Nodes_ComfyUI \
      https://github.com/Comfy-Org/Nvidia_RTX_Nodes_ComfyUI.git 892515e3eb9a4920a131a502a047e47adca9eb0d; \
    printf '%s\n' 'from .h3_keyframes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS' > /comfyui/custom_nodes/ComfyUI-H3-Multishot/__init__.py; \
    printf '%s\n' 'nvidia-vfx==0.1.0.1' > /comfyui/custom_nodes/Nvidia_RTX_Nodes_ComfyUI/requirements.txt; \
    for requirements in /comfyui/custom_nodes/*/requirements.txt; do \
      [ ! -f "$requirements" ] || python3.12 -m pip install --no-cache-dir \
        --constraint /opt/comfyui-runtime-constraints.txt -r "$requirements"; \
    done

# Own layer so a cached node-install cannot skip this. Ubuntu ffmpeg 6.1
# rejects raw audio written to "-" (exit 234, "Error opening output file -").
RUN <<'PY' python3.12
from pathlib import Path
path = Path("/comfyui/custom_nodes/ComfyUI-VideoHelperSuite/videohelpersuite/utils.py")
text = path.read_text()
old = '["-f", "f32le", "-"]'
new = '["-f", "f32le", "pipe:1"]'
if old not in text:
    raise SystemExit("VHS audio extract command was not found")
path.write_text(text.replace(old, new, 1))
print("patched VHS audio extract to pipe:1")
PY

RUN set -eux; \
    wheel=/tmp/sageattention-2.2.0-cp312-cp312-linux_x86_64.whl; \
    wget --tries=5 --timeout=60 -O "$wheel" "$SAGEATTENTION_WHEEL_URL"; \
    echo "$SAGEATTENTION_WHEEL_SHA256  $wheel" | sha256sum -c -; \
    python3.12 -m pip install --no-cache-dir --no-deps "$wheel"; \
    rm -f "$wheel"; \
    python3.12 -c "import importlib.metadata as m, torch, sageattention; assert torch.__version__.startswith('2.10.0+cu130'), torch.__version__; print(torch.__version__, torch.version.cuda, m.version('sageattention'))"

RUN set -eux; \
    wheel=/tmp/sageattention-2.2.0+cu130torch2.10-cp312-cp312-manylinux_2_34_x86_64.manylinux_2_35_x86_64.whl; \
    wget --tries=5 --timeout=60 -O "$wheel" "$SAGEATTENTION_ADA_WHEEL_URL"; \
    echo "$SAGEATTENTION_ADA_WHEEL_SHA256  $wheel" | sha256sum -c -; \
    python3.12 -m pip install --no-cache-dir --no-deps --target /opt/minimax-h3/sage-sm89 "$wheel" \
    && PYTHONPATH=/opt/minimax-h3/sage-sm89 python3.12 -c "import sageattention; from sageattention import _fused, _qattn_sm89; assert sageattention.__file__.startswith('/opt/minimax-h3/sage-sm89/'), sageattention.__file__; print('Ada Sage extensions imported:', sageattention.__file__)" \
    && rm -f "$wheel"

COPY requirements-handler.txt /opt/minimax-h3/requirements-handler.txt
RUN python3.12 -m pip install --no-cache-dir \
      --constraint /opt/comfyui-runtime-constraints.txt \
      -r /opt/minimax-h3/requirements-handler.txt

COPY handler.py telemetry.py output_naming.py workflow_variants.py h3_workflow_options.py h3_attention_profiles.py h3_acceleration.py h3_sampling.json start.sh extra_model_paths.yaml /opt/minimax-h3/
COPY scripts /opt/minimax-h3/scripts
COPY scripts/h3_quant_safety.py /comfyui/custom_nodes/ComfyUI-KJNodes/nodes/h3_quant_safety.py
RUN python3.12 /opt/minimax-h3/scripts/patch_model_eviction.py /comfyui/comfy/model_management.py
RUN python3.12 /opt/minimax-h3/scripts/check_model_eviction.py /comfyui/comfy/model_management.py
RUN python3.12 /opt/minimax-h3/scripts/patch_sage_addresses.py
COPY workflows /opt/minimax-h3/workflows
COPY custom_nodes/samimate_h3 /comfyui/custom_nodes/samimate_h3
COPY custom_nodes/h3_runtime /comfyui/custom_nodes/h3_runtime
COPY custom_nodes/h3_pdd /comfyui/custom_nodes/h3_pdd
RUN chmod +x /opt/minimax-h3/start.sh /opt/minimax-h3/scripts/*.py \
    && cd /comfyui \
    && python3.12 /opt/minimax-h3/scripts/verify_h3_runtime.py \
    && timeout 300 python3.12 main.py --quick-test-for-ci --cpu

ENTRYPOINT ["/opt/minimax-h3/start.sh"]
CMD []

FROM runtime AS runtime-only

FROM runtime AS models
ARG MODEL_PROFILE=blackwell
ENV MODEL_PROFILE=${MODEL_PROFILE}
RUN --mount=type=secret,id=hf_token,required=false \
    export HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    python3.12 /opt/minimax-h3/scripts/download_models.py --asset fl2v
RUN --mount=type=secret,id=hf_token,required=false \
    export HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    python3.12 /opt/minimax-h3/scripts/download_models.py --asset r2v
RUN --mount=type=secret,id=hf_token,required=false \
    export HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    python3.12 /opt/minimax-h3/scripts/download_models.py --asset video-vae --asset audio-vae --asset sol-vae-int8 --asset sol-vae-fp16
RUN --mount=type=secret,id=hf_token,required=false \
    export HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    python3.12 /opt/minimax-h3/scripts/download_models.py --asset turbo
RUN --mount=type=secret,id=hf_token,required=false \
    export HF_TOKEN="$(cat /run/secrets/hf_token 2>/dev/null || true)"; \
    if [ "$MODEL_PROFILE" = "blackwell" ]; then \
      python3.12 /opt/minimax-h3/scripts/download_models.py --asset text-blackwell; \
    elif [ "$MODEL_PROFILE" = "universal" ]; then \
      python3.12 /opt/minimax-h3/scripts/download_models.py --asset text-universal; \
    elif [ "$MODEL_PROFILE" = "dual" ]; then \
      python3.12 /opt/minimax-h3/scripts/download_models.py --asset text-blackwell --asset text-universal; \
    else \
      echo "MODEL_PROFILE must be blackwell, universal, or dual" >&2; exit 2; \
    fi

FROM models AS final

# The RunPod GitHub builder does not expose Docker target selection. Keeping
# this lightweight stage last makes a plain cloud build produce the runtime
# image, while `docker build --target final` still creates the baked image.
FROM runtime-only AS cloud

# SAM3 runs only in a child process. Keep its Python packages off ComfyUI's path.
RUN python3.12 -m pip install --no-cache-dir --target /opt/sam3 --no-deps \
      'setuptools==80.9.0' 'timm==1.0.22' 'ftfy==6.1.1' 'iopath==0.1.10' \
      portalocker wcwidth pycocotools opencv-python-headless \
      'https://github.com/facebookresearch/sam3/archive/2814fa619404a722d03e9a012e083e4f293a4e53.tar.gz' \
    && PYTHONPATH=/opt/sam3 python3.12 -c 'import cv2; from sam3.model_builder import build_sam3_video_predictor'
COPY sam3_track.py /opt/minimax-h3/

# H3 Extend reads the encoded source to match the continuation's opening tone.
ARG LOKKEN_REF=6e9ba890b4ffdd9f378652bd608559c918de8d6e
RUN set -eu; \
    dest=/comfyui/custom_nodes/lokken-videotools; \
    git init "$dest"; \
    git -C "$dest" fetch --depth 1 https://github.com/LordLocksley/ComfyUI-Lokken-VideoTools.git "$LOKKEN_REF"; \
    git -C "$dest" checkout --detach FETCH_HEAD; \
    grep -q '"tone_reference"' "$dest/post_processing.py"; \
    python3.12 -m py_compile "$dest/__init__.py" "$dest/post_processing.py"

# ConcatenateVideo flattens nested video lists before SaveVideo runs.
RUN python3.12 /opt/minimax-h3/scripts/patch_lokken_lifetime.py /comfyui/custom_nodes/lokken-videotools/post_processing.py \
    && python3.12 -m py_compile /comfyui/custom_nodes/lokken-videotools/post_processing.py
