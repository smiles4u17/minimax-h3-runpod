from __future__ import annotations

import base64
import importlib.util
import sys
import tempfile
import types
sys.path.insert(0, str(__import__('pathlib').Path(__file__).parents[1]))
import unittest
from unittest import mock
from pathlib import Path


sys.modules.setdefault("runpod", types.SimpleNamespace(serverless=types.SimpleNamespace(start=lambda _: None)))
sys.modules.setdefault(
    "requests",
    types.SimpleNamespace(
        get=lambda *args, **kwargs: None,
        post=lambda *args, **kwargs: None,
        put=lambda *args, **kwargs: None,
        RequestException=Exception,
    ),
)
SPEC = importlib.util.spec_from_file_location("h3_handler", Path(__file__).parents[1] / "handler.py")
handler = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(handler)


def asset(name: str) -> dict[str, str]:
    return {"name": name, "data": base64.b64encode(b"test-asset").decode("ascii")}


class HistoryPollTests(unittest.TestCase):
    def test_completed_job_retires_worker_before_next_budget_would_be_shortened(self):
        with mock.patch.object(handler.time, 'monotonic', return_value=handler._WORKER_STARTED + 1799):
            self.assertFalse(handler.worker_refresh_due())
        with mock.patch.object(handler.time, 'monotonic', return_value=handler._WORKER_STARTED + 1800):
            self.assertTrue(handler.worker_refresh_due())

    def test_legacy_payload_cannot_bypass_hard_caps(self):
        with mock.patch.object(handler.time, 'monotonic', return_value=handler._WORKER_STARTED):
            self.assertEqual(handler.runtime_limits({'max_runtime_seconds': 86400, 'idle_timeout_seconds': 1800}), (5400, 900))

    def test_job_budget_respects_remaining_worker_lifetime(self):
        with mock.patch.object(handler.time, 'monotonic', return_value=handler._WORKER_STARTED + 7000):
            self.assertEqual(handler.runtime_limits({}), (200, 200))
        with mock.patch.object(handler.time, 'monotonic', return_value=handler._WORKER_STARTED + 7200):
            with self.assertRaisesRegex(TimeoutError, 'lifetime'):
                handler.runtime_limits({})

    def test_dead_process_fails_before_history_poll(self):
        process = mock.Mock()
        process.poll.return_value = -6
        with mock.patch.object(handler, '_COMFY_PROCESS', process), mock.patch.object(handler.requests, 'get') as get:
            with self.assertRaisesRegex(RuntimeError, 'exited with code -6'):
                handler._wait_for_history('pid')
            get.assert_not_called()

    def test_beta5_migration_preserves_other_models_and_explicit_override(self):
        full = '10Eros_Max_h3_TURBO-hybrid_beta5.safetensors'
        quantized = '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors'
        with mock.patch.dict(handler.os.environ, {'H3_PREFER_BETA5_INT8': 'true'}), mock.patch.object(handler, '_model_exists', return_value=True):
            self.assertEqual(handler._effective_beta5_model(full, {}, 32), quantized)
            self.assertEqual(handler._effective_beta5_model(full, {'use_original_model': True}, 32), full)
            self.assertEqual(handler._effective_beta5_model(full, {}, 96), full)
            self.assertEqual(handler._effective_beta5_model('other.safetensors', {}, 32), 'other.safetensors')
        with mock.patch.dict(handler.os.environ, {'H3_PREFER_BETA5_INT8': 'true'}), mock.patch.object(handler, '_model_exists', return_value=False):
            with self.assertRaisesRegex(handler.InputError, 'must be installed'):
                handler._effective_beta5_model(full, {}, 32)


    def test_fatal_telemetry_checked_after_http_timeout(self):
        class ReadTimeout(Exception):
            pass
        telemetry = mock.Mock()
        telemetry.check.side_effect = [None, RuntimeError('ComfyUI fatal CUDA/process error')]
        with mock.patch.object(handler, '_check_comfy_process'), mock.patch.object(handler, 'requests') as req:
            req.get.side_effect = ReadTimeout()
            req.RequestException = ReadTimeout
            req.Timeout = ReadTimeout
            with self.assertRaisesRegex(RuntimeError, 'fatal CUDA'):
                handler._wait_for_history('pid', telemetry)

    def test_history_poll_retries_when_comfy_read_times_out(self):
        class ReadTimeout(Exception):
            pass

        calls = {"n": 0}

        def get(url, timeout=0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ReadTimeout("Read timed out. (read timeout=30)")
            response = mock.Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = {"pid": {"status": {"status_str": "success"}, "outputs": {}}}
            return response

        with mock.patch.object(handler, "requests") as req, mock.patch.object(handler.time, "sleep"):
            req.get = get
            req.RequestException = ReadTimeout
            req.Timeout = ReadTimeout
            history = handler._wait_for_history("pid", telemetry=None)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(history["status"]["status_str"], "success")


class WorkflowTests(unittest.TestCase):
    def test_long_duration_is_not_capped_and_defaults_to_fifteen(self):
        for duration in (15, 30, 60):
            graph, _ = handler.build_preset({'task': 't2v', 'prompt': 'robot', 'duration': duration})
            self.assertEqual(graph['132']['inputs']['value'], duration)
        graph, _ = handler.build_preset({'task': 't2v', 'prompt': 'robot'})
        self.assertEqual(graph['132']['inputs']['value'], 15)
        for duration in (float('inf'), float('nan'), 0):
            with self.assertRaises(handler.InputError):
                handler.build_preset({'task': 't2v', 'prompt': 'robot', 'duration': duration})

    def test_text_only_does_not_materialize_stale_frames(self):
        with mock.patch.object(handler, "_materialize_asset", side_effect=AssertionError("stale media")):
            graph, meta = handler.build_preset({"task": "t2v", "prompt": "A toy robot", "first_frame": asset("stale.png")})
        self.assertEqual(meta["task"], "t2v")
        self.assertNotIn("first_frame", graph["182"]["inputs"])
        self.assertFalse(any(n["class_type"] == "LoadImage" for n in graph.values()))

    def test_sparse_modes_route_sampler_and_scheduler_through_native_patch(self):
        for mode in ("sol-attn", "sla"):
            graph, meta = handler.build_preset({"task": "t2v", "prompt": "robot", "attention": mode,
                "sparse_trained_weights": True, "sparse_keep_percent": 15, "cache_enabled": False})
            self.assertEqual(graph["9160"]["inputs"]["selection"], mode)
            self.assertEqual(graph["124"]["inputs"]["model"], ["9160", 0])
            self.assertEqual(graph["126"]["inputs"]["model"], ["9160", 0])
            self.assertEqual(graph["9160"]["inputs"]["sink_conditioning"], "exact_kv_and_rows")
            self.assertNotIn("145", graph)
            self.assertEqual(meta["attention"], mode)
        for changes in ({"sparse_keep_percent": 0},
                        {"sparse_start_percent": 0.9, "sparse_end_percent": 0.2}):
            with self.assertRaises(handler.InputError):
                handler.build_preset(dict({"task": "t2v", "prompt": "robot", "attention": "sla",
                    "sparse_trained_weights": True}, **changes))

    def test_ref2v_10eros_sla_keeps_model_and_sampler(self):
        with (mock.patch.object(handler, '_materialize_asset', return_value='reference.png'),
              mock.patch.object(handler, '_model_exists', return_value=True)):
            graph, meta = handler.build_preset({'task': 'r2v', 'prompt': 'robot',
                'references': [asset('reference.png')], 'attention': 'sla', 'sparse_trained_weights': False, 'cache_enabled': False,
                'model': '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors',
                'turbo_enabled': False, 'sampler': 'lcm', 'scheduler': 'simple', 'steps': 8})
        self.assertEqual(graph['9160']['inputs']['selection'], 'sla')
        self.assertEqual(meta['attention'], 'sla')
        self.assertTrue(any('10Eros' in str(node.get('inputs', {}).get('unet_name', ''))
                            for node in graph.values()))
        self.assertTrue(any(node.get('inputs', {}).get('sampler_name') == 'lcm'
                            for node in graph.values()))

    def test_pdd_rejects_ordinary_trunk_lora_without_recipe(self):
        with self.assertRaisesRegex(handler.InputError, 'recipe'):
            handler.build_preset({'task': 't2v', 'prompt': 'robot', 'pdd_enabled': True,
                'turbo_enabled': False, 'steps': 8, 'sampler': 'euler', 'attention': 'native',
                'loras': [{'name': 'MiniMax-H3-FL2VA-Acc-8Step_comfy.safetensors', 'strength': 1}]})

    def test_step_counts_are_not_limited_by_turbo_training_count(self):
        for turbo, sampler in ((True, "h3_turbo"), (False, "euler")):
            for steps in (1, 12, 80, 160):
                graph, _ = handler.build_preset({"task": "t2v", "prompt": "robot", "steps": steps,
                    "turbo_enabled": turbo, "sampler": sampler})
                self.assertEqual(graph["124"]["inputs"]["steps"], steps)
        for steps in (0, -1, 1.5, True):
            with self.assertRaises(handler.InputError):
                handler.build_preset({"task": "t2v", "prompt": "robot", "steps": steps})

    def test_lightx_uses_standard_loader_and_task_specific_shifts(self):
        for task, name, shift in (("t2v", "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors", 6),
                                  ("t2v", "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", 12),
                                  ("t2v", "minimax_h3_fl2v_turbo_4step_v1.2_768p_comfyui_bf16.safetensors", 6),
                                  ("t2v", "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors", 6),
                                  ("r2v", "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", 12)):
            (handler.COMFY_ROOT / "models" / "loras" / name).write_bytes(b"fixture")
            graph, meta = handler.build_preset({"task": task, "prompt": "robot", "steps": 32,
                "turbo_enabled": True, "turbo_family": "lightx2v", "turbo_lora": name,
                "sampler": "euler", "references": [asset("robot.png")]})
            self.assertEqual(graph["152"]["class_type"], "LoraLoaderModelOnly")
            self.assertEqual(graph["152"]["inputs"]["strength_model"], 1)
            self.assertEqual(graph["9162"]["inputs"]["shift_video"], shift)
            self.assertEqual(meta["turbo_family"], "lightx2v")
            self.assertEqual(graph["124"]["inputs"]["steps"], 32)
        with self.assertRaisesRegex(handler.InputError, "does not match"):
            handler.build_preset({"task": "t2v", "prompt": "robot", "turbo_lora": name,
                "turbo_family": "lightx2v", "sampler": "euler"})

    def test_masked_r2v_routes_source_and_mask_to_sampler(self):
        workflow, _ = handler.build_preset({
            "task": "r2v_masked", "prompt": "replace person", "duration": 2,
            "references": [asset("a.png"), asset("b.png")],
            "masked_edit": {"source": asset("source.mkv"), "mask": asset("mask.mp4"), "width": 832, "height": 480},
        })
        self.assertEqual(workflow["125"]["inputs"]["latent_image"], ["8702", 0])
        self.assertEqual(workflow["8702"]["inputs"]["target"], ["136", 1])
        self.assertEqual(workflow["136"]["inputs"]["ref_images.ref_image_1"], ["8001", 0])
        self.assertNotIn("ref_videos.ref_video_0", workflow["136"]["inputs"])
        self.assertNotIn("audio", workflow["130"]["inputs"])
        with self.assertRaises(handler.InputError):
            handler.build_preset({"task": "r2v_masked", "prompt": "test"})

    def test_flat_volume_outputs_are_unique_and_have_no_job_subfolder(self):
        root = Path(self.temp.name)
        source = root / "clip.mp4"
        source.write_bytes(b"test-video")
        with (
            mock.patch.dict(handler.os.environ, {"OUTPUT_VOLUME_DIR": str(root / "legacy")}),
            mock.patch.object(handler, "FLAT_OUTPUT_DIR", root / "outputs"),
            mock.patch.object(handler, "_s3_config", return_value=None),
        ):
            first = handler._deliver(source, {"output_layout": "flat_outputs"}, "job-1", 0)
            second = handler._deliver(source, {"output_layout": "flat_outputs"}, "job-1", 0)
        self.assertNotEqual(first["data"], second["data"])
        for result in (first, second):
            self.assertEqual(result["type"], "volume_path")
            self.assertEqual(Path(result["data"]).parent, root / "outputs")
            self.assertEqual(Path(result["data"]).read_bytes(), b"test-video")

    def test_attention_request_overrides_image_auto_default(self):
        with mock.patch.dict(handler.os.environ, {"ATTENTION_MODE": "auto"}), mock.patch.object(handler, "_sage_available", return_value=True):
            self.assertEqual(handler._attention_mode("native", (12, 0)), "native")
            self.assertEqual(handler._attention_mode("sage", (12, 0)), "sage")

    def test_materializes_asset_from_attached_network_volume(self) -> None:
        volume_root = Path(self.temp.name) / "runpod-volume"
        source = volume_root / "outputs" / "reference.mp4"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"volume-video")
        with mock.patch.object(handler, "VOLUME_ROOT", volume_root):
            filename = handler._materialize_asset(
                {"name": "reference.mp4", "volume_path": str(source)},
                "reference.mp4",
            )
        self.assertTrue(filename.endswith("_reference.mp4"))
        self.assertEqual((handler.INPUT_DIR / filename).read_bytes(), b"volume-video")

    def test_rejects_volume_asset_outside_attached_volume(self) -> None:
        volume_root = Path(self.temp.name) / "runpod-volume"
        volume_root.mkdir()
        outside = Path(self.temp.name) / "outside.mp4"
        outside.write_bytes(b"nope")
        with mock.patch.object(handler, "VOLUME_ROOT", volume_root):
            with self.assertRaisesRegex(handler.InputError, "outside the attached network volume"):
                handler._materialize_asset(
                    {"name": "outside.mp4", "volume_path": str(outside)},
                    "outside.mp4",
                )

    def test_comfy_readiness_starts_replacement_when_server_is_missing(self) -> None:
        process = mock.Mock()
        process.poll.return_value = None
        with (
            mock.patch.object(handler, "_comfy_ready", side_effect=[False, False, True]),
            mock.patch('builtins.open', mock.mock_open()),
            mock.patch.object(handler.subprocess, "Popen", return_value=process) as popen,
        ):
            handler._COMFY_PROCESS = None
            handler._ensure_comfy_ready(timeout=1)
        popen.assert_called_once()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        handler.COMFY_ROOT = root
        handler.INPUT_DIR = root / "input"
        handler.OUTPUT_DIR = root / "output"
        handler.TEMPLATE_DIR = Path(__file__).parents[1] / "workflows"
        handler.INPUT_DIR.mkdir(parents=True)
        handler.OUTPUT_DIR.mkdir(parents=True)
        encoder = root / "models" / "text_encoders" / handler.BLACKWELL_ENCODER
        encoder.parent.mkdir(parents=True)
        encoder.touch()
        for folder, names in {
            "diffusion_models": [
                "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
                "alternate_h3.safetensors",
            ],
            "vae": [
                "minimax_h3_sol_vae_fp16.safetensors",
                "minimax_h3_sol_vae_int8_convrot.safetensors",
                "minimax_h3_video_vae_fp16.safetensors",
                "minimax_h3_audio_vae_fp32.safetensors",
                "alternate_video_vae.safetensors",
            ],
            "loras": ["H3/minimax_h3_turbo_v4_step600_ema.safetensors"],
        }.items():
            for name in names:
                path = root / "models" / folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
        handler._gpu_info = lambda: ("RTX 5090", (12, 0))
        handler._gpu_total_vram_gb = lambda: 96.0
        handler._sage_available = lambda: True
        handler._sparse_available = lambda: True

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_retained_beta5_request_builds_after_full_model_removal(self):
        full = '10Eros_Max_h3_TURBO-hybrid_beta5.safetensors'
        quantized = '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors'
        (handler.COMFY_ROOT / 'models/diffusion_models' / quantized).touch()
        payload = {'task': 't2v', 'prompt': 'robot', 'model': full}
        with mock.patch.dict(handler.os.environ, {'H3_PREFER_BETA5_INT8': 'true'}), mock.patch.object(handler, '_gpu_total_vram_gb', return_value=32):
            graph, _ = handler.build_preset(payload)
            self.assertEqual(graph['127']['inputs']['unet_name'], quantized)
            with self.assertRaisesRegex(handler.InputError, 'not installed'):
                handler.build_preset(dict(payload, use_original_model=True))
            with self.assertRaisesRegex(handler.InputError, 'Invalid model'):
                handler.build_preset(dict(payload, model='../bad.safetensors'))
        with mock.patch.dict(handler.os.environ, {'H3_PREFER_BETA5_INT8': 'true'}):
            with self.assertRaisesRegex(handler.InputError, 'not installed'):
                handler.build_preset(payload)

    def test_fl2v_native_last_frame_and_lora(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "fl2v",
            "prompt": "test prompt",
            "first_frame": asset("first.png"),
            "last_frame": asset("last.png"),
            "attention": "native",
            "cache_enabled": True,
            "loras": [{"name": "H3/test.safetensors", "strength": 0.75}],
        })
        self.assertNotIn("145", workflow)
        self.assertNotIn("226", workflow)
        self.assertEqual(workflow["126"]["inputs"]["model"], ["152", 0])
        self.assertEqual(workflow["152"]["inputs"]["model"], ["9100", 0])
        self.assertEqual(workflow["182"]["inputs"]["last_frame"], ["901", 0])
        self.assertEqual(workflow["124"]["inputs"]["steps"], 6)
        self.assertEqual(metadata["attention"], "native")

    def test_power_stack_follows_ordinary_lora_in_all_h3_graphs(self) -> None:
        for task in ("t2v", "fl2v", "r2v"):
            with self.subTest(task=task), mock.patch.object(handler, '_model_exists', return_value=True):
                payload = {"task": task, "prompt": "test", "turbo_enabled": False,
                           "loras": [{"name": "H3/ordinary.safetensors", "strength": 0.6}],
                           "power_loras": [{"name": "H3/motion_booster_v2_mlp_e995_r8.safetensors", "strength": -1.0}]}
                if task == "fl2v": payload["first_frame"] = asset("first.png")
                if task == "r2v": payload["references"] = [asset("ref.png")]
                workflow, metadata = handler.build_preset(payload)
                stack = workflow["9171"]
                self.assertEqual(stack["class_type"], "H3PowerLoraStack")
                self.assertEqual(stack["inputs"]["model"], ["9100", 0])
                self.assertEqual(stack["inputs"]["lora_1"], {"on": True,
                    "lora": "H3/motion_booster_v2_mlp_e995_r8.safetensors", "strength": -1.0})
                self.assertEqual(metadata["power_loras"], payload["power_loras"])

    def test_unbounded_finite_lora_strengths(self):
        name = "H3/MMH3-RealismSlider-V1.safetensors"
        with mock.patch.object(handler, "_model_exists", return_value=True):
            for value in (3.0, -4.125, 0, 9.75, 101.5):
                rows = [{"name": name, "strength": value}]
                graph = {}
                handler._apply_loras(graph, rows)
                handler._apply_power_loras(graph, {"power_loras": rows}, ["9100", 0])
                self.assertEqual(graph["9171"]["inputs"]["lora_1"]["strength"], value)
                main = graph["9100"]["inputs"]["strength_model"]
                if isinstance(main, list):
                    main = float(graph[main[0]]["inputs"]["expression"])
                self.assertEqual(main, value)
            for bad in ("nan", "inf", "-inf", "abc", None):
                with self.assertRaises(handler.InputError):
                    handler._lora_strength(bad)

    def test_power_stack_balanced_mode_uses_measured_factor(self) -> None:
        response = mock.Mock()
        response.json.return_value = {"results": {"H3/patch.safetensors": {"factor": 0.4, "note": ""}}}
        with (mock.patch.object(handler, '_model_exists', return_value=True),
              mock.patch.object(handler.requests, 'post', return_value=response) as post):
            workflow, _ = handler.build_preset({"task": "t2v", "prompt": "test", "turbo_enabled": False,
                "power_loras": [{"name": "H3/patch.safetensors", "strength": 0.75}],
                "power_lora_balance": True})
        self.assertAlmostEqual(workflow["9171"]["inputs"]["lora_1"]["strength"], 0.3)
        self.assertTrue(post.call_args.args[0].endswith('/h3_power_lora_stack/balance'))

    def test_refmods_wrap_each_pass_and_bypass_when_empty(self) -> None:
        for task in ('t2v', 'fl2v', 'r2v'):
            with self.subTest(task=task), mock.patch.object(handler, '_model_exists', return_value=True):
                base = {'task': task, 'prompt': 'test', 'turbo_enabled': False,
                        'latent_upscale': True, 'steps': 8, 'refmods': [
                            {'name': 'abc__Teals.safetensors', 'strength': .7, 'copies': 2},
                            {'name': 'def__Blonde.safetensors', 'strength': 1, 'components': 'Visual'}]}
                if task == 'fl2v': base['first_frame'] = asset('first.png')
                if task == 'r2v': base['references'] = [asset('ref.png')]
                graph, meta = handler.build_preset(base)
                self.assertEqual(graph['9700']['class_type'], 'MiniMaxH3RefModsLoader')
                self.assertEqual(graph['9700']['inputs']['mod_1'], 'abc__Teals')
                self.assertEqual(graph['9700']['inputs']['copies_1'], 2)
                self.assertEqual(graph['9700']['inputs']['mod_2'], 'def__Blonde')
                self.assertEqual(graph['9700']['inputs']['mod_3'], '(none)')
                for node in graph.values():
                    if node['class_type'] == 'BasicGuider':
                        source = node['inputs']['conditioning']
                        self.assertEqual(graph[source[0]]['class_type'], 'MiniMaxH3RefModApply')
                        self.assertEqual(graph[source[0]]['inputs']['mods'], ['9700', 0])
                self.assertEqual(len(meta['refmods']), 2)
                graph_off, _ = handler.build_preset(dict(base, refmods=[]))
                self.assertNotIn('9700', graph_off)
                self.assertFalse(any(n['class_type'] == 'MiniMaxH3RefModApply' for n in graph_off.values()))

    def test_refmod_rejects_missing_file_and_excess_slots(self) -> None:
        with self.assertRaisesRegex(handler.InputError, 'at most eight'):
            handler.build_preset({'task': 't2v', 'prompt': 'test', 'turbo_enabled': False,
                                  'refmods': [{'name': 'x.safetensors'}] * 9})
        with mock.patch.object(handler, '_model_exists', side_effect=lambda folder, name: folder != 'refmods'):
            with self.assertRaisesRegex(handler.InputError, 'not installed'):
                handler.build_preset({'task': 't2v', 'prompt': 'test', 'turbo_enabled': False,
                                      'refmods': [{'name': 'x.safetensors'}]})

    def test_turbo_disabled_uses_native_sampler_and_selected_models(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "fl2v",
            "prompt": "test prompt",
            "first_frame": asset("first.png"),
            "turbo_enabled": False,
            "steps": 20,
            "model": "alternate_h3.safetensors",
            "video_vae": "alternate_video_vae.safetensors",
            "video_decoder": "original",
        })
        self.assertNotIn("152", workflow)
        self.assertNotIn("154", workflow)
        self.assertEqual(workflow["125"]["inputs"]["sampler"], ["9150", 0])
        self.assertEqual(workflow["124"]["inputs"]["scheduler"], "beta")
        self.assertEqual(workflow["124"]["inputs"]["steps"], 20)
        self.assertEqual(workflow["127"]["inputs"]["unet_name"], "alternate_h3.safetensors")
        self.assertEqual(workflow["119"]["inputs"]["vae_name"], "alternate_video_vae.safetensors")
        self.assertFalse(metadata["turbo_enabled"])
        self.assertFalse(metadata["cache_enabled"])
        self.assertEqual(metadata["attention"], "spark-attn")

    def test_spark_and_legacy_routing(self):
        payload = {"task": "t2v", "prompt": "robot", "sparse_keep_percent": 14}
        for mode in ("auto", "spark-attn", "sage"):
            graph, meta = handler.build_preset(dict(payload, attention=mode))
            last = "9151" if mode == "sage" else "9160"
            self.assertEqual(graph[last]["inputs"]["model"], ["145", 0])
            self.assertEqual(graph["126"]["inputs"]["model"], [last, 0])
            self.assertNotIn("9160" if mode == "sage" else "9151", graph)
            if mode != "sage":
                inputs = graph[last]["inputs"]
                self.assertEqual(inputs["selection"], "spark-attn")
                self.assertEqual(inputs["selection.keep_percent"], 20 if mode == "auto" else 14)
                self.assertEqual(inputs["start_percent"], 0)

    def test_default_5090_path_uses_sage_without_cache(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "test prompt",
            "references": [asset("one.png")],
        })
        self.assertIn("145", workflow)
        self.assertNotIn("210", workflow)
        self.assertNotIn("9151", workflow)
        self.assertEqual(workflow["145"]["inputs"]["model"], ["152", 0])
        self.assertEqual(workflow["124"]["inputs"]["model"], ["9160", 0])
        self.assertEqual(metadata["attention"], "spark-attn")
        self.assertFalse(metadata["cache_enabled"])

    def test_32gb_worker_chunks_h3_before_loras_attention_and_cache(self) -> None:
        lora = handler.COMFY_ROOT / "models" / "loras" / "H3" / "test.safetensors"
        lora.parent.mkdir(parents=True, exist_ok=True)
        lora.touch()
        with mock.patch.object(handler, "_gpu_total_vram_gb", return_value=32.0):
            workflow, metadata = handler.build_preset({
                "task": "r2v",
                "prompt": "test prompt",
                "references": [asset("one.png")],
                "turbo_enabled": False,
                "cache_enabled": True,
                "loras": [{"name": "H3/test.safetensors", "strength": 1.0}],
            })
        self.assertEqual(workflow["9140"]["class_type"], "MiniMaxH3LowVRAM")
        self.assertEqual(workflow["9140"]["inputs"]["model"], ["127", 0])
        self.assertEqual(workflow["9140"]["inputs"]["memory_profile"], "minimum_vram")
        self.assertEqual(workflow["9140"]["inputs"]["block_prefetch"], "disable")
        self.assertEqual(workflow["9100"]["inputs"]["model"], ["9140", 0])
        self.assertEqual(workflow["145"]["inputs"]["model"], ["9100", 0])
        self.assertEqual(workflow["126"]["inputs"]["model"], ["9160", 0])
        self.assertNotIn("210", workflow)
        self.assertEqual(metadata["gpu_vram_gb"], 32.0)
        self.assertEqual(metadata["low_vram_profile"], "minimum_vram")

    def test_int8_32gb_worker_preserves_prefetch_and_reports_effective_model(self) -> None:
        full = '10Eros_Max_h3_TURBO-hybrid_beta5.safetensors'
        quantized = '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors'
        with (mock.patch.object(handler, '_gpu_total_vram_gb', return_value=32.0),
              mock.patch.object(handler, '_model_exists', return_value=True),
              mock.patch.dict(handler.os.environ, {'H3_PREFER_BETA5_INT8': 'true'}, clear=True)):
            workflow, metadata = handler.build_preset({'task': 'r2v', 'prompt': 'test',
                'references': [asset('one.png')], 'model': full})
            self.assertEqual(workflow['127']['inputs']['unet_name'], quantized)
            self.assertEqual(workflow['9140']['inputs']['memory_profile'], 'balanced')
            self.assertEqual(workflow['9140']['inputs']['block_prefetch'], 'keep')
            self.assertEqual(metadata['requested_model'], full)
            self.assertEqual(metadata['model_substitution'], 'beta5_int8_low_vram')
            self.assertEqual(metadata['low_vram_prefetch'], 'keep')
            with mock.patch.dict(handler.os.environ, {'H3_LOW_VRAM_PROFILE': 'low_vram', 'H3_LOW_VRAM_PREFETCH': 'disable'}):
                workflow, metadata = handler.build_preset({'task': 'r2v', 'prompt': 'test',
                    'references': [asset('one.png')], 'model': quantized})
                self.assertEqual(workflow['9140']['inputs']['memory_profile'], 'low_vram')
                self.assertEqual(metadata['low_vram_prefetch'], 'disable')

    def test_96gb_worker_keeps_normal_graph(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "test prompt",
            "references": [asset("one.png")],
        })
        self.assertNotIn("9140", workflow)
        self.assertIsNone(metadata["low_vram_profile"])

    def test_32gb_comfy_restart_uses_memory_guardrails(self) -> None:
        with (
            mock.patch.object(handler, "_gpu_total_vram_gb", return_value=32.0),
            mock.patch.dict(handler.os.environ, {"COMFY_ARGS": "--dont-print-server"}),
        ):
            args = handler._comfy_launch_args()
        self.assertEqual(args[-1], "--dont-print-server")
        self.assertIn("--reserve-vram", args)
        self.assertIn("--vram-headroom", args)
        self.assertIn("--disable-smart-memory", args)
        self.assertIn("--cache-none", args)
        self.assertIn("--disable-cuda-malloc", args)

    def test_allocator_override_remains_explicit(self):
        with mock.patch.object(handler, '_low_vram_worker', return_value=False), mock.patch.dict(handler.os.environ, {'COMFY_ARGS': '--cuda-malloc'}):
            self.assertEqual(handler._comfy_launch_args(), ['--cuda-malloc'])

    def test_metadata_records_exact_workflow_loras(self) -> None:
        lora_root = handler.COMFY_ROOT / "models" / "loras" / "H3"
        lora_root.mkdir(parents=True, exist_ok=True)
        (lora_root / "first.safetensors").touch()
        (lora_root / "second.safetensors").touch()
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "test prompt",
            "references": [asset("one.png")],
            "turbo_enabled": False,
            "loras": [
                {"name": "H3/first.safetensors", "strength": 0.7},
                {"name": "H3/second.safetensors", "strength": 1.0},
            ],
        })
        self.assertEqual(workflow["9100"]["inputs"]["model"], ["127", 0])
        self.assertEqual(workflow["9101"]["inputs"]["model"], ["9100", 0])
        self.assertEqual(workflow["145"]["inputs"]["model"], ["9101", 0])
        self.assertEqual(workflow["124"]["inputs"]["model"], ["9160", 0])
        self.assertEqual(metadata["loras"], [
            {"name": "H3/first.safetensors", "strength": 0.7},
            {"name": "H3/second.safetensors", "strength": 1.0},
        ])

    def test_10eros_multires_bypasses_turbo_lora_and_cache(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "test prompt",
            "references": [asset("one.png")],
            "turbo_enabled": False,
            "sampler": "res_multistep",
            "scheduler": "simple",
            "cache_enabled": False,
            "steps": 6,
        })
        self.assertNotIn("152", workflow)
        self.assertNotIn("154", workflow)
        self.assertNotIn("210", workflow)
        self.assertEqual(workflow["9150"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(workflow["124"]["inputs"]["scheduler"], "simple")
        self.assertIn("145", workflow)
        self.assertNotIn("9151", workflow)
        self.assertEqual(workflow["145"]["inputs"]["model"], ["127", 0])
        self.assertEqual(workflow["124"]["inputs"]["model"], ["9160", 0])
        self.assertEqual(workflow["126"]["inputs"]["model"], ["9160", 0])
        self.assertEqual(metadata["sampler"], "res_multistep")
        self.assertEqual(metadata["attention"], "spark-attn")
        self.assertFalse(metadata["cache_enabled"])

    def test_10eros_er_sde_is_selectable(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "fl2v",
            "prompt": "test prompt",
            "first_frame": asset("first.png"),
            "turbo_enabled": False,
            "sampler": "er_sde",
            "scheduler": "simple",
            "cache_enabled": False,
            "steps": 6,
        })
        self.assertEqual(workflow["9150"]["inputs"]["sampler_name"], "er_sde")
        self.assertEqual(metadata["scheduler"], "simple")

    def test_dedicated_turbo_sampler_requires_turbo_lora(self) -> None:
        with self.assertRaisesRegex(handler.InputError, "requires turbo_enabled=true"):
            handler.build_preset({
                "task": "fl2v",
                "prompt": "test prompt",
                "first_frame": asset("first.png"),
                "turbo_enabled": False,
                "sampler": "h3_turbo",
            })

    def test_negative_seed_is_randomized_to_valid_comfy_seed(self) -> None:
        with mock.patch.object(handler.secrets, "randbelow", return_value=424242):
            workflow, metadata = handler.build_preset({
                "task": "fl2v",
                "prompt": "test prompt",
                "first_frame": asset("first.png"),
                "seed": -1,
            })
        self.assertEqual(workflow["129"]["inputs"]["noise_seed"], 424242)
        self.assertEqual(metadata["seed"], 424242)

    def test_blank_seed_is_randomized(self) -> None:
        with mock.patch.object(handler.secrets, "randbelow", return_value=7654321):
            workflow, metadata = handler.build_preset({"task": "t2v", "prompt": "robot", "seed": ""})
        self.assertEqual(workflow["129"]["inputs"]["noise_seed"], 7654321)
        self.assertEqual(metadata["seed"], 7654321)

    def test_r2v_references_and_audio(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "test prompt",
            "references": [asset("one.png"), asset("two.png")],
            "audio": asset("voice.wav"),
            "use_reference_audio_as_output": True,
        })
        self.assertEqual(workflow["136"]["inputs"]["ref_images.ref_image_0"], ["8000", 0])
        self.assertEqual(workflow["136"]["inputs"]["ref_images.ref_image_1"], ["8001", 0])
        self.assertEqual(workflow["136"]["inputs"]["ref_audios.ref_audio_0"], ["8501", 0])
        self.assertEqual(workflow["130"]["inputs"]["audio"], ["8501", 0])
        self.assertEqual(metadata["task"], "r2v")

    def test_r2v_accepts_video_embedded_audio_and_multiple_standalone_audio(self) -> None:
        workflow, metadata = handler.build_preset({
            "task": "r2v",
            "prompt": "Use <Video 1>, <Audio 1>, and <Audio 2>.",
            "references": [],
            "reference_videos": [asset("motion.mp4")],
            "reference_video_audio": [True],
            "reference_video_settings": [{"force_rate": 30, "start_frame": 12, "select_every_nth": 2}],
            "reference_audios": [asset("voice.wav"), asset("music.wav")],
            "use_reference_audio_as_output": True,
            "duration": 2,
        })
        self.assertEqual(workflow["8200"]["class_type"], "VHS_LoadVideo")
        self.assertEqual(workflow["8200"]["inputs"]["force_rate"], 30.0)
        self.assertEqual(workflow["8200"]["inputs"]["skip_first_frames"], 12)
        self.assertEqual(workflow["8200"]["inputs"]["select_every_nth"], 2)
        self.assertEqual(workflow["8200"]["inputs"]["frame_load_cap"], 56)
        video_source = workflow["136"]["inputs"]["ref_videos.ref_video_0"]
        self.assertEqual(workflow[video_source[0]]["class_type"], "ImageResizeKJv2")
        self.assertEqual(workflow[video_source[0]]["inputs"]["image"], ["8200", 0])
        self.assertEqual(workflow["136"]["inputs"]["ref_video_audios.ref_video_audio_0"], ["8200", 2])
        self.assertEqual(workflow["136"]["inputs"]["ref_audios.ref_audio_0"], ["8501", 0])
        self.assertEqual(workflow["136"]["inputs"]["ref_audios.ref_audio_1"], ["8503", 0])
        self.assertEqual(workflow["8501"]["inputs"]["start_index"], 0.0)
        self.assertNotIn("start_time", workflow["8501"]["inputs"])
        self.assertEqual(workflow["130"]["inputs"]["audio"], ["8501", 0])
        self.assertEqual(metadata["task"], "r2v")

    def test_r2v_original_audio_bypasses_conditioning_and_replaces_output(self):
        for task, variant in (("r2v", "legacy"), ("r2v_20260920", "ref2v_20260920")):
            with self.subTest(task=task):
                base = {"task": task, "workflow_variant": variant, "prompt": "A toy robot.",
                        "reference_videos": [asset("scene.mp4")], "duration": 2,
                        "reference_video_settings": [{"start_frame": 24, "frame_load_cap": 48}],
                        "latent_upscale": False, "rtx_upscale": False, "turbo_enabled": False}
                original, _ = handler.build_preset({
                    **base, "reference_video_audio": [False], "passthrough_video_audio": [True]})
                self.assertEqual(original["130"]["inputs"]["audio"], ["8200", 2])
                self.assertNotIn("ref_video_audios.ref_video_audio_0", original["136"]["inputs"])
                self.assertEqual(original["8200"]["inputs"]["skip_first_frames"], 24)
                self.assertEqual(original["8200"]["inputs"]["frame_load_cap"], 48)
                generated, _ = handler.build_preset({**base, "reference_video_audio": [True]})
                self.assertEqual(generated["130"]["inputs"]["audio"], ["121", 0])
                self.assertEqual(generated["136"]["inputs"]["ref_video_audios.ref_video_audio_0"], ["8200", 2])
                silent, _ = handler.build_preset({
                    **base, "reference_video_audio": [False], "mute_output_audio": True})
                self.assertNotIn("audio", silent["130"]["inputs"])

    def test_r2v_preserves_short_reference_cap_for_long_output(self):
        for task, variant in [('r2v', 'legacy'), ('r2v_20260920', 'ref2v_20260920')]:
            workflow, _ = handler.build_preset({
                'task': task, 'workflow_variant': variant, 'prompt': 'Neutral test.',
                'reference_videos': [asset('motion.mp4')], 'duration': 15,
                'latent_upscale': False, 'rtx_upscale': False, 'turbo_enabled': False,
                'reference_video_settings': [{'start_frame': 48, 'frame_load_cap': 48}]})
            self.assertEqual(workflow['8200']['inputs']['frame_load_cap'], 48)
            self.assertEqual(workflow['8200']['inputs']['skip_first_frames'], 48)

    def test_r2v_rejects_unbounded_or_invalid_reference_caps(self):
        for cap in (0, -1, 2.5, True, 'nan', 3601):
            with self.subTest(cap=cap), self.assertRaises(handler.InputError):
                handler.build_preset({'task': 'r2v', 'prompt': 'Neutral test.',
                    'reference_videos': [asset('motion.mp4')],
                    'reference_video_settings': [{'frame_load_cap': cap}]})

    def test_r2v_accepts_audio_only_reference(self) -> None:
        workflow, _ = handler.build_preset({
            "task": "r2v",
            "prompt": "Use <Audio 1> as the voice.",
            "references": [],
            "reference_audios": [asset("voice.wav")],
        })
        self.assertEqual(workflow["136"]["inputs"]["ref_audios.ref_audio_0"], ["8501", 0])

    def test_finds_video_descriptors(self) -> None:
        value = {"92": {"videos": [{"filename": "clip.mp4", "type": "output"}]}}
        self.assertEqual(handler._find_file_descriptors(value)[0]["filename"], "clip.mp4")

    def test_auto_attention_adapts_to_supported_gpu(self) -> None:
        with mock.patch.dict(handler.os.environ, {"ATTENTION_MODE": "auto"}):
            self.assertEqual(handler._attention_mode("auto", (8, 9)), "spark-attn")
            self.assertEqual(handler._attention_mode("auto", (10, 0)), "native")
            self.assertEqual(handler._attention_mode("auto", (12, 0)), "spark-attn")
            with mock.patch.object(handler, '_sparse_available', return_value=False):
                self.assertEqual(handler._attention_mode('auto', (8, 9)), 'native')
            with mock.patch.object(handler, '_sage_available', return_value=False):
                self.assertEqual(handler._attention_mode('auto', (8, 9)), 'native')
                with mock.patch.object(handler, '_sparse_available', return_value=False):
                    self.assertEqual(handler._attention_mode('auto', (8, 9)), 'native')
                with self.assertRaisesRegex(RuntimeError, 'not importable'):
                    handler._attention_mode('sage', (8, 9))

    def test_saved_standard_encoder_adapts_to_actual_worker(self):
        (handler.COMFY_ROOT / 'models/text_encoders' / handler.UNIVERSAL_ENCODER).touch()
        for requested in ('auto', handler.BLACKWELL_ENCODER, handler.UNIVERSAL_ENCODER):
            self.assertEqual(handler._select_encoder((8, 9), requested), handler.UNIVERSAL_ENCODER)
            self.assertEqual(handler._select_encoder((12, 0), requested), handler.BLACKWELL_ENCODER)
        self.assertEqual(handler._select_encoder((8, 9), 'custom.safetensors'), 'custom.safetensors')
        with mock.patch.object(handler, '_gpu_info', return_value=('RTX 4090', (8, 9))):
            graph, metadata = handler.build_preset({'task': 't2v', 'prompt': 'robot', 'clip': handler.BLACKWELL_ENCODER})
        self.assertEqual(metadata['text_encoder'], handler.UNIVERSAL_ENCODER)
        self.assertEqual(metadata['attention'], 'spark-attn')
        self.assertIn('145', graph)

    def test_blackwell_only_encoder_rejected_on_older_gpu(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "MODEL_PROFILE=dual or universal"):
            handler._select_encoder((8, 9))


if __name__ == "__main__":
    unittest.main()
