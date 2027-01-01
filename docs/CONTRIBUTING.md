---
type: guide
title: "Local development"
description: "Develop and test changes in isolated storage."
---

# Local development

Start a short-lived branch from `main`. Use a `feature/`, `fix/`, `experiment/` or `docs/` prefix. Keep local media, environments, model weights, credentials and generated results out of Git.

## Change behavior and documentation together

Update the relevant guide when a change affects users or invalidates an explanation. Follow the [technical writing rules](rules.md#technical-writing) and run the [documentation checks](validation/documentation.md). For a documented defect, preserve the reproduction and [record the verified fix](rules.md#issue-records).

Stage reviewed files explicitly. Commit one behavior at a time with related tests and a conventional subject.

## Verify changes

Use an isolated storage ID for each experiment. Compare model changes against the same videos and catalog revision. Report visual evidence separately from human labels.

Run the unit suite and the relevant integration tests from the workspace root before merging.

```shell
.venv/bin/python -m unittest discover -s tests
bash tests/replay.sh
bash tests/live.sh
```

The unit suite should report `OK`. Check skipped tests for unverified dependencies. The integration scripts exit successfully when their assertions pass. See the [replay procedure](validation/replay.md) for the limits of the fixture.

Fast-forward `main` when possible and retain individual commits. Tag validated milestones.

## Licensing

Source contributions use [AGPL-3.0-only](../LICENSE). When adding third-party material, preserve upstream notices and update the [third-party notices](reference/third-party-notices.md).

## Definition of Done

Before marking an item Done, check each acceptance criterion against a recorded result. Apply every relevant row in addition to the [merge checks](#verify-changes).

| Change | Required evidence |
| --- | --- |
| Documentation or policy | Run the documentation checks. Verify instructions against the source and exercise decisions with concrete examples. |
| Behavior or bug fix | Check the expected result and error paths. For a defect, reproduce it on the affected revision and add a regression test. |
| Storage or recovery | Interrupt an isolated workload, reopen the store and verify ordering, durability and retry behavior. |
| Security or deployment | Check allowed and denied behavior at the relevant boundary. Verify deployment claims in the target environment. |
| Recognition or performance | Compare equivalent inputs against a baseline. Verify output quality with independent labels for accuracy claims. Report relative performance and keep raw timings in ignored files. |
| Hardware | Exercise the claimed path on the named device and verify which backend ran. |

Record the revision, conditions, repeatable checks, outcomes and limitations in the document linked from [TODO.md](../TODO.md). Update affected guides and follow the [issue rules](rules.md#issue-records) for fixes. Explain which criteria any skipped checks affect.

Keep the item In progress if work remains. Use Blocked when a specific dependency prevents completion and record what would unblock it. You can merge verified partial work while keeping the item open. Once all criteria pass, follow the [backlog closure rules](../TODO.md#rules).

### FROST-0019

At `da160d5`, the backlog required a verified outcome without explaining how to handle skipped checks. The policy above makes closure depend on the scope of each claim.

Review of `487315a` confirmed two closure decisions. The [quantity fix](issues/frost-0003-package-quantities.md) meets the rule because the regression exercises both equivalent and conflicting inputs. The [Jetson check](validation/performance.md#frost-0016) remains open because CPU tests cannot verify device execution. The documentation checks, unit suite, replay and live simulation passed. Skipped GPU and media backend checks do not affect these policy examples.
