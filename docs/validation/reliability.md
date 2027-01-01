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
