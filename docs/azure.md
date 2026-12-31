# AKS deployment

Read [profile selection](azure-profiles.md) first. Use a dedicated AKS cluster and a single release in namespace frost. Install Azure CLI, kubectl, Helm 3, Docker and Bicep, sign in and select the intended subscription. Check Canada Central NCasT4_v3 quota for the profile ceiling, CPU quota, and availability before creation.

The infrastructure templates separate persistent registry and private blobs from disposable compute. The cluster uses Azure network policy, a tainted autoscaling GPU pool and KEDA. Only the scheduler needs read access to EndpointSlices. Inference services accept traffic from the pipeline pod. Keep the namespace restricted to trusted administrators. Model images each contain one exported TorchScript graph on logical device 0. Review THIRD_PARTY_NOTICES.md before building.

Use the same model exports and FP16 gallery as local Triton. Never upload the entire checkout or a state directory. Keep credentials out of Helm values and images. Use private administrative port forwarding for the GUI and dev gui. Keep authentication enabled.
