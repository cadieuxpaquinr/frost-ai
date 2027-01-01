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

## FROST-0019

At `da160d5`, the [backlog](../TODO.md) requires a verified outcome. The merge checks above cover development workflows, but a passing fixture alone cannot establish field accuracy or hardware support. The backlog lacks a rule for deciding whether a skipped check prevents closure.

Define completion here and link it from the backlog. Cover tests, documentation and evidence by change type. Verify that the rule can distinguish a fixture-backed fix from a hardware claim with missing evidence.
