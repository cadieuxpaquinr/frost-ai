# FROST engineering backlog

## Rules

- **Add** the next unused sequential ID in the form `FROST-NNNN`. Append a row to the status list, insert the item at its intended priority and add a description under the relevant topic. Include the expected outcome and how to verify it.
- **Keep IDs permanent.** Never reuse an ID or reorder the status list. Search for the ID to find every reference. If the title changes, update both lists and their links. Add new topics to the section index.
- **Work from the top** of the priority list. Finish the highest available item first when practical. Skip blocked work and record what would unblock it. If priorities change, reorder and renumber the priority list so it reflects the intended execution order.
- **Update status** in the status list only. Record blockers, dependencies and verification evidence in the description. Commit related updates together.
- **Deprioritize** an item by recording why it can wait and what would bring it back. Keep it at the end of the priority list and skip it until promoted. When promoting it, restore the status that reflects the work already completed and move it to its new priority.
- **Close** an item by recording the verification result or reason for dropping it. Remove it from the priority list and retain its status row and description. To reopen it, reuse its ID, set it to Open and restore its priority entry.

### Status definitions

| Status | Meaning |
| --- | --- |
| Open | Awaiting investigation or planning. |
| Investigated | Discovery is complete and findings are documented. |
| Ready | Scope, approach and acceptance criteria are defined. |
| In progress | Implementation or verification is underway. |
| Blocked | A specific dependency prevents progress. |
| Deprioritized | Still wanted, deliberately deferred in favor of other work. |
| Done | The expected outcome has been verified. |
| Dropped | Closed without completion by decision. |

### Sections

