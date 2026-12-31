---
type: guide
title: "Local development"
description: "Develop and test changes in isolated storage."
---

# Local development

Start a short-lived feature/, fix/, experiment/ or docs/ branch from main. Stage reviewed files explicitly. Commit one behavior at a time with related tests and a conventional subject. Run the unit suite and the relevant replay before merging. Fast-forward main when possible and retain individual commits. Tag validated milestones. Keep local media, environments, model weights, credentials and generated results out of Git.

Run tests from the workspace root.

```sh
.venv/bin/python -m unittest discover -s tests
bash tests/replay.sh
bash tests/live.sh
```

Use an isolated storage ID for each experiment. Compare model changes against the same videos and catalog revision. Report visual evidence separately from human labels.

Source contributions are licensed under [AGPL-3.0-only](../LICENSE). When adding third-party material, preserve upstream notices and update [THIRD_PARTY_NOTICES.md](reference/third-party-notices.md).

See the [documentation rules](rules.md) before changing guides or closing a documented issue.
