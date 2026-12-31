# AKS deployment

Read [profile selection](azure-profiles.md) first. Use a dedicated AKS cluster and a single release in namespace frost. Review the [security checklist](azure-security.md). Install Azure CLI, kubelogin, kubectl, Helm 3, Docker and Bicep, sign in and select the intended subscription. Check Canada Central NCasT4_v3 quota for the profile ceiling, CPU quota, and availability before creation.

The infrastructure templates separate persistent registry and private blobs from disposable compute. The cluster uses Azure network policy, a tainted autoscaling GPU pool and KEDA. Only the scheduler needs read access to EndpointSlices. Inference services accept traffic from the pipeline pod. Keep the namespace restricted to trusted administrators. Model images each contain one exported TorchScript graph on logical device 0. Review THIRD_PARTY_NOTICES.md before building.

Use the same model exports and FP16 gallery as local Triton. Never upload the entire checkout or a state directory. Keep credentials out of Helm values and images. Use private administrative port forwarding for the GUI and dev gui. Keep authentication enabled.

## Camera input

Select one input per release. For live modes set Helm cameraCIDR to the private camera subnet routed over VPN. With input=push send one RTSP/TCP connection per door cycle to the internal service on port 8554 at /inventory. Disconnection closes the session. Never expose RTSP to the internet.

With input=segments install a Kubernetes TLS secret named frost-tls with a certificate valid for the private load balancer IP. Use the control password in .local-profiles/control.key as FROST_EDGE_PASSWORD on the edge. Store one door cycle per private spool folder. Publish H.264 or HEVC Matroska segments atomically, numbered 0000000.mkv onward, each up to 64 MiB. Create a closed marker only after the final rename.

```sh
.venv/bin/python -m inv.segments /path/to/spool/session https://10.0.0.4:22332
```

The sender persists upload.id and retries failures. Run again with the same folder after an outage. Keep files until acknowledged. The receiver deduplicates by session, sequence and SHA-256, rejects gaps and requires an explicit empty close request. In this mode the control listener requires TLS. Use HTTPS clients with the trusted CA and IP address.

Follow [operations](azure-operations.md) for provisioning and teardown, [benchmarking](azure-benchmarks.md) for calibration and [costs](azure-costs.md) for the billing model.
