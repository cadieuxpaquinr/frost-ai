# Web apps

Run `.venv/bin/python -m inv.web` from the project root. Open [Home](http://127.0.0.1:22330/) and tap **Inventory** to see confirmed units, including manually named containers. Tap the red × on a row and confirm **Remove** to remove that unit. Other units of the same product stay in inventory. The app refreshes automatically.

## Photos and identification

Tap an item's icon or name to see its best recent picture. FROST keeps a previous whole-item photo when a later sighting shows only part of the product. **Partial view** means there is no better photo. Tap a picture to zoom. **Find in my fridge** shows the last clear fridge frame with one box. A dashed box marks an estimated or last known position. Older inventories acquire photos as new sessions finish.

Tap the pencil to change one unit.

- **Find by code** accepts barcode digits. **Find by name** searches brands and product names, including French names without accents. Tap a result to assign its SKU and add it to recognition history. Search checks history, the local gallery and then the downloaded Canada catalog. It works offline.
- **Custom** is for leftovers and other items you want to name yourself. Confirming **Remove SKU** clears that unit's product details. The unit stays SKU-free until you explicitly select a catalog result. Other units and historical SKU records are unaffected. All items without a SKU appear last.

The gui retains selected product photos and one full fridge frame per storage. Set `settings.retain_photos` or `FROST_RETAIN_PHOTOS` to false to stop saving new gui photos. Existing evidence remains. Lower `settings.photo_overlap` or `FROST_PHOTO_OVERLAP` to classify more overlapping views as partial. Anyone with access to the inventory port can view these photos and edit identities.

## Development dashboard

Open the [development dashboard](http://127.0.0.1:22331/) to run videos through the Triton profile. Start Triton and set `development.gallery` to your FP16 index or export `FROST_GALLERY`. Development replays use fresh storage separate from the end-user inventory.

- **Run full pipeline** replays IMG_0883.mov and IMG_0884.mov separately, then IMG_0885.mov through IMG_0887.mov as one linked inventory.
- **Run video** starts a new inventory from the selected recording. **Upload video** adds a MOV, MP4, MKV or WebM file to the development library.
- **Latest view** follows the latest analyzed image. Numbered boxes correspond to SKU labels beside the image. Amber dashed boxes show inferred occlusions. Pick a completed clip to inspect its final scene. Tap an image to enlarge it.

**Database lookups** charts the whole run in stacked time intervals. Blue counts inventory history checks for barcodes and recognition candidates. Amber counts catalog barcode checks and visual similarity searches. Hits count successful code matches. These are logical searches, including in-memory lookups. A single product can trigger several checks. Runs saved before lookup tracking show no graph.

**Blur & light** appears before Hands for new runs with adaptive sampling. It shows the grayscale input used by the CPU sharpness and exposure checks. The row counts every sampled frame, including rejected frames. Exposure failures take precedence when both checks fail. Passing this check makes a frame eligible for selection. The sampler still chooses among similar frames before forwarding them to Hands. The check runs inline, so the row shows rejection counts in the queue area. Live rates can briefly exceed the configured sampling frequency as completed RTSP segments are decoded.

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
