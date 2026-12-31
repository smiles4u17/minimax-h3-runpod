"""Direct ComfyUI transport; reuses the worker's graph builder without starting it."""
from __future__ import annotations
import importlib.util
import json
import sys
import threading
import types
import uuid
from pathlib import Path
from urllib.parse import urlsplit
import requests

MODEL_FIELDS = ('fl2va_model', 'ref2va_model', 'text_encoder', 'video_vae', 'audio_vae',
                'clip_projection', 'turbo_lora', 'latent_upscale_model', 'decoder_vae')
MODEL_INPUTS = {'unet_name', 'clip_name', 'vae_name', 'lora_name', 'model_name', 'upscale_model'}


def base_url(config):
    value = str(config.get('url') or 'http://127.0.0.1:8188').strip().rstrip('/')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Local ComfyUI URL must be an HTTP(S) address without credentials, query, or fragment')
    return value


def request(url, method, route, **kwargs):
    try:
        response = requests.request(method, url + route, timeout=kwargs.pop('timeout', 30), **kwargs)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        detail = getattr(getattr(exc, 'response', None), 'text', '')[:2000]
        raise ValueError(f'Local ComfyUI request failed: {exc}. {detail}') from exc


def model_choices(spec):
    """Accept both legacy enums and ComfyUI's newer COMBO options schema."""
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    if isinstance(spec[0], list):
        return spec[0]
    if spec[0] == 'COMBO' and len(spec) > 1 and isinstance(spec[1], dict):
        options = spec[1].get('options')
        return options if isinstance(options, list) else None
    return None


def catalog(config):
    info = request(base_url(config), 'GET', '/object_info').json()
    models = {}
    for node in info.values():
        for group in ('required', 'optional'):
            for key, spec in node.get('input', {}).get(group, {}).items():
                choices = model_choices(spec)
                if key in MODEL_INPUTS and choices is not None:
                    models.setdefault(key, set()).update(x for x in choices if isinstance(x, str))
    return {'ok': True, 'url': base_url(config), 'models': {k: sorted(v) for k, v in models.items()}, 'node_count': len(info)}


def overrides(data, config):
    data = dict(data)
    local = config.get('models') or {}
    task = str(data.get('task') or '')
    active = 'ref2va_model' if task.startswith('r2v') or str(data.get('workflow_variant', '')).startswith('ref2v') else 'fl2va_model'
    required = (active, 'text_encoder', 'audio_vae')
    if data.get('video_decoder', 'sol_int8') == 'original':
        required += ('video_vae',)
    for key in required:
        if not str(local.get(key) or '').strip():
            raise ValueError(f'Set local {key.replace("_", " ")} in Settings before submitting')
    for key in MODEL_FIELDS:
        # Optional empty local values never fall back to cloud model names.
        data[key] = str(local.get(key) or '').strip()
    if data.get('turbo_enabled', True) and not data['turbo_lora']:
        raise ValueError('Set a local Turbo LoRA in Settings, or disable Turbo on this page')
    from h3_workflow_options import workflow_options
    if workflow_options(data).get('latent_upscale') and not data['latent_upscale_model']:
        raise ValueError('Set a local latent upscaler model in Settings, or disable latent upscale')
    if data.get('video_decoder', 'sol_int8') != 'original' and not data['decoder_vae']:
        raise ValueError('Set a local decoder VAE in Settings, or choose Original video decoder on the page')
    data['generation_target'] = 'local'
    return data


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # The worker graph builder imports RunPod for its server entry point. Local
    # graph construction never starts that entry point or needs the SDK.
    inserted = 'runpod' not in sys.modules and name == '_local_h3_graph'
    if inserted:
        sys.modules['runpod'] = types.SimpleNamespace(serverless=types.SimpleNamespace(start=lambda _: None))
    module_dir = str(path.parent)
    sys.path.insert(0, module_dir)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(module_dir)
        if inserted:
            sys.modules.pop('runpod', None)
    return module


