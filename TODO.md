# FROST engineering backlog

## Rules

- **Add** the next sequential `FROST-NNNN` ID. Append it to the status list and insert it in the priority list. Never reuse IDs or reorder the status list.
- **Link** the title to the relevant [documentation](docs/index.md) or put **No doc yet** before the status. Keep findings, plans, blockers and verification evidence in `docs/` under the [documentation rules](docs/rules.md).
- **Work from the top.** Complete the highest available item first when practical. Skip blocked items. Reorder and renumber priorities when plans change.
- **Defer** by moving the item to the bottom and marking it Deprioritized. When resuming, restore its previous progress and assign a new priority.
- **Close** by recording the outcome in the linked document, updating the status and removing the priority entry. Retain the status row. Reopen with the same ID and restore the priority entry.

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

## Status list

1. [Prevent incorrect SKU restoration FROST-0001](docs/issues/frost-0001-sku-restoration.md) — Open
2. [Bound inventory snapshot growth FROST-0002](docs/issues/frost-0002-snapshot-growth.md) — Open
3. [Normalize package quantities FROST-0003](docs/issues/frost-0003-package-quantities.md) — Open
4. [Measure exact inventory correctness FROST-0004](docs/issues/frost-0004-inventory-evaluation.md) — Open
5. [Define evidence retention and disk budgets FROST-0005](docs/validation/reliability.md#frost-0005) — Open
6. [Label the five replay recordings FROST-0006](docs/validation/field.md#frost-0006) — Open
7. [Build a real-world interaction dataset FROST-0007](docs/validation/field.md#frost-0007) — Open
8. [Calibrate recognition thresholds FROST-0008](docs/validation/field.md#frost-0008) — Open
9. [Agree on acceptance criteria FROST-0009](docs/validation/field.md#frost-0009) — Open
10. [Test failure recovery FROST-0010](docs/validation/reliability.md#frost-0010) — Open
11. [Verify backup restoration and endurance FROST-0011](docs/validation/reliability.md#frost-0011) — Open
12. [Validate AKS controls on a live cluster FROST-0012](docs/validation/reliability.md#frost-0012) — Open
13. [Review camera and inference transport security FROST-0013](docs/validation/reliability.md#frost-0013) — Open
14. [Measure gallery scaling FROST-0014](docs/validation/performance.md#frost-0014) — Open
15. [Profile resource use and cost FROST-0015](docs/validation/performance.md#frost-0015) — Open
16. [Validate 4K60 capture and Jetson execution FROST-0016](docs/validation/performance.md#frost-0016) — Open
17. [Convert documentation to OKF FROST-0017](docs/rules.md#frost-0017) — Done
18. Define and add a Git pre-commit check FROST-0018 — No doc yet — Open

## Priority list

1. Prevent incorrect SKU restoration FROST-0001
2. Bound inventory snapshot growth FROST-0002
3. Normalize package quantities FROST-0003
4. Measure exact inventory correctness FROST-0004
5. Define and add a Git pre-commit check FROST-0018
6. Define evidence retention and disk budgets FROST-0005
7. Label the five replay recordings FROST-0006
8. Build a real-world interaction dataset FROST-0007
9. Agree on acceptance criteria FROST-0009
10. Calibrate recognition thresholds FROST-0008
11. Test failure recovery FROST-0010
12. Verify backup restoration and endurance FROST-0011
13. Validate AKS controls on a live cluster FROST-0012
14. Review camera and inference transport security FROST-0013
15. Measure gallery scaling FROST-0014
16. Profile resource use and cost FROST-0015
17. Validate 4K60 capture and Jetson execution FROST-0016
