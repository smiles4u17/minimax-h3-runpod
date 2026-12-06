import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests
import app
from runpod_batch import BatchQueue


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queue = BatchQueue(self.root / 'batches.json')
        self.body = {'input': {'prompt': 'A robot', 'seed': 123, 'duration': 60},
                     'policy': {'executionTimeout': 5520000}}

    def test_drafts_persist_without_network_and_are_grouped_by_endpoint(self):
        with mock.patch.object(BatchQueue, 'remote') as remote:
            first = self.queue.enqueue('ep', self.body)
            second = self.queue.enqueue('ep', self.body)
            other = self.queue.enqueue('other', self.body)
        remote.assert_not_called()
        self.assertEqual(first['id'], second['id'])
        self.assertNotEqual(first['id'], other['id'])
        restored = BatchQueue(self.queue.path).list()
        self.assertEqual(restored[1]['requestTotal'], 2)
        self.assertNotIn('requests', restored[1])

    def test_start_creates_array_finalizes_and_reads_back(self):
        draft = self.queue.enqueue('ep', self.body)
        with mock.patch.object(self.queue, 'remote', side_effect=[{'id':'remote-batch'},
                {'status':'DRAFT'}, {}, {'status':'FINALIZED'}]) as remote:
            result = self.queue.start(draft['id'], 'secret')
        self.assertEqual(result['status'], 'FINALIZED')
        self.assertEqual(remote.call_args_list[0].args, ('POST','ep','secret','',[self.body]))
        self.assertEqual(remote.call_args_list[-1].args[0], 'GET')
        self.assertNotIn('secret', self.queue.path.read_text())

    def test_uncertain_create_never_retries_and_new_submissions_get_new_draft(self):
        draft = self.queue.enqueue('ep', self.body)
        with mock.patch.object(self.queue, 'remote', side_effect=requests.Timeout()) as remote:
            with self.assertRaises(requests.Timeout):
                self.queue.start(draft['id'], 'key')
            with self.assertRaisesRegex(ValueError, 'unconfirmed'):
                self.queue.start(draft['id'], 'key')
            self.assertEqual(remote.call_count, 1)
        self.assertNotEqual(self.queue.enqueue('ep', self.body)['id'], draft['id'])

    def test_finalize_retry_reuses_remote_batch_after_timeout(self):
        draft = self.queue.enqueue('ep', self.body)
        with mock.patch.object(self.queue, 'remote', side_effect=[{'id':'remote'},
                {'status':'DRAFT'}, requests.Timeout()]):
            with self.assertRaises(requests.Timeout):
                self.queue.start(draft['id'], 'key')
        with mock.patch.object(self.queue, 'remote', return_value={'status':'FINALIZED'}) as remote:
            self.queue.start(draft['id'], 'key')
        self.assertEqual(remote.call_count, 1)
        self.assertEqual(remote.call_args.args[0], 'GET')

    def test_cancel_local_never_contacts_provider(self):
        draft = self.queue.enqueue('ep', self.body)
        with mock.patch.object(self.queue, 'remote') as remote:
            result = self.queue.cancel(draft['id'], 'key')
        remote.assert_not_called()
        self.assertEqual(result['status'], 'CANCELLED')

    def test_provider_cancellation_is_verified_by_read(self):
        draft = self.queue.enqueue('ep', self.body)
        rows = self.queue._load(); rows[0].update(remote_id='remote', status='FINALIZED');self.queue._save(rows)
        with mock.patch.object(self.queue, 'remote', side_effect=[{}, {'status':'CANCELLED'}]) as remote:
            self.assertEqual(self.queue.cancel(draft['id'], 'key')['status'], 'CANCELLED')
        self.assertEqual(remote.call_args.args[0], 'GET')

    def test_real_h3_route_queues_without_standard_submit_and_preserves_timeout(self):
        data = {'task':'t2v', 'prompt':'A robot', 'turbo_enabled':False,
                'steps':8, 'sampler':'euler', 'batch_mode':True, 'max_runtime_seconds':5400,
                'settings':{'runpod_api_key':'key', 'h3_endpoint_id':'test'}}
        with (mock.patch.object(app, 'BATCH_QUEUE', self.queue),
              mock.patch.object(app, 'GENERATION_LOG_DIR', self.root / 'logs'),
              mock.patch.object(app, 'configured_s3_helper', return_value=object()),
              mock.patch.object(app, 'submit') as submit):
            result = asyncio.run(app.run_h3(data))
        submit.assert_not_called()
        self.assertTrue(result['job']['batch'])
        body = self.queue.get(result['batch']['id'])['requests'][0]
        self.assertEqual(body['policy']['executionTimeout'], 5520000)
        self.assertEqual(body['input']['prompt'], 'A robot')
        from job_list import sent_requests
        self.assertEqual(sent_requests([], self.root / 'logs'), {})

    def test_draft_inspection_pages_without_exposing_payloads(self):
        draft = self.queue.enqueue('ep', self.body)
        with (mock.patch.object(app, 'BATCH_QUEUE', self.queue),
              mock.patch.object(app, 'monitor_settings', return_value={'runpod_api_key':'key'})):
            result = app.inspect_batch(draft['id'])
        self.assertEqual(result['requests'][0]['prompt'], 'A robot')
        self.assertNotIn('input', json.dumps(result))

    def test_completed_results_page_and_reuse_existing_output_delivery(self):
        draft = self.queue.enqueue('ep', self.body)
        rows = self.queue._load();rows[0].update(remote_id='remote',status='COMPLETED');self.queue._save(rows)
        pages = [{'requests':[{'id':'req1','status':'COMPLETED','output':{'files':[]}}], 'hasMore':True},
                 {'requests':[{'id':'req2','status':'FAILED'}], 'hasMore':False}]
        with (mock.patch.object(app,'BATCH_QUEUE',self.queue),
              mock.patch.object(app,'monitor_settings',return_value={'runpod_api_key':'key'}),
              mock.patch.object(self.queue,'remote',side_effect=pages) as remote,
              mock.patch.object(app,'save_outputs',return_value=['output.mp4']) as save,
              mock.patch.object(app,'output_preview_items',return_value=[{'path':'output.mp4'}])):
            result = app.download_batch(draft['id'])
        save.assert_called_once()
        self.assertEqual(len(result['saved_items']),1)
        self.assertIn('offset=50',remote.call_args.args[-1])