def build_graph(payload, config, info, upload):
    root = Path(__file__).parent / 'endpoint' / 'minimax-h3-runpod'
    if not (root / 'handler.py').is_file():
        root = Path(__file__).parent.parent
    worker = load_module('_local_h3_graph', root / 'handler.py')
    variants = load_module('_local_h3_variants', root / 'workflow_variants.py')
    worker.TEMPLATE_DIR = root / 'workflows'
    worker.COMFY_URL = base_url(config)
    worker._gpu_info = lambda: ('Local ComfyUI', None)
    worker._gpu_total_vram_gb = lambda: None
    worker._low_vram_worker = lambda *args: config.get('low_vram', True) is not False and 'MiniMaxH3LowVRAM' in info
    worker._effective_beta5_model = lambda requested, *args: requested
    worker._select_encoder = lambda capability, requested='': requested
    def local_attention(requested, capability):
        if requested not in ('auto', 'spark-attn'):
            return requested
        selection = info.get('BlockSparseAttention', {}).get('input', {}).get('required', {}).get('selection') or []
        options = selection[1].get('options', []) if len(selection) > 1 else []
        if ('MiniMaxH3MemoryEfficientSageAttentionPatch' in info
                and any(item.get('key') == 'spark-attn' for item in options)):
            return 'spark-attn'
        if requested == 'spark-attn':
            raise ValueError('Spark-Attn requires ComfyUI 0.48+ and the KJNodes H3 Sage patch')
        return 'native'

    worker._attention_mode = local_attention
    worker._sparse_available = lambda: True  # ComfyUI validates its own installed kernels.
    # Exact graph enum checks below validate models, including additional LoRAs.
    worker._model_exists = lambda folder, name: True
    worker._normalize_lora_name = lambda name: name
    worker._materialize_asset = lambda asset, fallback, **kwargs: upload(asset)
    if payload.get('power_loras'):
        choices = model_choices((info.get('LoraLoaderModelOnly') or {}).get('input', {}).get('required', {}).get('lora_name')) or []
        available = {str(choice).replace('\\', '/').rsplit('/', 1)[-1] for choice in choices}
        for item in payload['power_loras']:
            name = str(item.get('name') or '').replace('\\', '/').rsplit('/', 1)[-1]
            if name not in available:
                raise ValueError(f'Local Power LoRA is not installed in ComfyUI: {name}. The RunPod volume does not supply local models.')
    if payload.get('refmods'):
        loader = info.get('MiniMaxH3RefModsLoader') or {}
        if not loader or 'MiniMaxH3RefModApply' not in info:
            raise ValueError('Install ComfyUI-MiniMaxH3Mod in local ComfyUI to use RefMods')
        choices = model_choices(loader.get('input', {}).get('required', {}).get('mod_1')) or []
        available = {str(choice).replace('\\', '/') for choice in choices}
        for item in payload['refmods']:
            if item.get('enabled') is False:
                continue
            name = str(item.get('name') or '').replace('\\', '/')
            if name.lower().endswith('.safetensors'):
                name = name[:-12]
            if name not in available:
                raise ValueError(f'Local RefMod is not installed in ComfyUI: {name}. Uploading to the RunPod volume does not install it locally.')
    graph, metadata = worker.build_preset(payload, variant_builder=variants.apply_variant)
    if config.get('low_vram', True) is not False and 'MiniMaxH3LowVRAM' not in info and 'MiniMaxLowVRAMAttention' in info:
        for node in graph.values():
            for key, value in node.get('inputs', {}).items():
                if value == ['127', 0]:
                    node['inputs'][key] = ['local_low_vram', 0]
        graph['local_low_vram'] = {'class_type': 'MiniMaxLowVRAMAttention', 'inputs': {'model': ['127', 0], 'head_chunks': 4}}
        metadata['local_memory_profile'] = 'chunked_attention'
    local_decoder = (config.get('models') or {}).get('decoder_vae')
    if payload.get('video_decoder', 'sol_int8') != 'original' and local_decoder and '119' in graph:
        graph['119']['inputs']['vae_name'] = local_decoder
        metadata['video_vae'] = local_decoder
        metadata['video_decoder_model'] = local_decoder
    for node in graph.values():
        cls = node['class_type']
        if cls not in info:
            raise ValueError(f'Local ComfyUI is missing node {cls}; install its custom nodes or disable that feature on the page')
        for group in ('required', 'optional'):
            for key, spec in info[cls].get('input', {}).get(group, {}).items():
                value = node.get('inputs', {}).get(key)
                choices = model_choices(spec)
                if key in MODEL_INPUTS and isinstance(value, str) and choices is not None:
                    normalized = value.replace('\\', '/')
                    exact = next((name for name in choices if isinstance(name, str) and name.replace('\\', '/') == normalized), None)
                    if exact is None and key == 'lora_name' and '/' not in normalized:
                        matches = [name for name in choices if isinstance(name, str) and name.replace('\\', '/').rsplit('/', 1)[-1] == normalized]
                        if len(matches) == 1:
                            exact = matches[0]
                    if exact is None:
                        raise ValueError(f'Local model is not installed or its filename is ambiguous: {cls}.{key} = {value}')
                    node['inputs'][key] = exact
    return graph, metadata


