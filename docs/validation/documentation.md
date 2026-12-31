---
type: runbook
title: Documentation checks
description: Validate the OKF bundle, local links and engineering backlog.
---

# Documentation checks

Run the documentation tests from the repository root after [installing dependencies](../setup/install.md#2-install).

```shell
.venv/bin/python -m unittest discover -s tests -p test_documentation.py
```

Expect `OK`. For a failure, use the page, link or task named by the test to locate the mismatch. Follow the [documentation rules](../rules.md) when correcting it.

The checks cover OKF metadata, index coverage, local links, backlog entries, fenced code labels and shell prompts. For issue records, they check the resolution marker and date format. Verify the fixing commit against Git history during review.

Inspect the rendered headings, tables and code blocks. Follow links to the relevant implementation and check the examples against the stated profile. Record any hardware or service required for checks you could not run.

## FROST-0017

**Converted on 2026/12/30 in commit `9580d57`.** The [README](../README.md), [setup guide](../setup/install.md) and supporting guides moved into the [OKF bundle](../index.md). The [OKF introduction](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing?hl=en) explains the format.

The conversion passed checks for metadata, index coverage, local links, heading anchors and the package README path.
