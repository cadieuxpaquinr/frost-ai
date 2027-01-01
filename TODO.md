# FROST engineering backlog

## Rules

- **Add** the next sequential `FROST-NNNN` ID. Add a heading under the relevant category in [Items](#items). Append the item to the status list and insert it in the priority list. Never reuse IDs or reorder the status list.
- **Describe** the problem and intended outcome in one or two sentences. Link both lists to the item. Under its description, link the relevant [documentation](docs/index.md) or write **No doc yet**. Keep findings, plans, blockers and verification evidence in `docs/` under the [documentation rules](docs/rules.md).
- **Work from the top.** Complete the highest available item first when practical. Skip blocked items. Reorder and renumber priorities when plans change.
- **Defer** by moving the item to the bottom and marking it Deprioritized. When resuming, restore its previous progress and assign a new priority.
- **Close** after applying the [Definition of Done](docs/CONTRIBUTING.md#definition-of-done). Finish by recording the outcome in the linked document, updating the status and removing the priority entry. Retain the status row and item description. Reopen with the same ID and restore the priority entry.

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

- [Items](#items)
  - [Inventory correctness](#inventory-correctness)
  - [Storage and retention](#storage-and-retention)
  - [Real-world validation](#real-world-validation)
  - [Reliability and security](#reliability-and-security)
  - [Performance and hardware](#performance-and-hardware)
  - [Documentation and tooling](#documentation-and-tooling)

## Status list

1. [Prevent incorrect SKU restoration FROST-0001](#prevent-incorrect-sku-restoration-frost-0001) — Done
2. [Bound inventory snapshot growth FROST-0002](#bound-inventory-snapshot-growth-frost-0002) — Done
3. [Normalize package quantities FROST-0003](#normalize-package-quantities-frost-0003) — Done
4. [Measure exact inventory correctness FROST-0004](#measure-exact-inventory-correctness-frost-0004) — Done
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
17. [Convert documentation to OKF FROST-0017](#convert-documentation-to-okf-frost-0017) — Done
18. [Define and add a Git pre-commit check FROST-0018](#define-and-add-a-git-pre-commit-check-frost-0018) — Open
19. [Establish the Definition of Done FROST-0019](#establish-the-definition-of-done-frost-0019) — In progress

## Priority list

1. [Define and add a Git pre-commit check FROST-0018](#define-and-add-a-git-pre-commit-check-frost-0018)
2. [Establish the Definition of Done FROST-0019](#establish-the-definition-of-done-frost-0019)
3. [Define evidence retention and disk budgets FROST-0005](#define-evidence-retention-and-disk-budgets-frost-0005)
4. [Label the five replay recordings FROST-0006](#label-the-five-replay-recordings-frost-0006)
5. [Build a real-world interaction dataset FROST-0007](#build-a-real-world-interaction-dataset-frost-0007)
6. [Agree on acceptance criteria FROST-0009](#agree-on-acceptance-criteria-frost-0009)
7. [Calibrate recognition thresholds FROST-0008](#calibrate-recognition-thresholds-frost-0008)
8. [Test failure recovery FROST-0010](#test-failure-recovery-frost-0010)
9. [Verify backup restoration and endurance FROST-0011](#verify-backup-restoration-and-endurance-frost-0011)
10. [Validate AKS controls on a live cluster FROST-0012](#validate-aks-controls-on-a-live-cluster-frost-0012)
11. [Review camera and inference transport security FROST-0013](#review-camera-and-inference-transport-security-frost-0013)
12. [Measure gallery scaling FROST-0014](#measure-gallery-scaling-frost-0014)
13. [Profile resource use and cost FROST-0015](#profile-resource-use-and-cost-frost-0015)
14. [Validate 4K60 capture and Jetson execution FROST-0016](#validate-4k60-capture-and-jetson-execution-frost-0016)

## Items

### Inventory correctness

#### Prevent incorrect SKU restoration FROST-0001

Prevent a new product in the same position from inheriting the previous SKU when tracking rejects the match. Keep the identity unresolved until there is supporting evidence.

[Reproduction](docs/issues/frost-0001-sku-restoration.md) · [Acceptance criteria](docs/issues/frost-0001-sku-restoration.md#acceptance-criteria) · [Spatial tracking](docs/reference/recognition.md#spatial-tracking)

#### Bound inventory snapshot growth FROST-0002

Stop copying removed units into every new inventory snapshot. Preserve correction history and verify that repeated replacements leave active storage bounded.

[Growth test](docs/issues/frost-0002-snapshot-growth.md) · [Retention plan](docs/validation/reliability.md#frost-0005)

#### Normalize package quantities FROST-0003

Recognize equivalent package sizes across French and English decimal formats and metric units. Preserve genuine quantity conflicts when ranking SKUs.

[Quantity examples](docs/issues/frost-0003-package-quantities.md) · [Recognition settings](docs/reference/recognition.md#recognition-settings)

#### Measure exact inventory correctness FROST-0004

Report unexpected units and manual review separately from SKU counts so a correct SKU tally cannot hide a wrong inventory.

[Evaluation issue](docs/issues/frost-0004-inventory-evaluation.md) · [Replay procedure](docs/validation/replay.md)

### Storage and retention

#### Define evidence retention and disk budgets FROST-0005

Decide how long to retain recordings, crops, photos, snapshots and failed uploads. Define safe cleanup when storage runs low or a review is pending.

[Retention plan](docs/validation/reliability.md#frost-0005) · [Product photos](docs/operation/web.md#photos-and-identification)

### Real-world validation

#### Label the five replay recordings FROST-0006

Record expected inventory and changes for each of the five clips. Compare results across profiles and check whether errors carry into later sessions.

[Labeling plan](docs/validation/field.md#frost-0006) · [Replay procedure](docs/validation/replay.md)

#### Build a real-world interaction dataset FROST-0007

Collect consented door sessions across refrigerators, lighting conditions and product variants. Mark ambiguous events and include products missing from the catalog.

[Dataset scope](docs/validation/field.md#frost-0007) · [Validation guides](docs/validation/index.md)

#### Calibrate recognition thresholds FROST-0008

Use labeled examples to tune SKU selection and object re-identification. Evaluate the thresholds on separate recordings to measure how well they generalize.

[Calibration plan](docs/validation/field.md#frost-0008) · [Recognition reference](docs/reference/recognition.md)

#### Agree on acceptance criteria FROST-0009

Define how to score inventory accuracy, missed changes, manual intervention and post-close latency before evaluating held-out sessions.

[Proposed targets](docs/validation/field.md#frost-0009) · [Audit scope](docs/validation/audit.md)

### Reliability and security

#### Test failure recovery FROST-0010

Interrupt capture, inference and inventory writes under controlled conditions. Check that recovery and retries preserve every finalized update exactly once.

[Failure scenarios](docs/validation/reliability.md#frost-0010) · [Server recovery](docs/operation/server.md#access-and-recovery)

#### Verify backup restoration and endurance FROST-0011

Restore inventory backups in isolation and verify corrections and session order. Run an extended workload to detect storage growth or lost updates.

[Recovery plan](docs/validation/reliability.md#frost-0011) · [Acceptance criteria](docs/validation/field.md#frost-0009)

#### Validate AKS controls on a live cluster FROST-0012

Exercise access controls, networking, GPU scheduling, scaling and idle shutdown on a disposable cluster using the AKS branch.

[Cluster checks](docs/validation/reliability.md#frost-0012) · [AKS security checklist](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/docs/azure-security.md)

#### Review camera and inference transport security FROST-0013

Identify which camera and inference connections require trusted networks. Verify authentication, encryption and decoder isolation before expanding access.

[Transport review](docs/validation/reliability.md#frost-0013) · [Server access](docs/operation/server.md#access-and-recovery)

### Performance and hardware

#### Measure gallery scaling FROST-0014

Measure the cost of searching larger photo galleries. Compare faster selection methods against full sorting while preserving the best distinct SKU matches.

[Gallery experiments](docs/validation/performance.md#frost-0014) · [Catalog](docs/reference/recognition.md#catalog)

#### Profile resource use and cost FROST-0015

Compare local, Triton and AKS runs with equivalent inventory results. Identify bottlenecks and include startup and idle capacity in the cost per suite.

[Profiling plan](docs/validation/performance.md#frost-0015) · [Triton setup](docs/setup/triton.md)

#### Validate 4K60 capture and Jetson execution FROST-0016

Test sustained 4K60 capture, decoding and sampled recognition separately. Verify GPU execution on a physical Jetson.

[Hardware checks](docs/validation/performance.md#frost-0016) · [ARM64 setup](docs/setup/arm64.md)

### Documentation and tooling

#### Convert documentation to OKF FROST-0017

Organize the guides into a searchable OKF bundle with metadata, indexes and checked links. Keep audit evidence outside the task register.

[Migration record](docs/validation/documentation.md#frost-0017) · [Documentation index](docs/index.md)

#### Define and add a Git pre-commit check FROST-0018

Decide which checks should run on staged changes and which failures should stop a commit. Add a Git hook that explains how to resolve failures.

**No doc yet**

#### Establish the Definition of Done FROST-0019

Define what must be verified before marking a backlog item Done. Specify which tests, documentation updates and verification evidence each type of change requires.

[Completion policy](docs/CONTRIBUTING.md#frost-0019)
