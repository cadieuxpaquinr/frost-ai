# AKS security checklist

Reviewed December 30, 2026. These controls describe the deployment templates. Validate the running cluster separately.

## Provisioning and migration

- Set FROST_AZURE_ADMIN_GROUP to the object ID of a dedicated Microsoft Entra security group. Verify membership and a second recovery administrator before provisioning. Use MFA and time-limited membership. Limit role assignment and cluster administration to trusted operators. Anyone who can create pods or use exec in the FROST namespace can potentially access camera data and workload credentials.
- Set FROST_AZURE_API_CIDRS to comma-separated public IPv4 egress networks for administrators and deployment runners. Prefer individual /32 addresses. This is distinct from the private cameraCIDR. The API endpoint remains public with an allowlist. Sites requiring a private control plane need private DNS and routing configured separately.
- Local AKS accounts are disabled. The CLI uses kubelogin and the current Azure CLI session. Use `az account show` to check tenant and subscription. Keep the generated kubeconfig private. The cluster uses Microsoft Entra authentication with Kubernetes RBAC. The designated admin group gets cluster-wide privileges.
- Before updating an existing cluster, verify its current identity integration and authorized IPs. Plan access changes with a second administrator, keep a recovery path through Azure Resource Manager, and test the new access before revoking the old path. Rotate any previously issued local admin certificates as part of migration. Review the [local account instructions](https://learn.microsoft.com/en-us/azure/aks/manage-local-accounts-managed-azure-ad). A Helm upgrade alone does not migrate cluster settings.
- The CLI enables Kubernetes patch updates and NodeImage upgrades on provision. Plan supported minor upgrades separately. Check for patches after restarting a stopped cluster. A single inventory owner can be interrupted during node maintenance. Schedule upgrades outside capture sessions and test disk recovery.

## Verification on AKS

Use the isolated KUBECONFIG described in [operations](azure-operations.md). Verify the subscription, tenant and cluster before running these read-only checks.

```sh
az aks show -g "$FROST_AZURE_NAME-compute" -n "$FROST_AZURE_NAME" \
  --query '{version:currentKubernetesVersion,localDisabled:disableLocalAccounts,entra:aadProfile.managed,ranges:apiServerAccessProfile.authorizedIpRanges,updates:autoUpgradeProfile}'
kubectl get nodes -o wide
kubectl get ns frost --show-labels
kubectl -n frost get networkpolicy
kubectl auth can-i list endpointslices.discovery.k8s.io -n frost --as=system:serviceaccount:frost:frost
kubectl auth can-i list secrets -n frost --as=system:serviceaccount:frost:frost
kubectl auth can-i create pods -n frost --as=system:serviceaccount:frost:frost
```

Expect yes only for EndpointSlice listing. Confirm restricted pod admission and that the network policy engine enforces both directions. Verify camera connectivity from the authorized subnet, KEDA metrics and idle shutdown in a disposable benchmark environment.

Inference pods have no outbound connections and use read-only root filesystems with bounded temporary storage. Return traffic is allowed. The pipeline pod can reach model pods, CoreDNS and HTTPS destinations outside IPv4 link-local ranges. This blocks direct Azure metadata access. HTTPS remains broader than a domain allowlist because Kubernetes network policies cannot select Azure identity and management endpoints by DNS name. For stricter environments configure a managed firewall or equivalent egress controls. Network policy is additive, so review other policies in the namespace. This chart targets IPv4 AKS with CoreDNS. In-cluster inference uses unencrypted HTTP. Use a transport security layer if the cluster network is outside the trust boundary.

Administrative audit events and guard logs go to a dedicated Log Analytics workspace in the data group. Review access to it separately from registry and blob permissions. Verify event arrival after deployment and configure alerts for unexpected RBAC changes, failed logins and disabled diagnostics. Administrative auditing excludes routine reads. Select full audit logging separately when read visibility is required, considering sensitive data and ingestion costs.

## Evidence and update checks

- The [Kubernetes cluster security guide](https://kubernetes.io/docs/tasks/administer-cluster/securing-a-cluster/) and [joint NSA/CISA hardening guidance, version 1.2](https://media.defense.gov/2022/Aug/29/2003066362/-1/-1/0/CTR_KUBERNETES_HARDENING_GUIDANCE_1.2_20220829.PDF) inform the access, process isolation, network and logging checks.
- Microsoft's [AKS automatic upgrade guidance](https://learn.microsoft.com/en-us/azure/aks/auto-upgrade-cluster) was updated November 18, 2026. Check the active channel and supported minor versions after deployment.
- The December 8, 2026 upstream advisories for [kube-apiserver](https://discuss.kubernetes.io/t/security-advisory-cve-2026-124275-kube-apiserver-remote-code-execution-via-data-race/35804) and [kube-controller-manager](https://discuss.kubernetes.io/t/security-advisory-cve-2026-126533-crafted-owner-references-can-disclose-the-garbage-collectors-service-account-token/35805) list fixes in 1.35.12, 1.36.8 and 1.37.4 for those branches. Verify AKS servicing and backports for the deployed version. An update setting alone does not prove remediation.
- The [Kubernetes 1.38 release announcement](https://kubernetes.io/blog/2026/12/16/kubernetes-v1-38-release/) describes stricter IP validation. The chart rejects ambiguous camera networks before submission, including on older control planes.
- For AKS-specific controls see [API authorized ranges](https://learn.microsoft.com/en-us/azure/aks/api-server-authorized-ip-ranges), [Microsoft Entra integration](https://learn.microsoft.com/en-us/azure/aks/entra-id-control-plane-authentication), [metadata isolation](https://learn.microsoft.com/en-us/azure/aks/operator-best-practices-cluster-security) and [supported diagnostic categories](https://learn.microsoft.com/en-us/azure/azure-monitor/reference/supported-logs/microsoft-containerservice-managedclusters-logs).
