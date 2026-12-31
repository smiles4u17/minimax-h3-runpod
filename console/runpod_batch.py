"""Durable local batch drafts and the documented RunPod runtime batch API."""
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests


class BatchQueue:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def _load(self):
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding='utf-8'))

    def _save(self, rows):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            temp.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    @staticmethod
    def public(row):
        return {k: v for k, v in row.items() if k != 'requests'} | {'requestTotal': len(row['requests'])}

    def list(self):
        with self.lock:
            return [self.public(row) for row in reversed(self._load())]

    def enqueue(self, endpoint, body):
        with self.lock:
            rows = self._load()
            row = next((r for r in reversed(rows) if r['endpoint_id'] == endpoint and r['status'] == 'LOCAL_DRAFT'), None)
            if row is None:
                row = {'id': uuid.uuid4().hex, 'endpoint_id': endpoint, 'status': 'LOCAL_DRAFT',
                       'created_at': datetime.now(timezone.utc).isoformat(), 'requests': []}
                rows.append(row)
            bodies = row['requests'] + [body]
            if len(bodies) > 5000 or len(json.dumps(bodies).encode('utf-8')) > 10 * 1024 * 1024:
                raise ValueError('Draft reached its 5,000-request or 10 MiB limit. Start this batch before adding more requests; use volume delivery for media.')
            row['requests'] = bodies
            self._save(rows)
            return self.public(row)

    @staticmethod
    def remote(method, endpoint, key, suffix, body=None):
        # IDs are validated by the application before entering this module.
        response = requests.request(method, f'https://api.runpod.ai/v2/{endpoint}/batch{suffix}',
                                    headers={'Authorization': 'Bearer ' + key}, json=body, timeout=120)
        response.raise_for_status()
        return response.json() if response.content else {}

    def get(self, identity):
        with self.lock:
            row = next((r for r in self._load() if r['id'] == identity), None)
            if row is None:
                raise ValueError('Unknown local batch')
            return row

    def remember_status(self, identity, status):
        if status not in {'DRAFT', 'FINALIZED', 'COMPLETED', 'FAILED', 'CANCELLED'}:
            return
        with self.lock:
            rows = self._load()
            row = next((r for r in rows if r['id'] == identity), None)
            if row and row['status'] not in {'COMPLETED', 'FAILED', 'CANCELLED'} and row['status'] != status:
                row['status'] = status
                self._save(rows)

    def start(self, identity, key, expected_count=None):
        with self.lock:
            rows = self._load()
            row = next((r for r in rows if r['id'] == identity), None)
            if row is None:
                raise ValueError('Unknown local batch')
            if expected_count is not None and len(row['requests']) != expected_count:
                raise ValueError('Batch changed on another device. Refresh and review its new request count.')
            if row['status'] in {'CANCELLED', 'COMPLETED', 'FAILED'}:
                raise ValueError('Batch already finished')
            if not row.get('remote_id'):
                if row['status'] != 'LOCAL_DRAFT':
                    raise ValueError('Batch submission is unconfirmed. Check Bulk Requests in RunPod before retrying to avoid duplicate charges.')
                row['status'] = 'SUBMIT_UNCONFIRMED'
                self._save(rows)  # A timeout must never cause an automatic duplicate create.
                result = self.remote('POST', row['endpoint_id'], key, '', row['requests'])
                remote_id = result.get('id', '')
                if not remote_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in remote_id):
                    raise ValueError('RunPod returned an invalid batch ID; inspect Bulk Requests before retrying')
                row.update(remote_id=remote_id, status='DRAFT')
                self._save(rows)
            summary = self.remote('GET', row['endpoint_id'], key, '/' + row['remote_id'])
            if summary.get('status') == 'DRAFT':
                self.remote('POST', row['endpoint_id'], key, '/' + row['remote_id'] + '/finalize')
                summary = self.remote('GET', row['endpoint_id'], key, '/' + row['remote_id'])
            row['status'] = summary.get('status', row['status'])
            self._save(rows)
            return self.public(row)

    def cancel(self, identity, key):
        with self.lock:
            rows = self._load()
            row = next((r for r in rows if r['id'] == identity), None)
            if row is None:
                raise ValueError('Unknown local batch')
            if row.get('remote_id'):
                self.remote('POST', row['endpoint_id'], key, '/' + row['remote_id'] + '/cancel')
                summary = self.remote('GET', row['endpoint_id'], key, '/' + row['remote_id'])
                row['status'] = summary.get('status', row['status'])
            elif row['status'] == 'LOCAL_DRAFT':
                row['status'] = 'CANCELLED'
            else:
                raise ValueError('Submission is unconfirmed. Inspect Bulk Requests in RunPod before cancelling.')
            self._save(rows)
            return self.public(row)
