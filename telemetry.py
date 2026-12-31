"""Job-scoped ComfyUI events, bounded logs and durable volume diagnostics."""
from __future__ import annotations
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import requests
import websocket


def redact(text):
    text = re.sub(r'https?://[^\s"<>]+', '[URL]', str(text))
    return re.sub(r'(?i)(bearer\s+|(?:token|password|secret|api_key)\s*[=:]\s*)[^\s,;]+', r'\1[redacted]', text)[:1600]


def is_oom(text):
    return any(x in str(text).lower() for x in ('out of memory', 'outofmemory', 'cuda error: memory allocation', 'cublas_status_alloc_failed'))


def fatal_comfy_error(text):
    lowered = str(text).lower()
    if any(x in lowered for x in ('runtimeerror: event loop is closed', 'cuda error: unspecified launch failure', 'fatal python error:', "terminate called after throwing", 'cuda error: invalid argument', 'cuda error: illegal memory access', 'cuda error: device-side assert')):
        return 'ComfyUI fatal CUDA/process error: ' + redact(text)
    return None


class JobTelemetry:
    def __init__(self, job, root, comfy_url, max_seconds=5400, idle_seconds=900):
        self.job = job
        self.root = Path(root)
        self.comfy_url = comfy_url
        self.client_id = os.urandom(16).hex()
        self.prompt_id = None
        self.started = self.last_activity = time.monotonic()
        self.max_seconds, self.idle_seconds = max_seconds, idle_seconds
        self.state = {'schema': 1, 'job_id': str(job.get('id', self.client_id)),
                      'worker_id': os.environ.get('RUNPOD_POD_ID', ''), 'stage': 'accepted',
                      'max_seconds': max_seconds, 'idle_seconds': idle_seconds, 'events': [],
                      'started_at': datetime.now(timezone.utc).isoformat(), 'node_timings': {}}
        self.active_node = None
        self.active_node_started = self.started
        safe_id = re.sub(r'[^A-Za-z0-9_-]', '_', self.state['job_id'])
        self.path = self.root / 'diagnostics' / 'h3' / f'{safe_id}.json'
        self.log_path = Path(os.environ.get('H3_COMFY_LOG', '/tmp/h3-comfy.log'))
        self.log_offset = self.log_path.stat().st_size if self.log_path.exists() else 0
        self.lock = threading.RLock()
        self.publish_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.ws = None
        self.last_publish = 0
        self.last_progress_publish = float('-inf')
        self.last_progress_signature = None
        self.watchdog_thread = None
        self.deadline_error = None
        self.error = None
        self.thread = None
        self.node_names = {}

    def stage(self, name, **fields):
        with self.lock:
            changed = name != self.state.get('stage') or any(self.state.get(k) != v for k, v in fields.items())
            if changed:
                self.last_activity = time.monotonic()
            now = time.monotonic()
            node = str(fields.get('node') or self.state.get('node') or '')
            terminal = name in {'completed', 'failed', 'error', 'invalid_input', 'diagnostics_complete', 'watchdog_expired'}
            if self.active_node and (node != self.active_node or terminal):
                timing = self.state['node_timings'].setdefault(self.active_node, {'seconds': 0, 'calls': 0})
                timing['seconds'] = round(timing['seconds'] + now - self.active_node_started, 3)
                timing['calls'] += 1
                timing['name'] = self.node_names.get(self.active_node, '')
                self.active_node = None
            if node and not terminal and node != self.active_node:
                self.active_node, self.active_node_started = node, now
            if terminal:
                self.state.setdefault('finished_at', datetime.now(timezone.utc).isoformat())
            self.state.update(stage=name, **fields)
            if name != 'sampling':
                self.state.pop('step', None)
                self.state.pop('total_steps', None)
            if changed:
                self.state['events'].append({'time': datetime.now(timezone.utc).isoformat(), 'message': name})
            self.state['events'] = self.state['events'][-40:]
        self.publish(force=changed and name != 'sampling')

    def start(self):
        # Connect before /prompt so that even the first model-loading event is captured.
        parsed = urlparse(self.comfy_url)
        url = ('wss' if parsed.scheme == 'https' else 'ws') + '://' + parsed.netloc + '/ws?clientId=' + self.client_id
        try:
            self.ws = websocket.create_connection(url, timeout=5)
            self.ws.settimeout(1)
            self.state['progress_transport'] = 'comfy_websocket'
        except Exception as exc:
            self.state['progress_transport'] = 'logs_and_history'
            self.state['progress_warning'] = redact(exc)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self.publish(force=True)

    def consume(self, event):
        data = event.get('data') or {}
        if self.prompt_id and data.get('prompt_id') and data['prompt_id'] != self.prompt_id:
            return
        kind = event.get('type')
        if kind == 'executing' and data.get('node') is not None:
            self.stage('executing', node=str(data['node']), node_name=self.node_names.get(str(data['node']), ''))
        elif kind == 'progress' and data.get('max'):
            self.stage('sampling', step=data.get('value', 0), total_steps=data['max'], node=str(data.get('node') or self.state.get('node', '')))
        elif kind == 'execution_error':
            self.error = redact(data.get('exception_type', '') + ': ' + data.get('exception_message', ''))
            self.stage('error', error=self.error, oom=is_oom(self.error))
        elif kind == 'execution_cached':
            self.last_activity = time.monotonic()

    def _read_logs(self):
        try:
            size = self.log_path.stat().st_size
            if size == self.log_offset:
                return
            if size < self.log_offset:
                self.log_offset = 0
            with self.log_path.open('rb') as f:
                f.seek(max(self.log_offset, size - 16384))
                data = f.read(16384)
                self.log_offset = f.tell()
            lines = [redact(x) for x in data.decode('utf-8', 'replace').replace('\r', '\n').splitlines() if x.strip()]
            if lines:
                with self.lock:
                    self.state['logs'] = (self.state.get('logs', []) + lines)[-100:]
                    # HTTP polls and repeating log messages are not execution progress.
                    # When websocket events are unavailable, accept loading and actual steps.
                    if not self.ws and any(re.search(r'\d+%.*\d+/\d+|Requested to load|Model .*prepared|Prompt executed', line) for line in lines):
                        self.last_activity = time.monotonic()
                    if is_oom('\n'.join(lines)):
                        self.error = 'ComfyUI reported an out-of-memory error'
                        self.state.update(oom=True, error=self.error)
                    else:
                        fatal = next((fatal_comfy_error(line) for line in lines if fatal_comfy_error(line)), None)
                        if fatal:
                            self.error = fatal
                            self.state.update(error=fatal, fatal_process_error=True)
        except OSError:
            pass

    def _loop(self):
        while not self.stop_event.is_set():
            if self.ws:
                try:
                    raw = self.ws.recv()
                    if isinstance(raw, str) and raw:
                        self.consume(json.loads(raw))
                except websocket.WebSocketTimeoutException:
                    pass
                except Exception:
                    self.state['progress_transport'] = 'logs_and_history'
                    self.ws.close()
                    self.ws = None
            else:
                self.stop_event.wait(1)
            self._read_logs()
            self.publish()

    def publish(self, force=False):
        if not self.publish_lock.acquire(blocking=False):
            return
        try:
            self._publish(force)
        finally:
            self.publish_lock.release()

    def _publish(self, force=False):
        now = time.monotonic()
        if not force and now - self.last_publish < 15:
            return
        self.last_publish = now
        with self.lock:
            self.state.update(updated_at=datetime.now(timezone.utc).isoformat(),
                              elapsed_seconds=round(now-self.started),
                              inactive_seconds=round(now-self.last_activity))
            snapshot = json.loads(json.dumps(self.state))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps(snapshot), encoding='utf-8')
            temp.replace(self.path)
        except OSError as exc:
            print('H3 diagnostics write failed: ' + redact(exc), flush=True)
        compact = {k: v for k, v in snapshot.items() if k not in ('logs', 'events', 'models', 'capabilities', 'metadata', 'node_timings')}
        signature = tuple(compact.get(k) for k in ('stage', 'node', 'step', 'total_steps', 'error'))
        terminal = compact.get('stage') in ('completed', 'failed', 'error', 'invalid_input', 'diagnostics_complete', 'watchdog_expired')
        if not terminal and now - self.last_progress_publish < 60 and (signature == self.last_progress_signature or now - self.last_progress_publish < 5):
            return
        self.last_progress_publish = now
        self.last_progress_signature = signature
        print('H3_PROGRESS ' + json.dumps(compact), flush=True)
        # SDK progress_update sends IN_PROGRESS asynchronously. A final progress
        # packet can arrive after the real result and overwrite terminal status.
        # Keep terminal snapshots on disk/stdout; let the SDK final result own status.
        if terminal or str(compact.get("stage", "")).startswith("sam3_"):
            return
        # RunPod displays this in its status response and Console job view.
        try:
            import runpod
            runpod.serverless.progress_update(self.job, compact)
        except Exception:
            pass  # Volume snapshot and stdout remain available if the API is unavailable.

    def check(self):
        if self.deadline_error:
            raise TimeoutError(self.deadline_error)
        if self.error:
            raise RuntimeError(self.error)
        now = time.monotonic()
        if now - self.started >= self.max_seconds:
            raise TimeoutError(f'H3 maximum runtime reached ({self.max_seconds}s)')
        if now - self.last_activity >= self.idle_seconds:
            raise TimeoutError(f'ComfyUI produced no progress for {self.idle_seconds}s')

    def start_watchdog(self):
        # Separate from websocket/API I/O: blocked downloads or exports also have a deadline.
        self.watchdog_thread = threading.Thread(target=self._watchdog, daemon=True)
        self.watchdog_thread.start()

    def _watchdog(self):
        while not self.stop_event.wait(5):
            try:
                self.check()
            except TimeoutError as exc:
                self.deadline_error = str(exc)
                self.stage('watchdog_expired', error=str(exc), refresh_worker=True)
                try:
                    requests.post(self.comfy_url + '/interrupt', timeout=5)
                except Exception:
                    pass
                # Give handler cleanup/result reporting a chance; exit even if its I/O is stuck.
                if not self.stop_event.wait(30):
                    os._exit(1)
                return
            except RuntimeError:
                pass  # Handler reports fatal execution errors and requests SDK worker refresh.

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=3)
        if self.ws:
            self.ws.close()
        self._read_logs()
        self.publish(force=True)


def runtime_inventory(comfy_url, volume_root):
    """The custom node reports the actual loader search paths inside ComfyUI."""
    r = requests.get(comfy_url + '/h3/runtime', timeout=20)
    r.raise_for_status()
    result = r.json()
    if not result.get('volume_only') or not result.get('volume_mounted'):
        raise RuntimeError('H3 model paths are not restricted to the mounted network volume')
    return result
