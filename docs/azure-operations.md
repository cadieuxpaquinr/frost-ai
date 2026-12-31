# Azure operations

Use a dedicated subscription resource group pair. Set FROST_AZURE_NAME to a globally unique lowercase alphanumeric name starting with a letter (5–23 characters). It names the AKS cluster, registry and storage account. The commands assume permission to provision compute, register identities, assign roles, push to ACR and read/write blobs. Grant the operator Storage Blob Data Contributor on the created account before staging. Install the Azure CLI Bicep component first. The CLI writes an isolated kubeconfig under ignored results/azure. Protect that directory.

```sh
export FROST_AZURE_NAME=myuniquefrostname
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
