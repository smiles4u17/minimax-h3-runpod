import asyncio
import json
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

import app
import local_comfy


def config():
    return {'url': 'http://127.0.0.1:8188', 'low_vram': True, 'models': {
        'fl2va_model': 'small_fl2v.safetensors', 'ref2va_model': 'small_ref2v.safetensors',
        'text_encoder': 'small_clip.safetensors', 'video_vae': 'small_video.safetensors',
        'audio_vae': 'audio.safetensors', 'decoder_vae': 'decoder.safetensors',
        'turbo_lora': r'H3\local_turbo.safetensors', 'latent_upscale_model': 'local_upscale.safetensors'}}


def request_data(**extra):
    return {'task': 't2v', 'prompt': 'robot', 'turbo_enabled': False, 'sampler': 'euler',
            'steps': 8, 'duration': 1, 'settings': {'generation_target': 'local', 'local_comfy': config(),
            'runpod_api_key': '', 'h3_endpoint_id': ''}, **extra}


class LocalRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexpected_local_prompt_book_failure_reports_diagnostic(self):
        error = KeyError('missing graph input')
        diagnostic = app.HTTPException(500, 'Local ComfyUI submission failed (KeyError): missing graph input')
        with patch.object(app.prompt_book_h3, 'build_prompt_book_h3_request', side_effect=error), \
             patch.object(app, 'local_submission_error', return_value=diagnostic) as report:
            with self.assertRaises(app.HTTPException) as caught:
                await app.run_prompt_book(request_data())
        self.assertIn('missing graph input', caught.exception.detail)
        report.assert_called_once_with(error)

    async def test_unexpected_local_transport_failure_reports_diagnostic(self):
        error = OSError('input file cannot be opened')
        diagnostic = app.HTTPException(500, 'Local ComfyUI submission failed (OSError): input file cannot be opened')
        with patch.object(app.LOCAL_COMFY, 'submit', side_effect=error), \
             patch.object(app, 'local_submission_error', return_value=diagnostic) as report:
            with self.assertRaises(app.HTTPException) as caught:
                await app.run_h3(request_data())
        self.assertIn('input file cannot be opened', caught.exception.detail)
        report.assert_called_once_with(error)

    async def test_local_submission_overrides_cloud_models_without_cloud_credentials(self):
        data = request_data(fl2va_model='cloud.safetensors')
        with patch.object(app.LOCAL_COMFY, 'submit', return_value={'id': 'local-job'}) as send, \
             patch.object(app, 'submit') as cloud, patch.object(app, 'configured_s3_helper') as s3, \
             patch.object(app, 'record_job_event'):
            result = await app.run_h3(data)
        self.assertEqual(result['endpoint_id'], 'local-comfy')
        payload = send.call_args.args[0]
        self.assertEqual(payload['model'], 'small_fl2v.safetensors')
        self.assertEqual(payload['clip'], 'small_clip.safetensors')
        self.assertEqual(payload['steps'], 8)
        cloud.assert_not_called()
        s3.assert_not_called()

    async def test_preview_local_files_has_no_upload_or_submit(self):
        token = app.H3_PREVIEW.set(True)
        try:
            with patch.object(app.LOCAL_COMFY, 'submit') as send:
                result = await app.run_h3(request_data(task='fl2v', first_frame_path='nonexistent.png'))
        finally:
            app.H3_PREVIEW.reset(token)
        self.assertEqual(result['payload']['first_frame']['preview_delivery'], 'local_comfy')
        send.assert_not_called()

    async def test_local_batch_is_rejected_before_transport(self):
        with self.assertRaises(app.HTTPException) as exc:
            await app.run_h3(request_data(batch_mode=True))
        self.assertIn('Disable RunPod batch', exc.exception.detail)

    async def test_local_lora_subfolder_is_preserved(self):
        with patch.object(app.LOCAL_COMFY, 'submit', return_value={'id': 'local-job'}) as send, patch.object(app, 'record_job_event'):
            await app.run_h3(request_data(loras=[{'name': r'H3\style\test.safetensors', 'strength': .6}, {'name': 'disabled.safetensors', 'enabled': False}]))
        self.assertEqual(send.call_args.args[0]['loras'], [{'name': 'H3/style/test.safetensors', 'strength': .6}])

    def test_local_model_profile_never_falls_back_to_cloud(self):
        cfg = config()
        cfg['models']['text_encoder'] = ''
        with self.assertRaisesRegex(ValueError, 'local text encoder'):
            local_comfy.overrides({'task': 't2v', 'text_encoder': 'cloud'}, cfg)

    def test_local_files_bypass_inline_limit(self):
        self.assertEqual(app.h3_effective_delivery('local_comfy', ['large.mp4']), ('local_comfy', 0))


class LocalTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.client = local_comfy.LocalComfy(Path(self.temp.name) / 'jobs')
        self.job = '00000000-0000-4000-8000-000000000001'
        self.row = {'url': 'http://old-comfy:8188', 'prompt_id': 'prompt-1', 'status': 'IN_QUEUE', 'saved': []}
        self.client._save(self.job, self.row)

    def test_completion_downloads_and_persists_original_server(self):
        history = Mock()
        history.json.return_value = {'prompt-1': {'status': {'completed': True, 'status_str': 'success'}, 'outputs': {'42': {'videos': [{'filename': '../movie.mp4', 'subfolder': 'h3', 'type': 'output'}]}}}}
        media = Mock()
        media.iter_content.return_value = [b'video-data']
        with patch.object(local_comfy, 'request', side_effect=[history, media]) as request:
            result = self.client.status(self.job, Path(self.temp.name) / 'outputs')
        self.assertEqual(result['status'], 'COMPLETED')
        self.assertEqual(Path(result['saved'][0]).read_bytes(), b'video-data')
        self.assertEqual(Path(result['saved'][0]).name, '42_movie.mp4')
        self.assertTrue(all(call.args[0] == 'http://old-comfy:8188' for call in request.call_args_list))
        with patch.object(local_comfy, 'request') as request:
            self.assertEqual(self.client.status(self.job, self.temp.name)['saved'], result['saved'])
            request.assert_not_called()

    def test_failed_render_returns_terminal_error(self):
        response = Mock()
        response.json.return_value = {'prompt-1': {'status': {'status_str': 'error', 'messages': [['execution_error', {'exception_message': 'out of memory'}]]}}}
        with patch.object(local_comfy, 'request', return_value=response):
            result = self.client.status(self.job, self.temp.name)
        self.assertEqual(result['status'], 'FAILED')
        self.assertIn('out of memory', result['error'])

    def test_running_cancel_never_uses_global_interrupt(self):
        response = Mock()
        response.json.return_value = {'queue_running': [[0, 'prompt-1']], 'queue_pending': []}
        with patch.object(local_comfy, 'request', return_value=response) as request:
            with self.assertRaisesRegex(ValueError, 'Stop it in ComfyUI'):
                self.client.cancel(self.job)
        self.assertEqual(request.call_count, 1)

    def test_pending_cancel_deletes_only_own_prompt(self):
        response = Mock()
        response.json.return_value = {'queue_running': [[0, 'other-job']], 'queue_pending': [[1, 'prompt-1']]}
        with patch.object(local_comfy, 'request', return_value=response) as request:
            result = self.client.cancel(self.job)
        self.assertEqual(result['status'], 'CANCELLED')
        self.assertEqual(request.call_args.kwargs['json'], {'delete': ['prompt-1']})

    def test_job_ids_cannot_escape_receipt_directory(self):
        with self.assertRaises(ValueError):
            self.client.status('../settings', self.temp.name)

    def test_upload_is_deduplicated_and_graph_rejection_is_not_retried(self):
        source = Path(self.temp.name) / 'image.png'
        source.write_bytes(b'image')
        def graph(payload, cfg, info, upload):
            self.assertEqual(upload({'local_path': str(source)}), 'local.png')
            self.assertEqual(upload({'local_path': str(source)}), 'local.png')
            return {'1': {'class_type': 'Test', 'inputs': {}}}, {}
        responses = [Mock(), Mock(), Mock()]
        responses[0].json.return_value = {}
        responses[1].json.return_value = {'name': 'local.png'}
        responses[2].json.return_value = {'node_errors': {'1': 'missing model'}}
        with patch.object(local_comfy, 'build_graph', side_effect=graph), patch.object(local_comfy, 'request', side_effect=responses) as request:
            with self.assertRaisesRegex(ValueError, 'rejected workflow'):
                self.client.submit({}, config())
        self.assertEqual([call.args[2] for call in request.call_args_list], ['/object_info', '/upload/image', '/prompt'])



