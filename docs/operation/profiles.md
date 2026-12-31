---
type: reference
title: "Processing profiles"
description: "Select a profile, adjust sampling and configure worker lifetime."
---

# Processing profiles

The master file is `config.yaml` at the repository root. The installer preserves an existing file. The fallback and preset template is [config.example.yaml](../../config.example.yaml). Both the local file and its backups are ignored by Git.

Only `./inventory profile NAME` replaces the master. It accepts a registered name and validates the replacement before installing it atomically. A byte-for-byte match with a generated preset or registered source YAML skips the backup. A comment-only edit counts as a change. Modified files are saved as `YYYYMMDDTHHMMSS.ffffffZ_config.yaml.bkp` in UTC. Restore one by copying it over `config.yaml`. Use `./inventory profile NAME --no-backup-profile` to discard edits intentionally.

For ordinary CLI runs, a named `--profile` takes priority over `FROST_PROFILE`, then the master’s `profile`. The master’s explicit overrides still apply. An explicit `--config` or standalone profile path supplies a separate configuration for that invocation. Individual exported options override matching YAML fields. None of these temporary choices writes to disk as configuration.

The web process reads `user.web` and `development.web` on startup. Development runs select the Triton preset with shared pipeline overrides. For their catalog, `FROST_GALLERY` wins over `development.gallery`, then the shared gallery. Leave `development.trace_dir` commented unless you intend to retain CLI images and event logs. Dashboard jobs choose their own trace directory.

`./inventory profiles` lists processing presets. These are independent of the hardware profile passed to install.sh. Run the installer again after upgrading to install PyAV for adaptive decoding.

```shell
./inventory replay clip.mov --profile fast
./inventory start --profile Legacy_00
./inventory benchmark --profile fast --config site.local.yaml --scenario cases.local.yaml
./inventory start --config custom.local.yaml
```

Use an unused storage ID when comparing presets. Set `settings.gallery` to the same index in each test. The CLI accepts a full unregistered YAML path via either option. For a partial file, specify the base with `--profile` or a top-level `profile` key in the file. Choose one location. Mappings merge recursively and explicit settings, lists and commands replace inherited values. Passing an entire old configuration as overrides can replace most of a preset. Relative paths resolve from the repository root.

## Adaptive video decoding

The x64 Triton profile defaults to `settings.decoder: auto`. Other profiles and ARM64 default to `cpu`. Reinstall the x64 dependencies after upgrading to get PyAV 19.1.0. You can change the decoder in the dev GUI, in YAML or temporarily with `FROST_DECODER`.

- `auto` tries NVIDIA NVDEC for adaptive sampling. If hardware decoding fails, the sampler warns, resumes on CPU at the same frame and stays on CPU for the session.
- `nvdec` requires adaptive sampling and CUDA video surfaces. Use this for GPU validation. A hardware decoding failure stops the run.
- `cpu` avoids the sampler's GPU memory allocation. Fixed sampling always uses OpenCV on CPU.

Both live and replayed RTSP segments use this setting. The sampler only downloads full frames for probes and the closing check unless GPU quality checks are active. This setting leaves file replay publishing and the camera preview unchanged. Check the Decoding row during a run to confirm which backend processed the latest batch.

## Processing open recordings

The x64 Triton profile enables `settings.follow_segments` for adaptive sampling. FFmpeg writes short Matroska clusters for both local replay and live RTSP. The sampler reads available clusters while FFmpeg records. A temporary end of file makes it wait for more bytes. A new segment or a successful capture check seals the previous file. The inventory writer requires successful capture before finalizing.

The sampler can send the detector a likely middle view before a stable interval ends. If a sharper frame wins or a hand interrupts the interval, only views selected by the normal quality and activity checks can enter tracking. Expect additional sampling and detection requests in the dev GUI. Decoder elapsed time can include waiting for incoming packets.

