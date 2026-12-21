# Web apps

Run `.venv/bin/python -m inv.web` from the project root. Open [Home](http://127.0.0.1:22330/) and tap **Inventory** to see confirmed units, including manually named containers. Tap the red × on a row and confirm **Remove** to remove that unit. Other units of the same product stay in inventory. The app refreshes automatically.

Open the [development dashboard](http://127.0.0.1:22331/) to run videos through the Triton profile. Start Triton and set `development.gallery` to your FP16 index or export `FROST_GALLERY`. Development replays use fresh storage separate from the end-user inventory.

- **Run full pipeline** replays IMG_0883.mov and IMG_0884.mov separately, then IMG_0885.mov through IMG_0887.mov as one linked inventory.
- **Run video** starts a new inventory from the selected recording. **Upload video** adds a MOV, MP4, MKV or WebM file to the development library.
- **Latest view** follows the latest analyzed image. Numbered boxes correspond to SKU labels beside the image. Amber dashed boxes show inferred occlusions. Pick a completed clip to inspect its final scene. Tap an image to enlarge it.

Each inference row shows every configured slot and a limited preview of waiting inputs. Bright tiles are active, dim tiles retain the last input. Live throughput counts completed requests in the preceding second. Each stage’s mean excludes seconds with zero completed requests. CPU OCR counts complete crop jobs. The GPU OCR backend exposes separate crop, text detection and text recognition queues.

| Environment variable | Default | Purpose |
|---|---|---|
| `FROST_WEB_ENABLED` | true | Inventory GUI |
| `FROST_WEB_PORT` | 22330 | Inventory port |
| `FROST_DEV_WEB_ENABLED` | true | Development GUI |
| `FROST_DEV_WEB_PORT` | 22331 | Development port |
| `FROST_DEV_QUEUE_PREVIEW` | 4 | Number of waiting thumbnails per stage. Zero shows counts only |
| `FROST_DEV_UPLOAD_MB` | 1024 | Per-file upload limit in MiB |
| `FROST_DEV_VIDEOS` | photos/custom | Local source video directory |
| `FROST_DEV_STATE` | state/development | Development uploads, snapshots, event logs and images |
| `FROST_WEB_HOST` | 127.0.0.1 | Bind address for both listeners |
| `FROST_STATE` | state | State directory |
| `FROST_STORAGE` | fridge | Storage ID under that directory |

Set either switch to `false` to disable that listener. Restart the web process after changing settings. Match the state directory and storage ID to your pipeline. Set the listeners under `user.web` and `development.web` in `config.yaml`. The table lists the corresponding temporary overrides.

For phone access on native Linux, set `FROST_WEB_HOST` to the computer’s private LAN address. With WSL2 NAT, keep the loopback default and forward each enabled port from the Windows LAN address to Windows localhost. Update forwarding and firewall rules if the ports or LAN address change. **Use only on a trusted network.** The app uses HTTP without authentication. Anyone with access to the inventory port can view and remove items. Anyone with access to the development port can upload recordings, view images and run GPU jobs. Uploaded videos and development run directories remain on disk until you remove them.
