# Calibrating FROST

Stage the five clips as described in [operations](azure-operations.md). The suite uses two independent starts and one linked sequence (0885 through 0887). Every run uses isolated development storage. Confirm expected products against the local Triton run before adopting recommendations.

```sh
./inventory azure benchmark --profile optimal --mode realtime --runs 5
./inventory azure benchmark --profile optimal --mode accelerated --runs 5
./inventory azure calibrate --profile cheap --runs 5
./inventory azure calibrate --profile optimal --runs 5
./inventory azure compare
./inventory azure start --profile optimal --tuned
```

A sweep holds each GPU distribution fixed and uses the profile OCR ceiling. It runs both modes for each pair. The first pair supplies the output reference. Verify SKU state, review flags and changes. A mismatch between modes or repetitions stops calibration. Configurations exceeding 1.5 times total media duration at source pace are excluded as a backlog guard. Cheap ranks accelerated compute plus amortized deployment time. Optimal favors the smallest GPU count within 2.5% of the best p95 post-close result, breaking ties by accelerated elapsed time. The recommendation changes the warm distribution only with --tuned. Calibration is billable and may require 15 combinations per mode. Include enough repetitions to reduce node startup noise.

Keep raw JSON under ignored results/azure, never in release notes or commits. Rerun after workload, model, hardware or pricing changes. Compare only equivalent outputs. Check both setup and sustained utilization before raising ceilings.

## Offline transport test

With the local model files and gallery installed, run `bash tests/aks_smoke.sh`. Set FROST_TEST_VIDEOS=1 to include the five camera clips. The CPU container runs with no external network and synthetic detection, embedding and OCR responses. This checks model routing and the replay workflow. It cannot establish product accuracy or predict GPU performance.
