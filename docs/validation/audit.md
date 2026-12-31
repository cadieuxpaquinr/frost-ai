---
type: report
title: "Audit scope"
description: "Distinguish reproduced issues and integration coverage from field evidence."
---

# Audit scope

The audit covered `main` at `105cf76` (0.13.6). Rechecked on `feat/azure-aks` at `35df059` (0.14.0). Azure and AKS steps in these plans apply to `feat/azure-aks` only. Local validation can proceed independently. The audit findings concern code shared by both revisions. The issues in [FROST-0001 through FROST-0004](../issues/index.md) were reproduced with synthetic inputs. The [gallery finding](performance.md#frost-0014) was verified in code and against a local index. Its impact at scale remains unmeasured.

[Main CI](https://github.com/cadieuxpaquinr/frost-ai/actions/runs/52893188604) and [branch CI](https://github.com/cadieuxpaquinr/frost-ai/actions/runs/52895015653) passed on Linux x64 and ARM64. [Simulated replay](../../tests/sim.yaml) substitutes detector and visual workers. The [CPU model smoke test](../../tools/model_smoke.py) uses generated packages. These checks establish integration coverage. Field accuracy, sustained hardware performance, disaster recovery and live AKS behavior remain open.
