# Canada Central development budget

Reference Linux pay-as-you-go rates in CAD from the [Azure retail API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices), December 2026. Two D8as v5 nodes cost 1.0994 per hour together. Add 0.836 per allocated NC4as T4 v3 node per hour. Cheap starts at 2.7714 and can reach 3.6074. Optimal starts at 4.4434 and can reach 6.1154. Check current rates and quotas before use.

Multiply node rates by allocated hours, including startup, warm-up, scale-down delays and idle time. Divide by completed suites. Add retained disks, registry, blobs, snapshots, network, monitoring and taxes separately. The dev gui uses ready pod counts as a compute proxy. Cluster billing can exceed that estimate while capacity is pending or being released. The entire cluster can have up to six GPU nodes. Helm limits requested GPUs for each release.

Stopping AKS releases VM compute. Persistent resources still cost money. Use dedicated benchmark clusters, verify shutdown in Azure, configure subscription budget alerts and review Cost Management for actual billed amounts.

Provisioning creates a Log Analytics workspace in the data group for administrative audit and authentication events. Budget for ingestion and any applicable retention fees separately. The workspace survives compute teardown, with 30 days of configured retention. Check [Azure Monitor pricing](https://azure.microsoft.com/en-ca/pricing/details/monitor/) for current rates.
