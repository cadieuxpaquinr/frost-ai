---
type: policy
title: "Documentation rules"
description: "Maintain the OKF bundle and record verified fixes."
---

# Documentation rules

The [documentation index](index.md) is the root of the [Open Knowledge Format 0.3 bundle](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md). Run project commands from the repository root.

- Put each guide or issue in the directory for its topic. Start each page with YAML frontmatter containing `type`, `title` and a one-sentence `description`. Use relative Markdown links. List each new page in its directory's `index.md`. Only the bundle root index has frontmatter among indexes.
- Keep task order and status in [TODO.md](../TODO.md). Keep findings, reproduction steps, decisions and verification evidence here. Use the same FROST ID in both places.
- For a reported defect, distinguish observed behavior from the proposed change. After verifying a fix, replace the open marker with **Fixed on YYYY/MM/DD in commit `<short hash>`.** Use the fixing commit's date and abbreviated Git hash. Include the regression check and outcome. Preserve the original reproduction.
- Keep proposed targets separate from results. Store measured timings outside Git.
