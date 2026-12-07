# RunPod Media Console Web

Local browser UI for preparing media, running RunPod MiniMax H3 jobs, creating SAM3 masks, and managing outputs.

Start the app:

```powershell
.\run_windows.bat
```

Then open:

```text
http://127.0.0.1:8765
```

The default run scripts are private to this PC. To use another device on your local network, start `run_local_network.bat`, then open:

```text
http://YOUR-PC-LAN-IP:8765
```

The LAN script prints a generated username/password. Remote browsers must use those credentials; requests from this PC remain password-free. If Windows Firewall prompts, allow access on Private networks only.

Current app version: `web-v16.15-durable-job-status`

## Main Workflows

- **Workflow**: guided subject-replacement flow using SAMimate.
- **MiniMax H3**: FL2V first/last-frame and R2V reference-image/audio jobs, H3-volume LoRAs, live network-volume diffusion model/CLIP/VAE dropdowns, genuine Turbo on/off controls, preset/custom aspect ratios, clean quality baselines, and an H3-volume ComfyUI Pod launcher.
- **H3 Model Manager**: background multipart downloads from Hugging Face, Civitai, or direct HTTPS URLs into checkpoints, diffusion models, CLIP/text encoders, VAEs, LoRAs, ControlNet, embeddings, and upscale-model folders on the H3 volume.
- **SAMimate**: local SAM3 mask generation, H3 reference editing, and final composite.
- **Prompt Book**: subject and scene selection with independent Ref2V generation settings, trim, aspect, attention recipes and additive LoRAs.
- **Attention recipes**: Auto prefers Sage, then native; Sol remains an explicit choice on supported workers. Guarded SLA and unavailable VSA remain explicit choices. See [compatibility and configs](docs/ATTENTION_PROFILES.md).
- **SAM Studio**: local SAM3 mask generation and preview.
- **Text to Speech**: free local Windows SAPI or Piper TTS generation.
- **Media Browser**: local/S3 browsing with Main/H3 bucket switching, preview, selection, downloads, sorting, and media repair.
- **Settings**: RunPod, S3, output/cache, SAM3, Piper, and endpoint profile setup.

## Documentation

- [User Guide](docs/USER_GUIDE.md)
- [Workflow Reference](docs/WORKFLOWS.md)
- [Settings Reference](docs/SETTINGS.md)
- [Tooltip Reference](docs/TOOLTIPS.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)

## Storage

- Local settings: `%USERPROFILE%\.runpod_media_console_web`
- Default app cache: `D:\RunPodMediaConsoleWeb\cache`
- Default outputs: `D:\RunPodMediaConsoleWeb\outputs`
- Default SAM outputs: `D:\RunPodMediaConsoleWeb\sam_outputs`

MiniMax H3 completed videos are saved under `outputs\h3`. Its endpoint and network-volume S3 routing are independent from the global endpoint storage settings.

Worker outputs are resolved from their exact nested S3 key, normally `output/h3/<job-id>/<filename>`. The fallback downloader stays inside the current job folder so a missed completion cannot pull an older generation.

H3 LoRAs are stored on that dedicated volume under `/runpod-volume/models/loras/H3`. Uploading or importing a LoRA automatically refreshes the library and adds it to the current workflow with an editable strength from 0 to 2.

Use **H3 Model Manager** for larger or non-LoRA files. Hugging Face file/blob URLs and Civitai model/version/download URLs are supported; optional provider tokens are saved as redacted secrets. Downloads stream directly into multipart S3 storage and expose progress without staging the checkpoint on the local disk.

Use the Media Browser's Bucket selector to view either the original Main bucket or the newer H3 bucket. **Use H3 bucket as Main** changes future global routing but does not copy old objects; attach that volume to other endpoints before using its volume paths there.

The **H3 ComfyUI** control reuses a matching Pod when one exists. Starting or creating a Pod requires an explicit billing confirmation. Before launch, the app merges `/workspace/models` into the official ComfyUI `extra_model_paths.yaml`, preserving existing entries.

Cache cleanup only removes app cache files. It does not remove final outputs, SAM outputs, or Hugging Face model weights.

The console checks both configured output volumes in the background on server launch, page reload, and **Recent Outputs → Refresh**. Its first check starts at midnight today in the server's local timezone. Later checks resume from the previous successful check, retry failures, and skip object versions already recorded as successfully downloaded, even after their local files are moved or deleted. Changed remote versions remain eligible. Existing local media is recognized by content; recovered files appear under `Output Dir/recovered` and in Recent Outputs. New downloads keep videos in the destination folder root, JSON files in `JSON/`, and PNG files in `PNG/`, including endpoint, S3, and recovery downloads. Existing files are not moved. Completed-job polling also remembers successful deliveries; explicit S3 download actions remain available to intentionally download another copy. Progress appears above the gallery. The durable checkpoint lives in `~/.runpod_media_console_web/output_sync.json`; partial downloads never appear as finished media. Only media under output prefixes is scanned, excluding internal `_setup` directories. Outputs that were never persisted to a configured volume cannot be recovered by this check.


SAMimate with the **MiniMax H3** backend now has independent model, sampler, step, Turbo, attention, delivery, and identity-LoRA settings. It always submits masked Ref2V. Use **Prepare / reuse masks** to inspect the subject mask and its inverse, then **Send to H3**. Source content, trim/crop, frame caps, and segmentation settings identify reusable masks; changing a generation prompt or sampler does not re-segment. **Regenerate masks** explicitly creates a new pair. Durable manifests and prepared sources live in `cache/samimate_masks`; the local mask gallery also displays earlier SAM history entries (older entries are view-only because their preparation settings are unknown).

