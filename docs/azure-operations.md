# Azure operations

Use a dedicated subscription resource group pair. Set FROST_AZURE_NAME to a globally unique lowercase alphanumeric name starting with a letter (5–23 characters). It names the AKS cluster, registry and storage account. The commands assume permission to provision compute, register identities, assign roles, push to ACR and read/write blobs. Grant the operator Storage Blob Data Contributor on the created account before staging. Install the Azure CLI Bicep component and kubelogin first. Read the [security and migration checklist](azure-security.md) before provisioning. The CLI writes an isolated kubeconfig under ignored results/azure. Protect that directory.

```sh
export FROST_AZURE_NAME=myuniquefrostname
export FROST_AZURE_ADMIN_GROUP='<Entra security group object ID>'
export FROST_AZURE_API_CIDRS='<public administrator egress address>/32'
./inventory azure cost --profile cheap
./inventory azure provision
./inventory azure build
./inventory azure start --profile cheap
./inventory azure stage
./inventory azure status
./inventory azure benchmark --profile cheap --runs 10 --mode accelerated
```

Provisioning starts billing immediately. It creates NAME-data and NAME-compute. Keep unrelated resources out of both groups. Build uses the exported detector and visual repositories in ~/nvidia/models (override FROST_MODELS), local small OCR weights and hand task. Stage uploads the five MOV files and state/fridge/index/L-fp16.npz to a private blob container and copies the same inputs to the release disk. Run stage once before benchmarking. Rebuild images after code changes and roll deployments to new immutable tags. For deployment outside the CLI use the matching profile values file under deploy/azure/chart.

```sh
export KUBECONFIG="$PWD/results/azure/$FROST_AZURE_NAME.kube"
kubectl -n frost port-forward deployment/frost 22330:22330 22331:22331
```

Use localhost, login frost and the corresponding .local-profiles/web.key or dev-web.key inside the pipeline container. Treat port forwarding as administrator access. For startup failures inspect pod events, the broker logs, NVIDIA device plugin availability, quota, image pull access and model readiness. Insufficient capacity can prevent restarting a stopped cluster. Wait for AKS stop to fully settle before restarting.

Cheap stops after a CLI batch. Optimal stops after 15 idle minutes. The in-cluster workload identity can only request cluster stop through its custom role. The file-mode safeguard checks the release queue and replay lock, with a 30 minute backstop for cheap. It requires a healthy running server and Azure identity. Always check status after failures. Use `./inventory azure stop` to stop an idle benchmark deployment. Live deployments use the chart directly and do not enroll in automatic shutdown. Never repurpose a production cluster for benchmarks.

`./inventory azure destroy --keep-data` stops the benchmark cluster, snapshots the inventory disk into NAME-data, then asks Azure CLI to delete the entire NAME-compute group. The snapshot, registry and blobs continue billing. Restore the snapshot to a managed disk and prebind the inventory PVC before starting a replacement. Keep the storage path and gallery consistent. Rotate credentials after a restore.

## Kubernetes deployment checks

The chart follows the Kubernetes [configuration guide](https://kubernetes.io/blog/2025/11/25/configuration-good-practices/), [cluster setup practices](https://kubernetes.io/docs/setup/best-practices/) and [operations tasks](https://kubernetes.io/docs/tasks/). Keep one release in a dedicated namespace. Provisioning creates a new frost namespace with the Restricted Pod Security Standard. For an existing namespace, review workloads and run the server dry run before applying the policy. The GPU device plugin stays in kube-system.

```sh
kubectl apply --dry-run=server -f deploy/azure/namespace.yaml
kubectl get nodes -L agentpool,topology.kubernetes.io/zone
kubectl -n frost get pods -l app.kubernetes.io/instance=frost -o wide
kubectl -n frost get scaledobjects,hpa,resourcequota
kubectl -n frost get events --sort-by=.lastTimestamp
```

Rebuild and push the images before upgrading an older deployment. The pipeline image must include inv.aks_health. The Azure CLI workflow reads the ACR manifest digests once per invocation, so the operator needs registry read access. For direct Helm deployments set digests.pipeline, digests.detect and digests.visual together to pin artifacts. Without them the chart uses the explicit tag. Pin the same pipeline digest for OCR. Keep any local values containing deployment-specific identifiers outside source control.

The broker alone mounts the rotating Kubernetes API token for EndpointSlice discovery. Only the file-mode pipeline uses the Azure identity for idle shutdown. The metrics service admits traffic from kube-system, the namespace used by managed AKS KEDA. Adapt that rule before using another KEDA namespace. Live traffic retains the camera source address through the internal load balancer. Allow only the camera subnet. Do not probe the single-publisher RTSP listener.

Startup allows model warm-up before release preflight. Readiness requires all three model roles and the local control listener. Liveness checks the local servers independently, so losing an inference endpoint does not restart the pipeline. Inspect the broker logs and EndpointSlices if readiness fails. Memory limits are initial budgets. Check peak usage and OOM events with representative clips before production. CPU requests reserve scheduling capacity and allow burst processing.

KEDA owns model replicas during normal operation. Switching from an older chart or fixed calibration can temporarily reduce counts while the autoscaler takes control. Upgrade between sessions. The CLI waits for the requested warm counts and Helm rolls back failed upgrades. The separate capacity check after Helm returns can time out independently. Inspect quota and placement before retrying. Scheduling prefers different nodes and zones where available. This is a single-writer service with one Azure Disk and no multi-zone availability guarantee.

The replay command submits finite work to the running inventory application. The replay runner needs the pod-local broker and the same inventory filesystem. Keep the runner in that pod to preserve the existing lock and storage ownership.

### Offline checks

```sh
helm lint --strict deploy/azure/chart -f deploy/azure/chart/optimal.yaml
PYTHONPATH=tests .venv/bin/python -m unittest test_kubernetes
bash tests/aks_smoke.sh
```

The Helm tests exercise both presets, fixed and autoscaled workloads, camera exposure, credentials, resource settings and probes. Cluster-side validation still requires the installed KEDA CRDs, identity webhook, device plugin and networking implementation.
