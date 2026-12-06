"""Merge sent-request history with bulk provider status without fetching media."""
import json
from datetime import datetime
from pathlib import Path

def status_only(request):
    payload = request.get('input', request) or {}
    if not isinstance(payload, dict):
        payload = {}
    return any(str(payload.get(field, '')).lower() in {'status', 'health', 'diagnostics', 'ping'}
               for field in ('action', 'task'))


TERMINAL = {'COMPLETED', 'FAILED', 'TIMED_OUT', 'CANCELLED'}


def sent_requests(history, log_directory):
    rows = {}
    for event in history:
        endpoint, job = event.get('endpoint_id'), event.get('job_id')
        if not endpoint or not job:
            continue
        row = rows.setdefault((endpoint, job), {'endpoint_id': endpoint, 'job_id': job,
                                               'status': event.get('status', 'UNKNOWN')})
        if event.get('target') not in ('status', None):
            row.setdefault('target', event['target'])
        if event.get('status') == 'SUBMITTED':
            row['submitted_at'] = event.get('time', '')
            row['seed'] = (event.get('debug') or {}).get('seed')
            row['duration'] = (event.get('debug') or {}).get('duration')
    # Receipts stay small; never open the full request JSON or its inline media.
    for path in sorted(Path(log_directory).glob('*_receipt.json'), reverse=True)[:1000]:
        try:
            receipt = json.loads(path.read_text(encoding='utf-8'))
            job = receipt.get('job') or {}
            if job.get('batch'):
                continue
            endpoint = receipt.get('endpoint_id')
            if not endpoint and job.get('id'):
                matches = [ep for ep, job_id in rows if job_id == job['id']]
                endpoint = matches[0] if len(matches) == 1 else None
            if not endpoint or not job.get('id'):
                continue
            row = rows.setdefault((endpoint, job['id']), {'endpoint_id': endpoint, 'job_id': job['id'],
                                                        'status': job.get('status', 'SUBMITTED')})
            row.setdefault('submitted_at', receipt.get('created_at', ''))
            for name, value in receipt.get('generation', {}).items():
                row.setdefault(name, value)
            # Older receipts lack prompt metadata. Their TXT contains scrubbed JSON,
            # so recover text without loading multi-megabyte inline media requests.
            if not row.get('prompt'):
                text_path = path.with_name(path.name.replace('_receipt.json', '.txt'))
                if text_path.exists() and text_path.stat().st_size < 2_000_000:
                    text = text_path.read_text(encoding='utf-8')
                    payload = json.loads(text.split('\nGeneration request:\n', 1)[1]).get('input', {})
                    for name in ('prompt', 'model', 'steps', 'megapixels'):
                        if name in payload:
                            row.setdefault(name, payload[name])
        except (OSError, ValueError, TypeError, AttributeError, IndexError):
            continue
    generation_ids = {(event.get('endpoint_id'), event.get('job_id')) for event in history if event.get('target') not in ('status', None)}
    status_ids = {(event.get('endpoint_id'), event.get('job_id')) for event in history if event.get('target') == 'status'}
    return {key: row for key, row in rows.items() if (key not in status_ids or key in generation_ids or row.get('task')) and not status_only(row)}


def merge_live_requests(rows, provider, endpoint):
    present = set()
    for request in provider:
        if not isinstance(request, dict):
            continue
        job = request.get('id')
        if not job:
            continue
        if status_only(request):
            rows.pop((endpoint, job), None)
            continue
        present.add(job)
        row = rows.setdefault((endpoint, job), {'endpoint_id': endpoint, 'job_id': job})
        status = request.get('status', 'UNKNOWN')
        output = request.get('output')
        if status == 'COMPLETED' and isinstance(output, dict) and output.get('error'):
            status = 'FAILED'
        if row.get('status') in TERMINAL and status not in TERMINAL:
            status = row['status']
        elif status == 'IN_PROGRESS' and isinstance(request.get('output'), dict) and request['output'].get('stage') == 'completed':
            status = 'FINALIZING'
        row.update(status=status, live=True,
                   worker_id=request.get('workerId'), execution_ms=request.get('executionTime'),
                   queue_ms=request.get('delayTime'))
    for (row_endpoint, job), row in rows.items():
        if row_endpoint == endpoint and job not in present:
            row['live'] = False
            if row.get('status') not in TERMINAL:
                row['status'] = 'UNAVAILABLE'


def sorted_requests(rows):
    def submitted(row):
        try:
            return datetime.fromisoformat(row.get('submitted_at', '')).timestamp()
        except (ValueError, TypeError):
            return 0
    return sorted(rows.values(), key=submitted, reverse=True)
