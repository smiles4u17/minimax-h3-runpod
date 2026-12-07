import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("RUNPOD_MEDIA_CONSOLE_TOKEN", "test-console-token")

from fastapi.testclient import TestClient

import app as media_console
import prompt_book_h3


class PromptBookH3Tests(unittest.TestCase):
    def test_girl_refmods_reach_prompt_and_worker_without_duplicate_application(self):
        name = 'a' * 64 + '__Teals2.safetensors'
        rows = [{'name': name, 'label': 'Teals2', 'description': 'A brunette actress.',
                 'strength': .8, 'copies': 2, 'enabled': True}]
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'workflow_id': 'ours', 'subject_id': 'ada', 'video_id': 'clip',
             'refmod_assignments': {'ada': rows}}, catalog=self.catalog(),
            baked={'prompt': 'subject_definitions:\n<Subject 1> is the replacement actress.\nsummary:\nReplace <Subject 3> with <Subject 1>.'})
        self.assertEqual(request['refmods'], rows)
        self.assertIn('"Teals2": A brunette actress.', request['prompt'])
        self.assertIn('Replace <Subject 3> with <Teals2>.', request['prompt'])
        self.assertNotIn('<Subject 1>', request['prompt'])

    def test_person_folder_refmod_applies_to_selected_look(self):
        catalog = self.catalog()
        catalog['subjects'][0]['person_id'] = 'ada-folder'
        name = 'b' * 64 + '__Blonde1.safetensors'
        rows = [{'name': name, 'label': 'Blonde1', 'description': 'Blonde actress.',
                 'strength': 1, 'copies': 1, 'enabled': True}]
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'workflow_id': 'ours', 'subject_id': 'ada', 'video_id': 'clip',
             'refmod_assignments': {'ada-folder': rows}}, catalog=catalog,
            baked={'prompt': 'subject_definitions:\n<Subject 1> appears in the shot.'})
        self.assertEqual(request['refmods'], rows)
        self.assertIn('"Blonde1": Blonde actress.', request['prompt'])

    def test_basic_second_pass_controls_reach_worker_request(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'workflow_id': 'ours', 'subject_id': 'ada', 'video_id': 'clip',
             'second_pass_schedule': 'basic', 'second_pass_scheduler': 'linear_quadratic',
             'second_pass_steps': 6, 'second_pass_denoise': .3, 'pass1_split_enabled': False},
            catalog=self.catalog(), baked={'prompt': 'A subject in the scene.'})
        self.assertEqual(request['second_pass_schedule'], 'basic')
        self.assertEqual(request['second_pass_scheduler'], 'linear_quadratic')
        self.assertEqual(request['second_pass_steps'], 6)
        self.assertEqual(request['second_pass_denoise'], .3)
        self.assertFalse(request['pass1_split_enabled'])

    def test_explicit_pdd_recipe_uses_ref_heads_and_keeps_upscale(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'workflow_id': 'ours', 'subject_id': 'ada', 'video_id': 'clip',
             'acceleration_recipe': 'pdd8', 'sampler': 'lcm', 'rtx_upscale': True},
            catalog=self.catalog(), baked={'prompt': 'A subject in the scene.'})
        self.assertEqual(request['pdd_lora'], 'H3/MiniMax-H3-Ref2VA-Acc-8Step.safetensors')
        self.assertEqual(request['sampler'], 'euler')
        self.assertTrue(request['latent_upscale'])
        self.assertTrue(request['rtx_upscale'])

    def test_sla_ref2v_keeps_10eros_and_custom_sampling(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'workflow_id': 'ours', 'subject_id': 'ada', 'video_id': 'clip',
             'attention': 'sla', 'attention_profile': 'sla', 'cache_enabled': False,
             'ref2va_model': '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors',
             'sampler': 'lcm', 'steps': 8, 'sparse_trained_weights': False},
            catalog=self.catalog(), baked={'prompt': 'A subject in the scene.'})
        from h3_attention_profiles import apply_profile, validate_attention
        request = apply_profile(request)
        validate_attention(request, (12, 0), True)
        self.assertEqual(request['attention'], 'sla')
        self.assertEqual(request['attention_profile'], 'sla')
        self.assertEqual(request['ref2va_model'], '10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors')
        self.assertEqual(request['sampler'], 'lcm')
        self.assertEqual(request['steps'], 8)
        self.assertFalse(request['sparse_trained_weights'])

    def setUp(self):
        startup = mock.patch.object(media_console.OUTPUT_SYNC, "start")
        startup.start()
        self.addCleanup(startup.stop)
        temp_parent = media_console.APP_DIR / "cache" / "temp"
        temp_parent.mkdir(parents=True, exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(dir=temp_parent)
        root = Path(self.temp_dir.name)
        for key, value in [('DATA_DIR', root), ('JOB_HISTORY_PATH', root / 'job_history.json'), ('GENERATION_LOG_DIR', root / 'generation_logs')]:
            patcher = mock.patch.object(media_console, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.original_paths = (
            media_console.SETTINGS_PATH,
            media_console.PRESETS_PATH,
            media_console.ENDPOINT_PROFILES_PATH,
            media_console.PROMPTS_PATH,
            media_console.H3_SUBJECTS_PATH,
            prompt_book_h3.WORKFLOW_ROOT,
        )
        media_console.SETTINGS_PATH = root / "settings.json"
        media_console.PRESETS_PATH = root / "presets.json"
        media_console.ENDPOINT_PROFILES_PATH = root / "endpoint_profiles.json"
        media_console.PROMPTS_PATH = root / "prompts.json"
        media_console.H3_SUBJECTS_PATH = root / "h3_subjects.json"
        self.workflow_root = root / "workflows"
        self.workflow_root.mkdir()
        prompt_book_h3.WORKFLOW_ROOT = self.workflow_root
        self.client = TestClient(media_console.app, headers={"Authorization": "Bearer test-console-token"})

    def tearDown(self):
        self.client.close()
        (
            media_console.SETTINGS_PATH,
            media_console.PRESETS_PATH,
            media_console.ENDPOINT_PROFILES_PATH,
            media_console.PROMPTS_PATH,
            media_console.H3_SUBJECTS_PATH,
            prompt_book_h3.WORKFLOW_ROOT,
        ) = self.original_paths
        self.temp_dir.cleanup()

    def catalog(self):
        return {
            "subjects": [
                {"id": "ada", "label": "Ada", "path": r"C:\stills\ada.jpg", "images": [
                    {"path": r"C:\stills\ada.jpg", "primary": True},
                    {"path": r"C:\stills\ada-2.jpg", "primary": False},
                ]},
                {"id": "bea", "label": "Bea", "path": r"C:\stills\bea.jpg", "images": []},
            ],
            "videos": [
                {"id": "clip", "label": "Clip", "file": r"C:\clips\clip.mp4", "duration_sec": 42, "width": 720, "height": 1280},
            ],
        }

    def test_request_uses_four_step_ref2v_and_clamps_duration(self):
        request, meta = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "steps": 4, "sampler": "res_multistep", "scheduler": "beta", "subject_id": "ada", "video_id": "clip", "threesome": True, "subject_b": "bea", "loras": [{"name": "creative.safetensors", "strength": 0.75}]},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(request["task"], "r2v")
        self.assertEqual(request["workflow_variant"], "ref2v_20260920")
        self.assertEqual(request["steps"], 4)
        self.assertEqual(request["pass1_split"], 3)
        self.assertEqual(request["second_pass_sigma"], 2)
        self.assertFalse(request["use_larry"])
        self.assertFalse(request["turbo_enabled"])
        self.assertEqual(request["sampler"], "res_multistep")
        self.assertEqual(request["scheduler"], "beta")
        self.assertEqual(request["ref2va_model"], prompt_book_h3.BETA5_MODEL)
        self.assertFalse(request["rtx_upscale"])
        self.assertTrue(request["latent_upscale"])
        self.assertEqual(request["attention"], "sage")
        self.assertEqual(request["megapixels"], 0.2)
        self.assertEqual(request["final_megapixels"], 1.0)
        self.assertEqual(request["duration"], 15.0)
        self.assertFalse(meta["duration_clamped"])
        self.assertEqual(request["aspect_ratio"], "9:16 (Portrait Widescreen)")
        self.assertEqual(request["photo_paths"][:3], [r"C:\stills\ada.jpg", r"C:\stills\bea.jpg", r"C:\stills\ada-2.jpg"])
        self.assertEqual(request["reference_video_paths"], [r"C:\clips\clip.mp4"])
        self.assertFalse(request["use_multi_image"])
        self.assertEqual(request["loras"], [{"name": "creative.safetensors", "strength": 0.75}])
        self.assertEqual(request["advanced_json"], "{}")
        tuned, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "steps": 6, "subject_id": "ada", "video_id": "clip",
             "megapixels": 0.3, "final_megapixels": 1.2, "latent_upscale": True, "rtx_upscale": True,
             "pass1_split": 3, "second_pass_sigma": 3, "cache_enabled": False, "attention": "native",
             "aspect_ratio": "16:9 (Widescreen)"},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(tuned["megapixels"], 0.3)
        self.assertEqual(tuned["final_megapixels"], 1.2)
        self.assertTrue(tuned["rtx_upscale"])
        self.assertEqual(tuned["pass1_split"], 3)
        self.assertEqual(tuned["second_pass_sigma"], 3)
        self.assertFalse(tuned["cache_enabled"])
        self.assertEqual(tuned["attention"], "native")
        self.assertEqual(tuned["aspect_ratio"], "16:9 (Widescreen)")
        trimmed, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "subject_id": "ada", "video_id": "clip", "trim_start": 2, "trim_end": 10},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(trimmed["duration"], 8)
        self.assertEqual(trimmed["reference_video_settings"][0]["start_frame"], 48)
        self.assertEqual(trimmed["reference_video_settings"][0]["force_rate"], 24)
        self.assertEqual(trimmed["scene_audio_mode"], "passthrough")
        self.assertEqual(trimmed["reference_video_audio"], [False])
        self.assertEqual(trimmed["passthrough_video_audio"], [True])
        self.assertEqual(trimmed["audio_vae"], "minimax_h3_audio_vae_fp32.safetensors")
        self.assertFalse(trimmed["use_reference_audio_as_output"])
        referenced, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "subject_id": "ada", "video_id": "clip", "scene_audio_mode": "reference"},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(referenced["reference_video_audio"], [True])
        self.assertEqual(referenced["passthrough_video_audio"], [])
        explicit, explicit_meta = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "subject_id": "ada", "video_id": "clip", "duration": 5, "trim_start": 2},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(explicit["duration"], 5)
        self.assertFalse(explicit_meta["duration_clamped"])
        self.assertEqual(explicit["reference_video_settings"][0]["start_frame"], 48)
        too_long, too_long_meta = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "ours", "subject_id": "ada", "video_id": "clip", "duration": 20},
            catalog=self.catalog(),
            baked={"prompt": "Completely replace <Subject 3> with <Subject 1>."},
        )
        self.assertEqual(too_long["duration"], 20.0)
        self.assertFalse(too_long_meta["duration_clamped"])

    def test_eight_step_and_prompt_override(self):
        request, meta = prompt_book_h3.build_prompt_book_h3_request(
            {
                "workflow_id": "quality5090",
                "subject_id": "ada",
                "video_id": "clip",
                "use_prompt_override": True,
                "prompt": "Edited prompt",
            },
            catalog={
                "subjects": self.catalog()["subjects"][:1],
                "videos": [{**self.catalog()["videos"][0], "duration_sec": 6.2, "width": 1920, "height": 1080}],
            },
            baked={"prompt": "Baked"},
        )
        self.assertEqual(request["prompt"], "Edited prompt")
        self.assertEqual(request["steps"], 8)
        self.assertEqual(request["pass1_split"], 7)
        self.assertEqual(request["second_pass_sigma"], 1)
        self.assertFalse(request["turbo_enabled"])
        self.assertEqual(request["duration"], 6.2)
        self.assertFalse(meta["duration_clamped"])
        capped, capped_meta = prompt_book_h3.build_prompt_book_h3_request(
            {"workflow_id": "quality5090", "subject_id": "ada", "video_id": "clip", "duration": 12},
            catalog={
                "subjects": self.catalog()["subjects"][:1],
                "videos": [{**self.catalog()["videos"][0], "duration_sec": 6.2, "width": 1920, "height": 1080}],
            },
            baked={"prompt": "Baked"},
        )
        self.assertEqual(capped["duration"], 6.2)
        self.assertTrue(capped_meta["duration_clamped"])
        self.assertEqual(request["aspect_ratio"], "16:9 (Widescreen)")
        self.assertEqual(request["photo_paths"][0], r"C:\stills\ada.jpg")
        self.assertEqual(request["photo_paths"][1], r"C:\stills\ada-2.jpg")

    def test_full_first_pass_and_diagnostic_capture_are_explicit(self):
        base = {"workflow_id": "ours", "subject_id": "ada", "video_id": "clip",
                "pass1_split": 8, "second_pass_sigma": 5, "diagnostic_frames": True}
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            base, catalog=self.catalog(), baked={"prompt": "Test prompt"})
        self.assertEqual(request["pass1_split"], 8)
        self.assertEqual(request["second_pass_sigma"], 5)
        self.assertTrue(request["diagnostic_frames"])
        for changes in ({"pass1_split": 9}, {"second_pass_sigma": 4}):
            with self.assertRaises(ValueError):
                prompt_book_h3.build_prompt_book_h3_request(
                    {**base, **changes}, catalog=self.catalog(), baked={"prompt": "Test prompt"})

    def test_silent_scene_does_not_request_missing_vhs_audio(self):
        scene = Path(self.temp_dir.name) / "silent.mp4"
        scene.write_bytes(b"fixture")
        catalog = self.catalog()
        catalog["videos"][0]["file"] = str(scene)
        probe = mock.Mock(stdout="", stderr="Input #0, mov, from 'silent.mp4':\n  Stream #0:0: Video: h264")
        with (mock.patch.object(prompt_book_h3.subprocess, "run", return_value=probe),
              mock.patch.object(prompt_book_h3, 'grab_opening_frame', return_value='')):
            request, _ = prompt_book_h3.build_prompt_book_h3_request(
                {"subject_id": "ada", "video_id": "clip"}, catalog=catalog, baked={"prompt": "Test prompt"})
        self.assertEqual(request["reference_video_audio"], [False])
        self.assertEqual(request["scene_audio_mode"], "passthrough")
        self.assertEqual(request["passthrough_video_audio"], [])
        self.assertTrue(request["mute_output_audio"])

    def test_native_runtime_options_override_inherited_values(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"subject_id": "ada", "video_id": "clip", "context_windows": True,
             "context_length": 107, "context_overlap": 22,
             "text_encoder": "chosen-encoder.safetensors", "video_vae": "chosen-video.safetensors",
             "audio_vae": "chosen-audio.safetensors",
             "video_decoder": "sol_fp16", "shift_video": 7.25, "shift_audio": None,
             "h3_generation": {
                 "context_windows": False, "video_decoder": "original",
                 "shift_video": 12, "shift_audio": 3}},
            catalog=self.catalog(), baked={"prompt": "A toy robot"})
        self.assertTrue(request["context_windows"])
        self.assertEqual((request["context_length"], request["context_overlap"]), (107, 22))
        self.assertEqual(request["text_encoder"], "chosen-encoder.safetensors")
        self.assertEqual(request["video_vae"], "chosen-video.safetensors")
        self.assertEqual(request["audio_vae"], "chosen-audio.safetensors")
        self.assertEqual(request["video_decoder"], "sol_fp16")
        self.assertEqual(request["shift_video"], 7.25)
        self.assertNotIn("shift_audio", request)

    def test_main_h3_generation_is_inherited_without_stale_references(self):
        main = {
            "task": "r2v", "workflow_variant": "ref2v_20260920",
            "steps": 8, "sampler": "res_multistep", "scheduler": "beta",
            "ref2va_model": "my-working-ref2v.safetensors", "text_encoder": "encoder.safetensors",
            "video_vae": "my-video-vae.safetensors", "audio_vae": "my-audio-vae.safetensors",
            "megapixels": 0.4, "final_megapixels": 0.9,
            "latent_upscale": True, "rtx_upscale": False,
            "output_mode": "rtx",  # obsolete setting must not override the switches
            "pass1_split": 8, "second_pass_sigma": 5,
            "turbo_enabled": False, "use_larry": False, "cache_enabled": False,
            "attention": "native", "seed_random": False, "seed": 12345,
            "loras": [{"name": "first.safetensors", "strength": 0.5},
                      {"name": "H3/shared.safetensors", "strength": 0.7}],
            "power_loras": [{"name": "old-patch.safetensors", "strength": 1.0}],
            "power_lora_balance": True,
            "prompt": "Stale H3 prompt", "photo_paths": ["stale.jpg"],
            "reference_video_paths": ["stale.mp4"],
        }
        request, meta = prompt_book_h3.build_prompt_book_h3_request(
            {"subject_id": "ada", "video_id": "clip", "h3_generation": main,
             "loras": [{"name": "SHARED.safetensors", "strength": 0.9},
                       {"name": "extra.safetensors", "strength": 0.8}],
             "power_loras": [{"name": "book-patch.safetensors", "strength": 0.6}],
             "power_lora_balance": False},
            catalog=self.catalog(), baked={"prompt": "Baked from Prompt Book"})
        for field in ("steps", "sampler", "scheduler", "ref2va_model", "text_encoder",
                      "video_vae", "audio_vae", "megapixels", "final_megapixels",
                      "latent_upscale", "rtx_upscale", "pass1_split", "second_pass_sigma",
                      "turbo_enabled", "use_larry", "cache_enabled", "attention", "seed"):
            self.assertEqual(request[field], main[field], field)
        self.assertEqual(request["prompt"], "Baked from Prompt Book")
        self.assertNotIn("output_mode", request)
        self.assertEqual(request["photo_paths"][0], r"C:\stills\ada.jpg")
        self.assertEqual(request["reference_video_paths"], [r"C:\clips\clip.mp4"])
        self.assertEqual(len(request["loras"]), 3)
        self.assertEqual(request["power_loras"], [{"name": "book-patch.safetensors", "strength": 0.6}])
        self.assertFalse(request["power_lora_balance"])
        self.assertEqual(request["loras"][1], {"name": "SHARED.safetensors", "strength": 0.9})
        self.assertEqual(meta["model"], "my-working-ref2v.safetensors")
        self.assertEqual(meta["workflow_id"], "main_h3")
        other_tab, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"subject_id": "ada", "video_id": "clip",
             "h3_generation": {**main, "task": "fl2v"}},
            catalog=self.catalog(), baked={"prompt": "Test"})
        self.assertEqual(other_tab["task"], "r2v")
        self.assertEqual(other_tab["workflow_variant"], "ref2v_20260920")

    def test_own_controls_override_legacy_main_h3_settings(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {"subject_id": "ada", "video_id": "clip", "steps": 20,
             "sampler": "res_multistep", "scheduler": "karras",
             "pass1_split": 14, "second_pass_sigma": 5, "latent_upscale": True,
             "ref2va_model": "selected-ref2v.safetensors", "seed_random": False,
             "latent_upscale_model": "minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors",
             "latent_upscale_precision": "fp16",
             "seed": 42, "loras": [{"name": "book.safetensors", "strength": 0.7}],
             "h3_generation": {"task": "fl2v", "steps": 4, "sampler": "h3_turbo",
                               "latent_upscale_model": "old.safetensors", "latent_upscale_precision": "bf16",
                               "scheduler": "simple", "turbo_enabled": True,
                               "turbo_lora": "turbo.safetensors", "seed": 99}},
            catalog=self.catalog(), baked={"prompt": "Book prompt"})
        self.assertEqual(request["task"], "r2v")
        self.assertEqual(request["workflow_variant"], "ref2v_20260920")
        self.assertEqual((request["steps"], request["sampler"], request["scheduler"]),
                         (20, "res_multistep", "karras"))
        self.assertEqual((request["pass1_split"], request["second_pass_sigma"]), (14, 5))
        self.assertEqual(request["ref2va_model"], "selected-ref2v.safetensors")
        self.assertEqual(request["latent_upscale_model"], "minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors")
        self.assertEqual(request["latent_upscale_precision"], "fp16")
        self.assertEqual(request["seed"], 42)
        self.assertFalse(request["turbo_enabled"])
        self.assertNotIn("turbo_lora", request)
        self.assertEqual(request["loras"], [{"name": "book.safetensors", "strength": 0.7}])

    def test_all_catalog_sampling_choices_are_accepted(self):
        for sampler in sorted(prompt_book_h3.H3_SAMPLERS - {"h3_turbo"}):
            request, _ = prompt_book_h3.build_prompt_book_h3_request(
                {"subject_id": "ada", "video_id": "clip", "sampler": sampler},
                catalog=self.catalog(), baked={"prompt": "Book prompt"})
            self.assertEqual(request["sampler"], sampler)
        for scheduler in sorted(prompt_book_h3.H3_SCHEDULERS):
            request, _ = prompt_book_h3.build_prompt_book_h3_request(
                {"subject_id": "ada", "video_id": "clip", "scheduler": scheduler},
                catalog=self.catalog(), baked={"prompt": "Book prompt"})
            self.assertEqual(request["scheduler"], scheduler)

    def test_upload_skips_matching_volume_object_and_verifies_size(self):
        for spec in prompt_book_h3.PROMPT_BOOK_WORKFLOWS.values():
            (self.workflow_root / spec["filename"]).write_text('{"nodes":[]}', encoding="utf-8")
        stored = {}

        class Helper:
            bucket = "vgc3ky6r6y"

            def call(self, name, **kwargs):
                if name == "head_object":
                    size = stored.get(kwargs["Key"])
                    if size is None:
                        raise RuntimeError("missing")
                    return {"ContentLength": size}
                raise AssertionError(name)

            def upload_to_key(self, path, key):
                stored[key] = Path(path).stat().st_size
                return {"key": key}

        first = prompt_book_h3.upload_prompt_book_workflows(Helper())
        self.assertEqual(len(stored), 2)
        self.assertTrue(all(item["uploaded"] and item["on_volume"] for item in first))
        second = prompt_book_h3.upload_prompt_book_workflows(Helper())
        self.assertTrue(all(not item["uploaded"] and item["on_volume"] for item in second))

    def test_run_route_submits_ref2v_without_calling_the_network(self):
        captured = {}

        def fake_submit(endpoint, key, payload, settings):
            captured.update(payload)
            return {"id": "prompt-book-job"}

        def fake_book(path, timeout=60):
            if path.startswith("/api/catalog"):
                return self.catalog()
            if path.startswith("/api/prompt"):
                return {"prompt": "Baked from the book."}
            raise AssertionError(path)

        settings = {
            "runpod_api_key": "key",
            "h3_endpoint_id": "h3-endpoint",
            "s3_endpoint_url": "https://s3.example",
            "s3_access_key_id": "access",
            "s3_secret_access_key": "secret",
            "h3_storage": {"s3_bucket": "h3-bucket", "s3_region": "test-1"},
            "h3": {
                "fl2va_model": "fl.safetensors",
                "ref2va_model": "ref.safetensors",
                "text_encoder": "clip.safetensors",
                "video_vae": "video.safetensors",
                "audio_vae": "audio.safetensors",
                "turbo_lora": "minimax_h3_turbo_v4_step600_ema.safetensors",
            },
        }
        with (
            mock.patch.object(prompt_book_h3, "book_json", side_effect=fake_book),
            mock.patch.object(prompt_book_h3, "upload_prompt_book_workflows") as upload,
            mock.patch.object(media_console, "submit", side_effect=fake_submit),
            mock.patch.object(media_console, "h3_asset_payload", return_value={"volume_path": "/runpod-volume/input/mock"}),
            mock.patch.object(media_console, "h3_prepare_reference_clip", side_effect=lambda path, opts: (path, opts, {})),
            mock.patch.object(media_console, "record_job_event"),
        ):
            response = self.client.post("/api/run/prompt-book", json={
                "settings": settings,
                "workflow_id": "fast5090",
                "steps": 4,
                "subject_id": "ada",
                "video_id": "clip",
                "loras": [{"name": "creative.safetensors", "strength": 0.75}],
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(captured["task"], "r2v_20260920")
        self.assertEqual(captured["steps"], 4)
        self.assertEqual(captured["model"], prompt_book_h3.BETA5_MODEL)
        self.assertFalse(captured["turbo_enabled"])
        self.assertEqual(captured["sampler"], "euler")
        self.assertFalse(captured["latent_upscale"])
        self.assertEqual(len([p for p in captured["photos"] if p]), 2)
        self.assertNotIn("references", captured)
        self.assertEqual(len(captured["reference_videos"]), 1)
        self.assertEqual(captured["loras"], [{"name": "H3/creative.safetensors", "strength": 0.75}])
        self.assertFalse(captured["rtx_upscale"])
        self.assertNotIn("volume_path", response.json()["prompt_book"])
        self.assertNotIn("secret", json.dumps(response.json()["prompt_book"]))
        upload.assert_not_called()

    def test_reference_trim_is_independent_of_output_duration(self):
        request, meta = prompt_book_h3.build_prompt_book_h3_request(
            {'subject_id': 'ada', 'video_id': 'clip', 'duration': 15,
             'trim_start': 2, 'trim_end': 4}, catalog=self.catalog(),
            baked={'prompt': 'A neutral reference test.'})
        self.assertEqual(request['duration'], 15)
        self.assertEqual(request['reference_video_settings'][0]['frame_load_cap'], 48)
        self.assertEqual(request['reference_video_settings'][0]['start_frame'], 48)
        self.assertEqual(meta['reference_duration'], 2)
        self.assertEqual(meta['trim_end'], 4)

    def test_invalid_trim_never_falls_back_to_full_scene(self):
        for values in ({'trim_start': 2, 'trim_end': 2}, {'trim_start': 4, 'trim_end': 2},
                       {'trim_start': 999}, {'trim_start': 'nan'}, {'trim_end': 'inf'}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                prompt_book_h3.build_prompt_book_h3_request(
                    {'subject_id': 'ada', 'video_id': 'clip', **values},
                    catalog=self.catalog(), baked={'prompt': 'Neutral test.'})

    def test_fractional_reference_trim_rounds_inward(self):
        request, _ = prompt_book_h3.build_prompt_book_h3_request(
            {'subject_id': 'ada', 'video_id': 'clip', 'duration': 15,
             'trim_start': 2.01, 'trim_end': 4.01}, catalog=self.catalog(),
            baked={'prompt': 'Neutral test.'})
        opts = request['reference_video_settings'][0]
        self.assertGreaterEqual(opts['start_frame'] / 24, 2.01)
        self.assertLessEqual((opts['start_frame'] + opts['frame_load_cap']) / 24, 4.01)

    def test_prompt_book_reuses_main_h3_worker_generation_payload(self):
        submitted = []
        def fake_submit(endpoint, key, payload, settings):
            submitted.append(payload)
            return {"id": f"job-{len(submitted)}"}

        def fake_book(path, timeout=60):
            return self.catalog() if path.startswith("/api/catalog") else {"prompt": "Book prompt"}

        settings = {
            "runpod_api_key": "key", "h3_endpoint_id": "h3-endpoint",
            "s3_endpoint_url": "https://s3.example", "s3_access_key_id": "access",
            "s3_secret_access_key": "secret",
            "h3_storage": {"s3_bucket": "h3-bucket", "s3_region": "test-1"},
            "h3": {"ref2va_model": "ref.safetensors", "text_encoder": "clip.safetensors",
                   "video_vae": "video.safetensors", "audio_vae": "audio.safetensors"},
        }
        main = {
            "settings": settings, "task": "r2v", "workflow_variant": "ref2v_20260920",
            "use_multi_image": False, "use_larry": False, "turbo_enabled": False,
            "ref2va_model": "ref.safetensors", "text_encoder": "clip.safetensors",
            "video_vae": "video.safetensors", "audio_vae": "audio.safetensors",
            "sampler": "euler", "scheduler": "simple", "steps": 8, "pass1_split": 7,
            "second_pass_sigma": 2, "latent_upscale": True, "rtx_upscale": False,
            "megapixels": 0.2, "final_megapixels": 1.0,
            "attention": "sage", "cache_enabled": True, "cache_threshold": 0.18,
            "seed_random": False, "seed": 12345, "duration": 2,
            "aspect_ratio": "9:16 (Portrait Widescreen)", "filename_prefix": "H3",
            "delivery": "auto", "advanced_json": "{}",
            "photo_paths": [r"C:\stills\ada.jpg", r"C:\stills\ada-2.jpg", "", ""],
            "keyframe_positions": ["", "", "", ""],
            "reference_video_paths": [r"C:\clips\clip.mp4"],
            "reference_video_audio": [False],
            "reference_video_settings": [{"force_rate": 24, "start_frame": 0,
                                          "select_every_nth": 1, "frame_load_cap": 48}],
            "reference_audio_paths": [], "use_reference_audio_as_output": False,
            "prompt": "Book prompt", "loras": [{"name": "main.safetensors", "strength": 0.6}],
        }
        with (
            mock.patch.object(prompt_book_h3, "book_json", side_effect=fake_book),
            mock.patch.object(prompt_book_h3, "video_has_audio", return_value=False),
            mock.patch.object(media_console, "submit", side_effect=fake_submit),
            mock.patch.object(media_console, "h3_asset_payload", return_value={"volume_path": "/runpod-volume/input/mock"}),
            mock.patch.object(media_console, "h3_prepare_reference_clip", side_effect=lambda path, opts: (path, opts, {})),
            mock.patch.object(media_console, "record_job_event"),
        ):
            normal = self.client.post("/api/run/h3", json=main)
            with mock.patch.object(media_console, "h3_prepare_reference_clip", side_effect=lambda path, opts: (path, opts, {})):
                book = self.client.post("/api/run/prompt-book", json={
                    "settings": settings, "subject_id": "ada", "video_id": "clip",
                    "h3_generation": main, "duration": 2,
                    "aspect_ratio": "9:16 (Portrait Widescreen)",
                    "loras": [{"name": "extra.safetensors", "strength": 0.8}],
                })
            with mock.patch.object(prompt_book_h3, "video_has_audio", return_value=True):
                passed = self.client.post("/api/run/prompt-book", json={
                    "settings": settings, "subject_id": "ada", "video_id": "clip",
                    "h3_generation": main, "duration": 2, "scene_audio_mode": "passthrough",
                })
                generated = self.client.post("/api/run/prompt-book", json={
                    "settings": settings, "subject_id": "ada", "video_id": "clip",
                    "h3_generation": main, "duration": 2, "scene_audio_mode": "reference",
                })
        self.assertEqual(normal.status_code, 200, normal.text)
        self.assertEqual(book.status_code, 200, book.text)
        self.assertEqual(len(submitted), 4)
        for field in ("task", "workflow_variant", "model", "clip", "video_vae", "audio_vae",
                      "sampler", "scheduler", "steps", "pass1_split", "second_pass_sigma",
                      "latent_upscale", "rtx_upscale", "megapixels", "final_megapixels",
                      "attention", "cache_enabled", "cache_threshold", "seed", "turbo_enabled",
                      "references", "reference_videos", "reference_video_audio",
                      "reference_video_settings", "photos", "keyframe_positions"):
            self.assertEqual(submitted[1].get(field), submitted[0].get(field), field)
        self.assertEqual(submitted[1]["loras"], [
            {"name": "H3/main.safetensors", "strength": 0.6},
            {"name": "H3/extra.safetensors", "strength": 0.8},
        ])
        self.assertEqual(passed.status_code, 200, passed.text)
        self.assertEqual(generated.status_code, 200, generated.text)
        self.assertEqual(submitted[2]["passthrough_video_audio"], [True])
        self.assertEqual(submitted[2]["reference_video_audio"], [False])
        self.assertNotIn("passthrough_video_audio", submitted[3])
        self.assertEqual(submitted[3]["reference_video_audio"], [True])

    def test_beta5_separate_turbo_is_rejected_for_h3_but_disabled_for_prompt_book(self):
        settings = {
            "runpod_api_key": "key", "h3_endpoint_id": "h3-endpoint",
            "s3_endpoint_url": "https://s3.example", "s3_access_key_id": "access",
            "s3_secret_access_key": "secret",
            "h3_storage": {"s3_bucket": "h3-bucket", "s3_region": "test-1"},
            "h3": {"text_encoder": "clip.safetensors", "video_vae": "video.safetensors",
                   "audio_vae": "audio.safetensors"},
        }
        generation = {
            "task": "r2v", "workflow_variant": "ref2v_20260920",
            "ref2va_model": prompt_book_h3.BETA5_MODEL,
            "turbo_enabled": True, "use_larry": True,
            "turbo_family": "larry", "sampler": "h3_turbo",
            "turbo_lora": "minimax_h3_turbo_v4_step600_ema.safetensors",
            "prompt": "Test", "photo_paths": [r"C:\stills\ada.jpg"],
        }
        with (
            mock.patch.object(prompt_book_h3, "book_json", side_effect=lambda path, timeout=60:
                              self.catalog() if path.startswith("/api/catalog") else {"prompt": "Book prompt"}),
            mock.patch.object(media_console, "h3_asset_payload", return_value={"volume_path": "/runpod-volume/input/mock"}) as asset,
            mock.patch.object(media_console, "h3_prepare_reference_clip", side_effect=lambda path, opts: (path, opts, {})),
            mock.patch.object(media_console, "submit", return_value={"id": "book-job"}) as submit,
            mock.patch.object(media_console, "record_job_event"),
        ):
            normal = self.client.post("/api/run/h3", json={**generation, "settings": settings})
            book = self.client.post("/api/run/prompt-book", json={
                "settings": settings, "subject_id": "ada", "video_id": "clip",
                "h3_generation": generation,
                "sampler": "res_multistep", "scheduler": "karras", "steps": 20,
                "latent_upscale": True, "pass1_split": 14, "second_pass_sigma": 5,
                "latent_upscale_model": "minimax_h3_latent_upscaler_3d_conv_v1_fp32.pth",
                "latent_upscale_precision": "fp32",
            })
        self.assertEqual(normal.status_code, 400, normal.text)
        self.assertIn("already accelerated", normal.text)
        self.assertEqual(book.status_code, 200, book.text)
        self.assertTrue(asset.called)
        self.assertEqual(submit.call_count, 1)
        payload = submit.call_args.args[2]
        self.assertFalse(payload["turbo_enabled"])
        self.assertEqual((payload["sampler"], payload["scheduler"], payload["steps"]),
                         ("res_multistep", "karras", 20))
        self.assertEqual((payload["pass1_split"], payload["second_pass_sigma"]), (14, 5))
        self.assertTrue(payload["latent_upscale"])
        self.assertEqual(payload["latent_upscale_model"], "minimax_h3_latent_upscaler_3d_conv_v1_fp32.pth")
        self.assertEqual(payload["latent_upscale_precision"], "auto")
        self.assertNotIn("turbo_lora", payload)


if __name__ == "__main__":
    unittest.main()
