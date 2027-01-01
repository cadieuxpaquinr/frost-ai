---
type: plan
title: "Storage, recovery and security checks"
description: "Plan evidence retention, failure injection, restore tests and transport checks."
---

# Storage, recovery and security checks

Use isolated storage for destructive tests. Review [server recovery](../operation/server.md#access-and-recovery) and the [snapshot growth issue](../issues/frost-0002-snapshot-growth.md). The [Azure work](audit.md) requires a separate environment.

## FROST-0005

**Define evidence retention and disk budgets**

[Release cleanup](../../inv/release.py) already removes source video and segments for complete and review jobs. Inventory remaining crops, photos, failed jobs, upload manifests, database history, blobs and snapshots. Define expiration, review holds and disk-pressure behavior. Test interrupted cleanup, pending uploads, recovery and retries after expiry.

## FROST-0010

**Test failure recovery**

Inject power loss, process termination, repeated worker failures, GPU exhaustion, full disks, malformed media, camera disconnects and interrupted uploads. Verify recovery across provisional and final writes, duplicate retries and thousands of successive updates.

At `b542b30`, [the store](../../inv/nodes/store.py) writes the snapshot and SKU history in one transaction. [Release recovery](../../inv/release.py) skips a committed job and promotes interrupted previews to review. [Existing tests](../../tests/test_release.py) construct these states directly. They leave the transaction boundary, disk exhaustion and repeated crashes during one request untested.

### Acceptance criteria

Interrupt a writer before and after commit. Model lost writes with a truncated SQLite write-ahead log in disposable storage. Require an intact prior snapshot, atomic SKU history and exactly one final row per successful session after conflicting retries. Check at least 2,000 ordered updates. Force SQLite to run out of pages and retry after restoring capacity.

Reject truncated uploads and malformed media without queuing work. Exercise capture loss, repeated worker exits and allocator failure. Verify bounded retries, review of provisional changes and successful subsequent work. Record separately what simulated faults cannot establish about physical power loss.

### Verification

Run the [recovery tests](../../tests/test_recovery.py) from the checkout after [setup](../setup/install.md). For a CUDA build of PyTorch on an NVIDIA GPU, prefix the command with `FROST_TEST_CUDA_OOM=1` to exercise the allocator in a child process.

```shell
.venv/bin/python -m unittest discover -s tests -p test_recovery.py -v
```

Expect `OK` with one optional skip on CPU. All nine checks passed at `1d61982` on Linux x64 with the allocator test enabled.

| Fault | Observed result |
| --- | --- |
| Writer exit inside the transaction or missing tail of the last log frame | SQLite retained the previous final inventory. After capture interruption, the server recovered the preview for review without learning its SKU. |
| Writer exit after commit | Restart skipped inference and kept the final SKU. A second restart found no pending job. |
| SQLite page limit | `SQLITE_FULL` rolled back the write. After reopening with capacity, retry committed the snapshot and SKU history together. |
| Late previews and conflicting retries | All 2,000 final payloads and SKU history entries matched the originals after reopening. |
| Truncated upload or unreadable container | The server removed temporary files and queued no job. |
| Worker exit on both attempts | The supervisor stopped retrying and the next request succeeded. |
| PyTorch allocator limit on RTX 2070 SUPER | The backend selected CPU FP32 after a CUDA allocation failure. An injected error propagated with fallback disabled. |

The log test removes bytes from an isolated database after writer exit. It demonstrates recovery of the last intact transaction. It cannot guarantee that a drive preserves acknowledged writes through a physical power cut. The page limit leaves space for server logs. Host-wide filesystem exhaustion and real camera network faults still require separate environmental checks.

The unit suite, replay and live simulation passed. The [stream tests](../../tests/test_stream.py) rejected a failed capture and the [RTSP tests](../../tests/test_rtsp.py) left a corrupt recording unsealed. Two NVDEC probes and one GStreamer test skipped locally. The fault checks use SQLite, FFmpeg and worker processes independently of those backends.

## FROST-0011

**Verify backup restoration and endurance**

Restore SQLite and the AKS inventory disk from backups into an isolated environment. Verify corrections, session ordering, inventory history and credential rotation. Monitor disk growth, queue age, failed sessions, restarts and lost or duplicate updates during the endurance run.

## FROST-0012

**Validate AKS controls on a live cluster**

Verify the [AKS security checklist](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/docs/azure-security.md) on a disposable cluster. Test actual network isolation, workload permissions, audit delivery, GPU registration, pod loss, scaling and idle shutdown. Exercise both live input modes. The pipeline remains a single writer on one disk.

## FROST-0013

**Review camera and inference transport security**

Keep unauthenticated RTSP on trusted private links. Verify TLS and authentication for segment uploads, limit plain HTTP exposure and review media decoder isolation, dependency updates and resource limits. Document the trust boundary for internal inference HTTP before wider deployment.

At `4db5691`, [control and push](../../inv/server_config.py) default to loopback. The [CLI](../../inv/release.py) sends credentials over HTTP. [Triton](../../inv/triton.py) accepts only a loopback HTTP origin. TLS segment ingestion lives on the [AKS branch](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/inv/segments.py). A passing file upload test on main cannot verify that separate service.

### Acceptance criteria

Verify default bindings, listener-specific authorization before upload, probe restrictions and Triton endpoint rejection. Run a local TLS exchange against the pinned segment implementation with trusted and untrusted certificates and valid and invalid credentials. Review decoder privileges, resource limits and update sources. Document permitted exposure and outstanding deployment checks under [FROST-0012](#frost-0012).

### Trust boundaries

| Path | Protection and operating limit |
| --- | --- |
| File upload, gui, dev gui and control | Each listener checks its own password by default. [HTTP Basic](https://www.rfc-editor.org/rfc/rfc7617.html#section-4) exposes credentials on an unencrypted link. Use loopback and an authenticated encrypted tunnel. Keep login enabled behind a forwarder. |
| Camera | RTSP push accepts any publisher that can reach the listener. Restrict it to loopback or a protected camera network. For pull, protect the path to the configured source and restrict access to its credentials. |
| Local inference | The [client](../../inv/triton.py) maps accepted hosts to `127.0.0.1`. Keep Triton bound to loopback. Other local processes can still reach it. |
| AKS at `35df059` | The [chart](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/deploy/azure/chart/templates/app.yaml) restricts camera ingress by CIDR. Segment mode adds TLS and a control password. Internal inference uses HTTP. Restrict model endpoints to the pipeline and verify enforcement before sending private media. |

[File validation](../../inv/dashboard.py) limits size, checks the header and runs a time-limited, file-only FFprobe with a container allowlist. The [HTTP server](../../inv/web.py) caps connection handlers. Neither check bounds decoded pixel count or total decoder memory. The segment path uses PyAV inside the service process. The [isolated unit](../../deploy/frost-isolated.service) restricts the service account and writable paths. Decoders still share access to inventory state and credentials. The unit sets no explicit memory or CPU ceiling.

Before widening access, isolate decoding from state and secrets, size memory and CPU limits under representative load and test rejection and recovery. Review distribution FFmpeg updates and [upstream advisories](https://ffmpeg.org/security.html) alongside the [x64](../../requirements/main.txt) and [ARM64](../../requirements/arm64-cpu.txt) PyAV and OpenCV pins. Verify the libraries loaded by each backend after updating.

### Repeat the segment check

Use Linux with the [development environment](../setup/install.md), OpenSSL, FFmpeg with libx264 and the pinned Git object from `origin/feat/azure-aks`. Run from the checkout in Bash. The [check](../../tools/check_segment_tls.py) uses disposable credentials and redirects only the certificate paths to temporary files.

```bash
(
  set -eo pipefail
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  git archive 35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee inv config.example.yaml | tar -x -C "$tmp"
  cp tools/check_segment_tls.py "$tmp"
  python="$PWD/.venv/bin/python"
  cd "$tmp"
  "$python" -E check_segment_tls.py
)
```

At `86d9084`, the check returned `OK`. The client rejected HTTP and an untrusted certificate. The listener rejected the gui password with HTTP 401. With the test certificate trusted and the control password supplied, two uploads of the same synthetic H.264 clip produced one closed job with identical bytes. If certificate validation fails, check the IP subject alternative name and trust file before retrying. Keep certificate verification enabled.

The [local tests](../../tests/test_transport.py) verified loopback defaults, rejected missing and wrong credentials before upload processing, accepted the control credential and checked FFprobe arguments. [Triton tests](../../tests/test_triton.py) verified local endpoint selection and refusal of remote origins. `systemd-analyze verify` passed after substituting the checkout for the template installation path. This checks the unit syntax and executable path. Verify runtime isolation on the deployment host.

The unit suite, replay and live simulation passed. Skipped NVDEC and GStreamer checks do not exercise the listener policy or TLS exchange. Live cluster enforcement remains under [FROST-0012](#frost-0012).
