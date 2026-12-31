# Azure profiles

Use `./inventory profile cheap` or `./inventory profile optimal` to save the client preset. Both require the matching AKS deployment. Selecting a profile alone never creates resources. Local execution remains available with `triton`.

| Setting | cheap | optimal |
|---|---|---|
| Initial detector + visual pods | 1 + 1 | 2 + 2 |
| Total GPU ceiling | 3 | 6 |
| CPU OCR range | 1–2 | 1–4 |
| Speculative crop work | limited | eager |
| Benchmark shutdown | after batch | after 15 idle minutes |

Use cheap for batch economics and optimal for interactive tuning. Both use the same FP16 models, CPU decoding and PP-OCRv6 Small. Client concurrency bounds the number of potential requests. Each ready inference pod supplies one actual slot. Live services stay online.

Replay defaults to camera pace. Set FROST_REPLAY_MODE=accelerated for file throughput tests. This removes publisher pacing while retaining timestamps, orientation and sampling. Never compare accelerated drain time with live door-close latency.
