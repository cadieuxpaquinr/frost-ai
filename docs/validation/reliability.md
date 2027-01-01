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

## FROST-0011

**Verify backup restoration and endurance**

Restore SQLite and the AKS inventory disk from backups into an isolated environment. Verify corrections, session ordering, inventory history and credential rotation. Monitor disk growth, queue age, failed sessions, restarts and lost or duplicate updates during the endurance run.

## FROST-0012

**Validate AKS controls on a live cluster**

Verify the [AKS security checklist](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/docs/azure-security.md) on a disposable cluster. Test actual network isolation, workload permissions, audit delivery, GPU registration, pod loss, scaling and idle shutdown. Exercise both live input modes. The pipeline remains a single writer on one disk.

## FROST-0013

**Review camera and inference transport security**

Keep unauthenticated RTSP on trusted private links. Verify TLS and authentication for segment uploads, limit plain HTTP exposure and review media decoder isolation, dependency updates and resource limits. Document the trust boundary for internal inference HTTP before wider deployment.