class LocalGraphValidationTests(unittest.TestCase):
    def test_modern_combo_models_appear_in_catalog(self):
        name = 'minimax_h3_latent_upscaler_3d_bf16.safetensors'
        info = {'LatentUpscaleModelLoader': {'input': {'required': {
            'model_name': ['COMBO', {'options': [name], 'multiselect': False}]}}}}
        sol = 'minimax_h3_sol_vae_int8_convrot.safetensors'
        info['VAELoader'] = {'input': {'required': {'vae_name': ['COMBO', {'options': [sol]}]}}}
        response = Mock()
        response.json.return_value = info
        with patch.object(local_comfy, 'request', return_value=response):
            result = local_comfy.catalog(config())
        self.assertIn(name, result['models']['model_name'])
        self.assertIn(sol, result['models']['vae_name'])

    def test_modern_combo_models_are_validated_before_submission(self):
        graph = {'1': {'class_type': 'LatentUpscaleModelLoader', 'inputs': {'model_name': 'missing.safetensors'}}}
        info = {'LatentUpscaleModelLoader': {'input': {'required': {
            'model_name': ['COMBO', {'options': ['installed.safetensors']}]}}}}
        worker = SimpleNamespace(build_preset=lambda *args, **kwargs: (graph, {}))
        with patch.object(local_comfy, 'load_module', side_effect=[worker, SimpleNamespace(apply_variant=None)]):
            with self.assertRaisesRegex(ValueError, 'missing.safetensors'):
                local_comfy.build_graph({}, {'low_vram': False}, info, Mock())

    def test_windows_local_lora_paths_resolve_unique_page_filename(self):
        graph = {'1': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'lora_name': 'style.safetensors'}}}
        info = {'LoraLoaderModelOnly': {'input': {'required': {'lora_name': [[r'H3\styles\style.safetensors']]}}}}
        worker = SimpleNamespace(build_preset=lambda *args, **kwargs: (graph, {}))
        with patch.object(local_comfy, 'load_module', side_effect=[worker, SimpleNamespace(apply_variant=None)]):
            result, _ = local_comfy.build_graph({}, {'low_vram': False}, info, Mock())
        self.assertEqual(result['1']['inputs']['lora_name'], r'H3\styles\style.safetensors')

    def test_ambiguous_local_lora_filename_fails_instead_of_guessing(self):
        graph = {'1': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'lora_name': 'style.safetensors'}}}
        info = {'LoraLoaderModelOnly': {'input': {'required': {'lora_name': [['a/style.safetensors', 'b/style.safetensors']]}}}}
        worker = SimpleNamespace(build_preset=lambda *args, **kwargs: (graph, {}))
        with patch.object(local_comfy, 'load_module', side_effect=[worker, SimpleNamespace(apply_variant=None)]):
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
                local_comfy.build_graph({}, {'low_vram': False}, info, Mock())


if __name__ == '__main__':
    unittest.main()
