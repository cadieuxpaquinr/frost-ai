# Web apps

Run `.venv/bin/python -m inv.web` from the project root. Open [Home](http://127.0.0.1:22330/) and tap **Inventory** to see confirmed units, including manually named containers. Tap the red × on a row and confirm **Remove** to remove that unit. Other units of the same product stay in inventory. The app refreshes automatically.

## Photos and identification

Tap an item's icon or name to see its best recent picture. FROST keeps a previous whole-item photo when a later sighting shows only part of the product. **Partial view** means there is no better photo. Tap a picture to zoom. **Find in my fridge** shows the last clear fridge frame with one box. A dashed box marks an estimated or last known position. Older inventories acquire photos as new sessions finish.

Tap the pencil to change one unit.

- **Find by code** accepts barcode digits. **Find by name** searches brands and product names, including French names without accents. Tap a result to assign its SKU and add it to recognition history. Search checks history, the local gallery and then the downloaded Canada catalog. It works offline.
- **Custom** is for leftovers and other items you want to name yourself. Confirming **Remove SKU** clears that unit's product details. The unit stays SKU-free until you explicitly select a catalog result. Other units and historical SKU records are unaffected. All items without a SKU appear last.

The gui retains selected product photos and one full fridge frame per storage. Set `settings.retain_photos` or `FROST_RETAIN_PHOTOS` to false to stop saving new gui photos. Existing evidence remains. Lower `settings.photo_overlap` or `FROST_PHOTO_OVERLAP` to classify more overlapping views as partial. Anyone with access to the inventory port can view these photos and edit identities.

## Development dashboard

Open the [development dashboard](http://127.0.0.1:22331/) to follow active inference or run videos using the selected profile. Set `development.gallery` to a compatible index or export `FROST_GALLERY`. Start Triton when using the Triton profile.

**Follow active inference** shows FROST jobs from the release server, live capture or CLI. Use the source selector to pin a session or inspect the last development replay. Use the same `development.state` directory and enable the development listener for both processes. For one-off CLI replays and benchmarks, start the dashboard first. Monitoring records thumbnails and can affect benchmark performance. Temporary session files are removed when the session exits normally. Explicit trace directories and dashboard replays persist. Unrelated Triton clients do not publish FROST events.

**Post-close** accumulates time from the simulated door close through final inventory for each clip, including any replay overrun. The benchmark table separates source duration, actual capture, elapsed time and post-close time. Older traces started the clock after capture validation and can understate delays. Comparisons with those traces omit the post-close percentage.

The first row shows live and mean requests per second. The second shows latency in milliseconds for the latest successful request, the arithmetic mean and the nearest-rank 95th percentile. These durations exclude queue wait and failures.

### Reading the sampler

**Decoding** counts every frame returned by the segment decoder. One batch covers consecutive reads until the next candidate or segment boundary. Rates and latencies use batches. The backend label shows whether the sampler used CPU or NVDEC. The slot keeps the last available decoded image while the next batch runs. Hover a completed batch on the timeline for its frame count.

**Blur & light** checks candidates in adaptive mode. **Sampling** counts frames saved for downstream analysis and times color conversion and JPEG writing. Fixed mode skips the blur probe and includes OpenCV retrieval in decoding. Decode uses one slot for the ordered stream. The sampling row shows each configured writer. Total work sums measured intervals and excludes time waiting for segments, opening files, selection bookkeeping and the separate quality checks. The rows do not measure RTSP publishing or the entire sampler call.

### Desktop dashboard

The main preview stays aligned with the analyzed image. During recording, the **Live** inset shows a newer camera view without boxes. Local encoders reuse decoded frames for the inset. Direct replay, native RTSP and CSI previews follow source keyframes to limit decoding work, so a long keyframe interval can make the inset update less frequently. When the stream is unavailable, the inset stays in place and displays **no stream** on black. The inference pipeline still uses the RTSP recording.

The dashboard subscribes to changes through `/api/updates` using server-sent events. Desktop browsers use the stream’s trace revision to schedule low-priority requests to `/api/trace`. The timeline can lag behind the live slots. It catches up in pages of up to 512 completed requests, including after a run ends. During inference the browser batches changes and draws the chart when idle. Mobile layouts skip this work. Keep response buffering disabled if you put a reverse proxy in front of the dev GUI. Hidden tabs disconnect and refresh on return. A solid green border marks an occupied slot. A new input pulses both its slot and its stage, even if the work has already finished. During bursts the browser displays the latest input once per paint. The timeline retains each measured request.

FROST uses Linux inotify and process exit notifications to follow replay and external sessions. Keep the dev state directory on a local Linux filesystem that reports file changes. On WSL, use the Linux filesystem for state even if source videos live on Windows. All viewers share one event reader and one Triton readiness check every two seconds. Server state arrives in the `server` field of the same event stream. A fresh connection sends a snapshot. A changed `generation` indicates rebuilt trace history. The browser advances the clocks locally between events.

Click a numbered box or its list entry to open **Inspector** in the pipeline area. Choose another object from the menu or click **Pipeline** to return to the queues. The inspector shows retained views with frame times and detector scores, OCR text, barcode reads and ranked candidates. A selected SKU can differ from the highest visual score when tracking or other evidence affects the decision. Older clips may have only final inventory evidence.

The vertical graph shows stage activity and queue counts. A dashed reader group indicates an older trace with no recorded concurrency configuration. Click a stage to expand its slots on the timeline below the preview. Hover a request for execution and queue time, click for its input, and scroll over the chart to zoom at the pointer. Amber lines mark door close. Request spans include client waits and do not measure GPU kernel overlap.

### Benchmarks

Open [Benchmarks](http://127.0.0.1:22331/benchmarks) and choose a comparison run. The baseline menu filters to recordings with matching names, order and scenario groups. Verify that the underlying video files and starting inventory are comparable. Timing includes capture. Stage P95 excludes queue wait.

Enter expected SKU numbers per recording, repeating a barcode for each visible unit. Enter `empty` for zero packaged SKUs. Blank recordings are excluded. Scores compare finalized present units by SKU and count, excluding unknowns. Labels are saved under the development state directory and shared by matching recording groups. Export the comparison as JSON, CSV or Markdown.

**Repeat run B** uses the saved pipeline settings in a fresh development run. It reads the current files, seed database, weights and gallery, and runs the installed code. Older recordings without snapshots can still be compared. Saved configurations may contain sensitive paths and credentials. Keep the development state directory private.

### Server settings

Administration requires a loopback binding, a loopback client and a localhost or loopback address in the browser. For profile changes, restarts and [Settings](http://127.0.0.1:22331/settings), enter the developer key once per browser tab. Read it on the server with `cat .local-profiles/admin.key`. Keep the console local. Edit node commands, bind addresses, login policy, source URLs, filesystem paths and Triton endpoints on the host in `config.yaml`. The browser can still load an existing inventory through the dedicated picker. Use `./inventory profile NAME` locally to switch profiles that change host-only settings.

- Search by YAML path or field name. **Reset** removes that field’s override. **Save changes** validates and replaces the master YAML. Saved edits reformat YAML and remove comments. FROST backs up modified masters before replacement. Environment and CLI overrides retain priority.
- **New profile** saves the form, including pending changes, under `.local-profiles/`. Selecting a profile on the dashboard replaces the master using the same backup rules as `./inventory profile NAME`. A saved snapshot can also be selected with that command.
- **Load inventory** accepts an existing server folder or its `inventory.sqlite`. The dev target copies the database for each independent replay group. The GUI target changes `user.web.inventory` in standalone mode. In release mode it changes the live storage directory for the GUI and pipeline together. The new server paths take effect after restarting FROST.
- The next dev replay reads the master. Restart **FROST** for listener and release changes. The process restarts with the original arguments, including any explicit configuration file. Reconnect at the new address after a port change.
- **Triton** checks HTTP readiness. Its restart control supports the native loopback installation and runs the stop and start scripts in a fresh, private tmux server with privilege restrictions inherited from FROST. The minimal repository uses the configured detector. The full installation uses its own launcher. Check for unrelated clients before restarting a shared service.

### Replay controls

- **Run full pipeline** replays IMG_0883.mov and IMG_0884.mov separately, then IMG_0885.mov through IMG_0887.mov as one linked inventory.
- **Run video** starts a new inventory from the selected recording. **Upload video** adds a MOV, MP4, MKV or WebM file to the development library.
- **Latest view** follows the latest analyzed image. Numbered boxes correspond to SKU labels beside the image. Amber dashed boxes show inferred occlusions. Pick a completed clip to inspect its final scene. Tap an image to enlarge it.

**Database lookups** charts the whole run in stacked time intervals. Blue counts inventory history checks for barcodes and recognition candidates. Amber counts catalog barcode checks and visual similarity searches. Hits count successful code matches. These are logical searches, including in-memory lookups. A single product can trigger several checks. Runs saved before lookup tracking show no graph.

**Blur & light** appears before Hands for new runs with adaptive sampling. It shows the grayscale input and the backend for the most recent quality check. The row counts every sampled frame, including rejected frames. Exposure failures take precedence when both checks fail. Passing this check makes a frame eligible for selection. The sampler still chooses among similar frames before forwarding them to Hands. The row shows rejection counts in the queue area. Live rates can briefly exceed the configured sampling frequency as completed RTSP segments are decoded.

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
| `FROST_WEB_INVENTORY` | unset | Standalone GUI database folder |
| `FROST_WEB_GALLERY` | unset | Standalone GUI product index |
| `FROST_WEB_REQUIRE_LOGIN` | true | Require the listener password even for local access to both GUIs and the control API |
| `FROST_WEB_HOST` | 127.0.0.1 | Bind address for both listeners |
| `FROST_STATE` | state | State directory |
| `FROST_STORAGE` | fridge | Storage ID under that directory |

Set either switch to `false` to disable that listener. Restart the web process after changing settings. Match the state directory and storage ID to your pipeline. Set the listeners under `user.web` and `development.web` in `config.yaml`. The table lists the corresponding temporary overrides.

## Phone access and credentials

Keep FROST on a private, restricted network. The built-in HTTP server sends passwords, developer keys, images and inventory in cleartext. Do not expose it to the internet. Use an encrypted tunnel for access across untrusted networks. RTSP publishers need separate network restrictions.

On native Linux, bind `FROST_WEB_HOST` to the host’s private LAN address. Use the IP address and the same port as the listener. FROST accepts IPv4 addresses, localhost and the machine hostname. Use the browser username `frost` and the password from the corresponding file below. The first protected request creates that file on the server. Each password is shared by everyone authorized for that listener.

| Listener | Password file | Access |
|---|---|---|
| Inventory GUI | `.local-profiles/web.key` | Inventory, photos, item edits and release file uploads |
| Dev GUI | `.local-profiles/dev-web.key` | Live views, dashboard, uploads and replays |
| Control API | `.local-profiles/control.key` | Service state, inventory, submissions and door events |

Developer settings and restarts still require the separate `.local-profiles/admin.key`. Treat this additional key like shell access. Keep all key files private to the service account with mode `0600`. To rotate a password, stop the service, remove that key file and restart. Existing browser credentials expire when the password changes.

With `user.web.require_login: false`, direct loopback requests skip the listener password only when the binding, client address and requested host are all local. Only use this exception on a single-user machine. **Before using WSL2 port forwarding or a local proxy**, set `user.web.require_login: true` in the master config or export `FROST_WEB_REQUIRE_LOGIN=true` for the server and CLI. A forwarding process can make external traffic appear local. Restart FROST and use the same port on both ends. Limit the Windows firewall rule to trusted devices. Only forward ports you actually use. Recheck this setting after switching profiles.

Each listener permits 48 simultaneous connections. The dev GUI accepts up to 16 concurrent event streams and one video upload at a time. A per-file upload cap does not bound total disk usage. Review the development uploads and run directories periodically. Remove old runs only after they have stopped.

### Azure dev gui

Expand the AKS panel to inspect inference pod addresses, occupancy, GPU utilization when Triton exports it, waiting requests and recent autoscaler targets. The cost estimate integrates ready GPU capacity and the reference CPU pool since the current broker started. Client tiles show requests in flight, which can include work waiting for a pod. Switch Azure profiles through the [deployment commands](azure-operations.md). Native Triton restart is disabled.

The panel includes the latest CLI suite per profile and replay mode, plus the recommended GPU split after calibration. Per-suite estimates cover ready capacity during replay. Calibration estimates also include amortized deployment time.