The hands worker can share one decoded closing frame with other local workers through a read-only mapping. The temporary file is capped at 32 MiB and removed with session frames. The original JPEG remains available to custom nodes. Set `FROST_FOLLOW_SEGMENTS=false` to read sealed segments only and disable these early middle views and the closing frame cache. For adaptive sampling, `FROST_MOTION_WINDOW` sets the time window for retaining sharp motion frames. It defaults to 0.2 seconds with hands enabled and 0.45 otherwise.

## GPU quality checks and sampling slots

On x64 Triton, `settings.gpu_probes` defaults to true. With NVDEC and 3840×2160 or 2160×3840 NV12 or P010, the sampler uses the decoder’s CUDA context to resize luma, calculate Laplacian and Sobel statistics, and build the motion signature. The CPU applies thresholds, compares signatures and picks winners in timestamp order. Only selected frames and speculative candidates need a full frame download. Other formats use OpenCV. If CUDA quality initialization fails, the sampler logs a warning and uses OpenCV for the session. Set `FROST_GPU_PROBES=false` to keep NVDEC and use CPU quality checks.

The x64 CUDA environment includes the NVRTC compiler. No system toolkit changes are required. To check the installed decoder and CUDA kernels against OpenCV on synthetic 4K landscape and portrait video, run `FROST_TEST_NVDEC=1 PYTHONPATH=tests .venv/bin/python -m unittest test_gpu_probe`.

Use `settings.sample_slots` or `FROST_SAMPLE_SLOTS` to control adaptive frame saving. The x64 Triton profile uses two workers by default. Other profiles write inline by default (zero). Values from one to four bound the number of background workers downloading selected frames, converting color and writing JPEGs. More workers can increase memory use. Each segment waits for its outstanding writes before publishing paths. An error in any writer fails the batch.

## Adaptive sampling

The fast profile decodes every video packet and probes brightness at approximately `probe_hz` using frame timestamps. It also examines the final frame. The sampler measures Laplacian variance and the ratio of edge strength to gradient energy at up to 640 pixels on the longer side. It discards underexposed, overexposed and soft probes before full-resolution color conversion or JPEG output. `min_edge` and `min_detail` are minimum scores. Increase them to reject more blur. They are camera-dependent heuristics. A textureless shelf may fail both checks. A rejected final probe prevents committing changes based on earlier clear views.

The sampler compares small brightness images across approximately 250 ms. During motion it retains a sharp representative per roughly 450 ms for hand checks. During stable intervals it ranks opening, middle and closing candidates by edge detail. Two views must be separated by at least 220 ms for confirmation. Only selected stable frames contribute detections to the inventory. A barcode visible exclusively during motion can still be missed. The original timestamps remain on retained frames. A dropped interval splits adjacent groups. Benchmark rows report probes, rejections for quality or light, retained frames, and selected detection views.

Fast uses motion and hands, OCR and unsegmented product boxes. On x64, the loader applies each file's `x64_settings` over its `settings` before merging user overrides. The general, fast and triton profiles default to CPU PP-OCRv6 Small and `background_min_text: 6`. For local general and fast profiles, use `FROST_OCR_BACKEND=auto` to follow the main device setting. To use adaptive sampling with the `Legacy_00` profile's learned blur classifier and full set of models, set `profile: Legacy_00` and override `settings.sampling` with `adaptive`. The learned blur check runs on the retained frames. Use `sampling: fixed` and `sample_hz` for periodic sampling.

## Model lifetime

Fast preloads the detector, Marqo and OCR in their own processes. Loading can overlap recording. A live service or a single multi-session benchmark keeps workers warm across door cycles. Separate replay commands start cold. The benchmark reports setup, capture and post-close analysis separately. Setup covers worker handshakes. Model initialization can continue during capture or the first request. Compare total elapsed time as well as post-close latency.

Set `settings.keep_warm: []` to release GPU workers after each stage on memory-constrained devices. Set `settings.preload: false` for lazy initialization. A custom worker keeps its existing message contract and is never sent a model preload request.