- [Status list](#status-list)
- [Priority list](#priority-list)
- [Item descriptions](#item-descriptions)
  - [Inventory correctness and evaluation](#inventory-correctness-and-evaluation)
  - [Real-world validation](#real-world-validation)
  - [Reliability, security and recovery](#reliability-security-and-recovery)
  - [Performance and hardware](#performance-and-hardware)
  - [Documentation](#documentation)
- [Verification scope](#verification-scope)

## Status list

All items in the order added, including closed items.

1. [Prevent incorrect SKU restoration FROST-0001](#prevent-incorrect-sku-restoration-frost-0001) — Open
2. [Bound inventory snapshot growth FROST-0002](#bound-inventory-snapshot-growth-frost-0002) — Open
3. [Normalize package quantities FROST-0003](#normalize-package-quantities-frost-0003) — Open
4. [Measure exact inventory correctness FROST-0004](#measure-exact-inventory-correctness-frost-0004) — Open
5. [Define evidence retention and disk budgets FROST-0005](#define-evidence-retention-and-disk-budgets-frost-0005) — Open
6. [Label the five replay recordings FROST-0006](#label-the-five-replay-recordings-frost-0006) — Open
7. [Build a real-world interaction dataset FROST-0007](#build-a-real-world-interaction-dataset-frost-0007) — Open
8. [Calibrate recognition thresholds FROST-0008](#calibrate-recognition-thresholds-frost-0008) — Open
9. [Agree on acceptance criteria FROST-0009](#agree-on-acceptance-criteria-frost-0009) — Open
10. [Test failure recovery FROST-0010](#test-failure-recovery-frost-0010) — Open
11. [Verify backup restoration and endurance FROST-0011](#verify-backup-restoration-and-endurance-frost-0011) — Open
12. [Validate AKS controls on a live cluster FROST-0012](#validate-aks-controls-on-a-live-cluster-frost-0012) — Open
13. [Review camera and inference transport security FROST-0013](#review-camera-and-inference-transport-security-frost-0013) — Open
14. [Measure gallery scaling FROST-0014](#measure-gallery-scaling-frost-0014) — Open
15. [Profile resource use and cost FROST-0015](#profile-resource-use-and-cost-frost-0015) — Open
16. [Validate 4K60 capture and Jetson execution FROST-0016](#validate-4k60-capture-and-jetson-execution-frost-0016) — Open
17. [Convert documentation to OKF FROST-0017](#convert-documentation-to-okf-frost-0017) — Open

## Priority list

Prioritize correct inventory across consecutive door sessions. Establish a labeled baseline before expanding the architecture or tuning for speed.

1. [Prevent incorrect SKU restoration FROST-0001](#prevent-incorrect-sku-restoration-frost-0001)
2. [Bound inventory snapshot growth FROST-0002](#bound-inventory-snapshot-growth-frost-0002)
3. [Normalize package quantities FROST-0003](#normalize-package-quantities-frost-0003)
4. [Measure exact inventory correctness FROST-0004](#measure-exact-inventory-correctness-frost-0004)
5. [Define evidence retention and disk budgets FROST-0005](#define-evidence-retention-and-disk-budgets-frost-0005)
6. [Label the five replay recordings FROST-0006](#label-the-five-replay-recordings-frost-0006)
7. [Build a real-world interaction dataset FROST-0007](#build-a-real-world-interaction-dataset-frost-0007)
8. [Agree on acceptance criteria FROST-0009](#agree-on-acceptance-criteria-frost-0009)
9. [Calibrate recognition thresholds FROST-0008](#calibrate-recognition-thresholds-frost-0008)
10. [Test failure recovery FROST-0010](#test-failure-recovery-frost-0010)
11. [Verify backup restoration and endurance FROST-0011](#verify-backup-restoration-and-endurance-frost-0011)
12. [Validate AKS controls on a live cluster FROST-0012](#validate-aks-controls-on-a-live-cluster-frost-0012)
13. [Review camera and inference transport security FROST-0013](#review-camera-and-inference-transport-security-frost-0013)
14. [Measure gallery scaling FROST-0014](#measure-gallery-scaling-frost-0014)
15. [Profile resource use and cost FROST-0015](#profile-resource-use-and-cost-frost-0015)
16. [Validate 4K60 capture and Jetson execution FROST-0016](#validate-4k60-capture-and-jetson-execution-frost-0016)
17. [Convert documentation to OKF FROST-0017](#convert-documentation-to-okf-frost-0017)

## Item descriptions

Azure and AKS steps apply to `feat/azure-aks`. Work on local inventory, evaluation and documentation can proceed independently on `main`.

### Inventory correctness and evaluation

#### Prevent incorrect SKU restoration FROST-0001

In [spatial.py](inv/nodes/spatial.py) and [reconcile.py](inv/nodes/reconcile.py), preserve the reason for rejecting a prior identity. Require positive corroboration before restoring an unidentified unit. Distinguish missing evidence from conflicting evidence.

- Reproduction — start with confirmed A, then observe an unknown in the same box with the same color signature, two views, orthogonal appearance and a conflicting candidate for A. Spatial tracking assigns a new ID. Reconciliation restores A at medium confidence with no change.
- Add an end-to-end reducer regression. The replacement must remain unresolved or trigger review. Check genuine re-identification, manual identities, occlusion, explicit barcode conflicts and spatial tracking disabled.

#### Bound inventory snapshot growth FROST-0002

[Reconciliation](inv/nodes/reconcile.py) carries removed rows forward and [storage](inv/nodes/store.py) serializes the entire inventory per session. In a temporary SQLite database, adding and manually removing one unit per session with a 1,024-value descriptor left 200 rows after 200 sessions. Doubling sessions roughly quadrupled cumulative JSON size.

- Separate active, pending and recently removed units from historical events. Preserve manual corrections, stale-write protection, finalized-session idempotency and historical queries. Plan migration and restore tests for existing databases.
- Repeat the churn test for manual and automatic removals. At constant live inventory, keep active state bounded and cumulative snapshot storage at most linear.

#### Normalize package quantities FROST-0003

Normalize quantities before [fusion](inv/nodes/fusion.py). Compare exact decimal quantities in mL or g. Keep mass and volume separate. Preserve original OCR evidence.

- Test `1,5 L` against `1.5 L` and `1.0 L` against `1 L`. Both currently conflict. Test `1 L` against `1000 mL` and `0.75 kg` against `750 g`. Both currently receive neither a match nor a conflict.
- Cover genuine mismatches, mixed dimensions, missing units and the brand and product evidence required for a size bonus.

#### Measure exact inventory correctness FROST-0004

[Evaluation](inv/evaluation.py) counts confirmed SKUs and reports unknown units separately. Expected A versus A plus an unexpected unknown yields empty missing and extra counts. [Replay assertions](tests/replay.sh) accept those counts. Review status also needs a separate check.

- Extend labels and metrics for physical counts, known SKUs, expected and unexpected unknowns, pending units, stale identities, false removals, additions, removals and manual review. Test an expected unknown, an unexpected unknown and a correct count awaiting review. Report exact inventory and intervention-free success separately.
- Check [AKS calibration](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/inv/azure.py) against labeled results. Agreement across runs and GPU allocations can preserve the same incorrect answer.

#### Define evidence retention and disk budgets FROST-0005

[Release cleanup](inv/release.py) already removes source video and segments for complete and review jobs. Inventory remaining crops, photos, failed jobs, upload manifests, database history, blobs and snapshots. Define expiration, review holds and disk-pressure behavior. Test interrupted cleanup, pending uploads, recovery and retries after expiry.

### Real-world validation

#### Label the five replay recordings FROST-0006

Label the five existing recordings as a repeatable smoke suite. Compare local Triton and both Azure profiles against ground truth. Track drift through the linked sequence. Keep labels out of inference inputs.

#### Build a real-world interaction dataset FROST-0007

Build a consented dataset targeting 100–300 SKUs and at least 1,000 real interactions across refrigerators, camera angles and lighting. Include a run of 500 consecutive interactions, near-identical variants, duplicate units, bilingual labels, occlusion, swaps, simultaneous additions and removals, and out-of-catalog products. Mark events that cannot be resolved from one view.

#### Calibrate recognition thresholds FROST-0008

Split tuning and held-out sessions by recording and refrigerator, with held-out products where appropriate. Calibrate [fusion](inv/nodes/fusion.py) thresholds and bonuses and the [re-identification](inv/nodes/spatial.py) threshold. Report errors by scenario, sample counts, uncertainty and confidence reliability. Treat confidence categories as heuristics until calibrated.

#### Agree on acceptance criteria FROST-0009

Agree on acceptance criteria before evaluating the held-out set. The audit proposes the following targets. These are unvalidated proposals, not measured results.

| Metric | Proposed target |
| --- | --- |
| Known SKU precision / recall | ≥99% / ≥95% |
| Addition / removal detection | ≥98% each |
| Unknown units assigned an incorrect SKU | <1% |
| Exact inventory after each session | ≥95% |
| Sessions requiring manual intervention | <5% |
| p95 door close to final inventory at camera pace | <3 seconds |
| Lost finalized updates | 0 |
| Continuous endurance test | 30 days |

Define denominators and false-positive limits for event detection. Report both assisted and unassisted runs. Keep raw timings in ignored results files.

### Reliability, security and recovery

#### Test failure recovery FROST-0010

Inject power loss, process termination, repeated worker failures, GPU exhaustion, full disks, malformed media, camera disconnects and interrupted uploads. Verify recovery across provisional and final writes, duplicate retries and thousands of successive updates.

#### Verify backup restoration and endurance FROST-0011

Restore SQLite and the AKS inventory disk from backups into an isolated environment. Verify corrections, session ordering, inventory history and credential rotation. Monitor disk growth, queue age, failed sessions, restarts and lost or duplicate updates during the endurance run.

#### Validate AKS controls on a live cluster FROST-0012

Verify the [AKS security checklist](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/docs/azure-security.md) on a disposable cluster. Test actual network isolation, workload permissions, audit delivery, GPU registration, pod loss, scaling and idle shutdown. Exercise both live input modes. The pipeline remains a single writer on one disk.

#### Review camera and inference transport security FROST-0013

Keep unauthenticated RTSP on trusted private links. Verify TLS and authentication for segment uploads, limit plain HTTP exposure and review media decoder isolation, dependency updates and resource limits. Document the trust boundary for internal inference HTTP before wider deployment.

### Performance and hardware

#### Measure gallery scaling FROST-0014

[Visual retrieval](inv/nodes/visual.py) scores every reference and fully sorts before selecting distinct SKUs. The inspected `L-fp16.npz` gallery held 1,024-dimensional FP32 vectors. [Indexing](inv/index.py) requires reference images. Report photo coverage separately from metadata coverage.

- Compare exact partial selection with full sorting at realistic sizes. Preserve top-k distinct SKUs with multiple photos per SKU, ties and small galleries. Consider compressed storage or approximate search only after measuring memory, retrieval recall and end-to-end accuracy.

#### Profile resource use and cost FROST-0015

Profile per-stage throughput, queues, peak VRAM, sustained RAM, storage and energy. Compare local inference, Triton and AKS at equivalent outputs. Use real-time replay for post-close latency and accelerated replay for throughput and cost. Include startup, idle and scale-down in actual per-suite billing.

#### Validate 4K60 capture and Jetson execution FROST-0016

Verify sustained 4K60 capture, decode and sampled recognition separately on target hardware. Test Jetson GPU execution directly. Measure each model's contribution before adding TensorRT, training a specialized detector or removing stages.

### Documentation

#### Convert documentation to OKF FROST-0017

Follow the [Open Knowledge Format (OKF) guidance](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing?hl=en). Cover `README.md`, `SETUP.md` and the guides in `docs/`. Add YAML frontmatter and cross-links following the OKF specification. Validate the metadata and links, and confirm the guides remain readable on GitHub.

## Verification scope

The audit covered `main` at `105cf76` (0.13.6). Rechecked on `feat/azure-aks` at `35df059` (0.14.0). The audit findings concern code shared by both revisions. The issues in FROST-0001 through FROST-0004 were reproduced with synthetic inputs. The gallery finding was verified in code and against a local index. Its impact at scale remains unmeasured.

[Main CI](https://github.com/cadieuxpaquinr/frost-ai/actions/runs/52893188604) and [branch CI](https://github.com/cadieuxpaquinr/frost-ai/actions/runs/52895015653) passed on Linux x64 and ARM64. [Simulated replay](tests/sim.yaml) substitutes detector and visual workers. The [CPU model smoke test](tools/model_smoke.py) uses generated packages. These checks establish integration coverage. Field accuracy, sustained hardware performance, disaster recovery and live AKS behavior remain open.