**Build prompt and edit** fills the prompt editor and selects exact custom prompt mode. Auto resolution fits the source or crop to the 32-pixel H3 grid and 2-megapixel limit; compositing retains the source canvas. Recent uploads can be selected across pages. **Payload Inspector → Preview payload** builds the full H3 worker input without uploading or submitting; pending local media transport is explicitly marked. After submission, the inspector receives the actual worker input, with large base64 media represented by its character count. LoRA/task mismatches are rejected before media upload.

## Grok prompt enhancement and LoRA switches

In Settings, enter your xAI Grok API key and save. The Grok text model defaults to
`grok-4.7` and can be edited for your account. In MiniMax H3, click **Enhance with
Grok** above the prompt. Only the text, task, and duration go to xAI. Review or edit
the result before generating; **Restore original** undoes the latest enhancement.
Each click makes one API request, without automatic retries or H3 submission.
The key uses the console's existing local settings storage and is masked in API
responses; leaving it blank when saving preserves the stored key.

H3 and Prompt Book show on/off switches only for LoRAs you add. Switching off
retains the LoRA and its strength but excludes it from the worker request. Remove
removes it from that editor, leaving the volume file available. Prompt Book now
has upload, URL import, refresh, strength, and add/remove controls like H3. Its added
LoRAs and switches persist in this browser, independently of the main H3 list.

xAI API reference: https://docs.x.ai/developers/grok-4-7


### RunPod batch queue

H3 and Prompt Book have a shared **Queue as batch** toggle (off on page load).
With it enabled, submit adds the prepared request to a persistent local draft instead
of calling `/run`. References from local files use mounted-volume delivery. Web URLs
must remain accessible until the batch runs. Each draft supports up to 5,000 requests
and a 10 MiB submission body; start the current draft before adding more if full.

Open **Run monitor → Batch queue**, review queued requests, then choose **Start batch**.
The console creates and finalizes a native RunPod batch using the existing endpoint
and API key. Batch workers are separate from standard workers; start times can take
hours. Progress uses batch counts, not individual standard-job polling. Use
**Download completed outputs** to retrieve results through the existing output delivery
system. **Cancel batch** cancels queued work; running requests finish and are billed.
Drafts survive restarts. If create times out, the console prevents automatic retry:
check the endpoint's Bulk Requests tab before submitting again to avoid duplicates.

API reference: https://docs.runpod.io/serverless/batch-jobs


### Local ComfyUI generation

In Settings → Local ComfyUI, enter the running ComfyUI URL (default
`http://127.0.0.1:8188`), then select **Check connection & load local models**.
Set the local FL2V/Ref2V models, text encoder, video and audio VAEs. These model
choices are independent of the RunPod model profile. Decoder VAE, Turbo LoRA,
and latent upscaler are required only when the corresponding page options use them.
Use model filenames relative to ComfyUI model folders, including subfolders.
Choose H3-compatible quantized models suitable for the local GPU.

Select **Local ComfyUI** in Settings or beside the generation controls. The
shared destination applies to H3, Prompt Book, and SAMimate. Prompt, uploaded
media, duration, resolution, sampling, LoRA strengths, and workflow controls
continue to come from the respective page. ComfyUI must already be running;
the console checks its installed nodes and model choices before queueing.
The optional low VRAM setting uses the installed H3 low VRAM node or chunked
attention when available; ComfyUI otherwise keeps its native memory management.
Model selection does not guarantee a particular duration/resolution fits VRAM.

Local inputs upload directly to ComfyUI without a RunPod API key or network
volume. Existing S3 inputs still require their storage credentials to read.
Completed media is copied into `<output folder>/local_comfyui/<job id>/` and
shown in the console. Job receipts retain the original ComfyUI URL across
console restarts. Keep ComfyUI history until downloads finish.
RunPod batch mode must be off: direct requests use ComfyUI's own queue.
Queued local jobs can be cancelled individually; stop a running local render
in ComfyUI because its interrupt API affects the active server-wide render.

## H3 RefMods and LoRA movement

The MiniMax H3, Prompt Book, and SAMimate H3 LoRA cards can move any LoRA between Original and Power without changing its enabled state or strength. Power includes the energy patch controls and balanced/manual modes.

RefMods are stored in the H3 network volume under `models/refmods`. Upload `.safetensors` files in the RefMods panel; the console checks H3 RefMod metadata and uses a SHA-256 content address so repeat uploads reuse the existing file. H3 and SAMimate can attach RefMods per job. Open a girl in Prompt Book References and attach up to eight RefMods beneath her alternate looks; all her looks share the assignment and descriptions saved on the volume, and the prompt preview/run uses RefMod names in `subject_definitions`. Disabled RefMods leave the original workflow conditioning untouched. The selected girls together may use up to eight active RefMods. Local ComfyUI generation requires the same RefMod file in local `models/refmods` and the `ComfyUI-MiniMaxH3Mod` node.

A pre-change restore archive is in `backups/MediaConsole_before_refmods_2026-12-06_140123.zip`. Its `RESTORE_README.txt` describes how to restore the source/config files. Generated media, models, secrets, and caches are outside that archive.