class LocalComfy:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = threading.Lock()

    def _path(self, job):
        # UUID only, so a job id can never become a filesystem path.
        return self.directory / (str(uuid.UUID(job)) + '.json')

    def _save(self, job, row):
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self._path(job)
        temp = target.with_suffix('.tmp')
        temp.write_text(json.dumps(row), encoding='utf-8')
        temp.replace(target)

    def _read(self, job):
        try:
            return json.loads(self._path(job).read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError('Unknown local ComfyUI job') from exc

    def submit(self, payload, config):
        url = base_url(config)
        info = request(url, 'GET', '/object_info').json()
        uploaded = {}
        def upload(asset):
            source = asset.get('local_path')
            if not source:
                raise ValueError('Local ComfyUI inputs must be localized files')
            if source not in uploaded:
                with open(source, 'rb') as stream:
                    receipt = request(url, 'POST', '/upload/image', files={'image': (uuid.uuid4().hex + Path(source).suffix, stream)}, data={'type': 'input', 'overwrite': 'false'}, timeout=300).json()
                uploaded[source] = '/'.join(x for x in (receipt.get('subfolder'), receipt['name']) if x)
            return uploaded[source]
        graph, meta = build_graph(payload, config, info, upload)
        # Allocate durable receipt before submitting: polling uses the original URL.
        job = str(uuid.uuid4())
        row = {'url': url, 'prompt_id': None, 'status': 'SUBMITTING', 'metadata': meta, 'saved': []}
        with self.lock:
            self._save(job, row)
        result = request(url, 'POST', '/prompt', json={'prompt': graph, 'client_id': job, 'extra_data': {'preview_method': 'none'}}).json()
        if not result.get('prompt_id') or result.get('node_errors'):
            raise ValueError('Local ComfyUI rejected workflow: ' + json.dumps(result)[:3000])
        row.update(prompt_id=result['prompt_id'], status='IN_QUEUE')
        with self.lock:
            self._save(job, row)
        return {'id': job, 'status': 'IN_QUEUE'}

    def status(self, job, output_dir):
        with self.lock:
            row = self._read(job)
            if row['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
                return row
            if not row.get('prompt_id'):
                raise ValueError('Local submission did not receive a ComfyUI prompt id; inspect ComfyUI before retrying')
            url, prompt = row['url'], row['prompt_id']
            entry = request(url, 'GET', '/history/' + prompt).json().get(prompt)
            if not entry:
                queue = request(url, 'GET', '/queue').json()
                running = any(item[1] == prompt for item in queue.get('queue_running', []))
                pending = any(item[1] == prompt for item in queue.get('queue_pending', []))
                row['status'] = 'IN_PROGRESS' if running else 'IN_QUEUE' if pending else 'FAILED'
                if not running and not pending:
                    row['error'] = 'Prompt no longer exists in ComfyUI queue/history (server restarted or queue cleared)'
            elif entry.get('status', {}).get('status_str') == 'error':
                row.update(status='FAILED', error=json.dumps(entry['status'].get('messages', []))[:4000])
            elif entry.get('status', {}).get('completed'):
                folder = Path(output_dir) / 'local_comfyui' / job
                folder.mkdir(parents=True, exist_ok=True)
                saved = []
                for node_id, output in entry.get('outputs', {}).items():
                    for values in output.values():
                        if not isinstance(values, list):
                            continue
                        for descriptor in values:
                            if not isinstance(descriptor, dict) or not descriptor.get('filename'):
                                continue
                            if descriptor.get('type') not in (None, 'output'):
                                continue
                            path = folder / (str(node_id) + '_' + Path(descriptor['filename'].replace('\\', '/')).name)
                            if str(path) in saved:
                                continue
                            response = request(url, 'GET', '/view', params={k: descriptor[k] for k in ('filename', 'subfolder', 'type') if k in descriptor}, stream=True, timeout=300)
                            temp = path.with_suffix(path.suffix + '.part')
                            try:
                                with temp.open('wb') as stream:
                                    for chunk in response.iter_content(1024 * 1024):
                                        stream.write(chunk)
                                temp.replace(path)
                            finally:
                                response.close()
                            saved.append(str(path))
                row.update(status='COMPLETED' if saved else 'FAILED', saved=saved)
                if not saved:
                    row['error'] = 'ComfyUI completed without downloadable output files'
            self._save(job, row)
            return row

    def cancel(self, job):
        with self.lock:
            row = self._read(job)
            if row['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
                return {'status': row['status'], 'message': 'Job is already terminal'}
            queue = request(row['url'], 'GET', '/queue').json()
            if any(item[1] == row['prompt_id'] for item in queue.get('queue_running', [])):
                raise ValueError('This job is rendering. Stop it in ComfyUI; its interrupt endpoint can also stop other active jobs')
            if not any(item[1] == row['prompt_id'] for item in queue.get('queue_pending', [])):
                return {'status': row['status'], 'message': 'Job already left the queue; refresh its status'}
            request(row['url'], 'POST', '/queue', json={'delete': [row['prompt_id']]})
            row['status'] = 'CANCELLED'
            self._save(job, row)
            return {'status': 'CANCELLED', 'message': 'Removed this job from the local ComfyUI queue'}
