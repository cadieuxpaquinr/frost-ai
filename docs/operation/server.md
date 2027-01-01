---
type: runbook
title: "Run FROST as a server"
description: "Configure input, control door sessions and recover service."
---

# Run FROST as a server

Run `./inventory --release` from the checkout after [setup](../setup/install.md). Keep it running across door cycles. One server owns one storage and one camera angle. It starts the enabled web apps and a separate HTTP control API. Stop it with Ctrl+C or SIGTERM.

Choose **one** input in `config.yaml` and restart to switch. Keep the same storage, config file and control address in every terminal. Exported environment variables override YAML for that process.

```yaml
user:
  server:
    input: file
    control: {host: 127.0.0.1, port: 22332}
    push: {host: 127.0.0.1, port: 8554, path: /inventory}
    queue_depth: 8
    retries: 1
    upload_mb: 1024
  source: rtsp://127.0.0.1:8555/fridge
```

These are the server defaults. The example camera URL only applies to pull mode. Prefix server keys with `FROST_SERVER_` and flatten nested keys with underscores, for example `FROST_SERVER_INPUT`, `FROST_SERVER_CONTROL_PORT` or `FROST_SERVER_PUSH_PATH`. Use `FROST_SOURCE` for the camera. Logging defaults to `release` unless overridden by `development.log_level`, `FROST_LOG_LEVEL` or `--log-level`.

## File

Upload one door cycle from [Inventory](http://127.0.0.1:22330/) or run these commands in another terminal.

```shell
./inventory submit /path/to/video.mov
./inventory status
./inventory status SESSION_ID
```

Use MOV, MP4, MKV or WebM. The server checks the file header and probes the video stream. It accepts one upload at a time, up to 1024 MiB by default. Submitting identical bytes returns the original session ID unless the session failed without applying inventory changes. Accepted files replay over local RTSP. Each changes the real inventory. The [development dashboard](http://127.0.0.1:22331/) keeps its own test inventory.

## Pull

Set `user.server.input` to `pull` and `user.source` to the camera's RTSP URL, V4L2 device or [Jetson CSI source](../setup/install.md#7-connect-a-camera). The camera should keep streaming until close. Use `./inventory door open` to begin and `./inventory door close` to finish. Allow time for the first keyframe and keep a clear view of the shelf before and after each reach.

A sensor can send the same events directly to the control API.

```shell
curl -fsS --user frost -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:22332/api/door/open
# When the door closes
curl -fsS --user frost -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:22332/api/door/close
```

## Push

Set `user.server.input` to `push`. Publish one RTSP/TCP stream per door cycle. The first recorded segment starts a session. Disconnect to finish it. A network disconnect also ends the session. Wait for `ready: true` and `capturing: null` in `./inventory status` before connecting another publisher.

```shell
ffmpeg -re -i recording.mp4 -an -c:v libx264 -tune zerolatency \
  -force_key_frames 'expr:gte(t,n_forced*1)' -f rtsp -rtsp_transport tcp \
  rtsp://127.0.0.1:8554/inventory
```

## Access and recovery

Review the [transport boundaries and decoder limits](../validation/reliability.md#trust-boundaries) before enabling remote access.

By default, all HTTP requests use a separate password per listener. See [phone access and credentials](web.md#phone-access-and-credentials) before enabling network access. For protected control API requests use HTTP Basic username `frost` and the password in `.local-profiles/control.key`. The local CLI reads that file automatically when using the same config. For curl, add `--user frost` and enter the password when prompted. Send door events only to the control listener. HTTP is unencrypted. The RTSP push listener has no authentication or encryption. Keep it on loopback or isolate it from untrusted networks. The [web settings](web.md) control ports 22330 and 22331 independently. The control API remains available with both apps disabled.

| Control request | Result |
|---|---|
| GET /api/health | Readiness flag |
| GET /api/status | Mode, capture, active analysis, waiting IDs and last result |
| GET /api/sessions/ID | State, queue position, attempt and any error |
| GET /api/inventory | Inventory shown in the user app |
| POST /api/upload | Raw application/octet-stream with Content-Length and URL-encoded X-Frost-Filename |
| POST /api/door/open or /api/door/close | Pull event with JSON body |

HTTP 202 acknowledges submission. HTTP 409 indicates a conflicting action or unavailable capacity. The queue limit counts waiting sessions. Capture can continue while earlier sessions finish. Analysis follows arrival order and can begin before close.

On restart, use the same state directory. FROST resumes queued jobs and skips finalized inventory writes. An interrupted file can replay from its saved copy. Failed processing retries once by default. If provisional evidence exists, FROST applies it as `review` and rechecks uncertain changes on the next clear session. Without usable evidence the job becomes `failed`. Later sessions can proceed. Look under `STATE/STORAGE/queue/ID/` for capture and error logs. Completed sessions, including those awaiting review, discard recordings and keep selected evidence. Check disk usage after failures. Protect the state directory and camera credentials.

## Dedicated service account

Use a separate Linux account for a network deployment. Keep it out of sudo, docker, lxd and other administrative groups. Grant only the device access the camera and GPU need. Do not give the service SSH agents, cloud credentials, container sockets or an elevated Windows session. Keep Triton on loopback under an unprivileged account.

FROST refuses root, set-ID launches and processes holding Linux capabilities. It sets a private file mask and [no_new_privs](https://docs.kernel.org/userspace-api/no_new_privs.html) before starting workers. This prevents gaining privileges from set-ID executables and file capabilities. Existing file, group, socket and network access still applies. In particular, access to a [rootful Docker daemon](https://docs.docker.com/engine/install/linux-postinstall/) can grant root-level control.

[The isolated system service](../../deploy/frost-isolated.service) is an optional template for native Linux with systemd. Use it instead of the user service for a dedicated host.

1. Provision a locked, non-login `frost` account and group. Prepare the checkout, config, trusted models and virtual environments under `/srv/frost-ai`. Ensure the interpreter and dependencies are accessible outside home directories. Keep code, profiles, model weights and config read-only to the account.
2. Create `state` and `.local-profiles` in the checkout as private directories owned by `frost` with mode `0700`. Keep writable inventory and recordings under `state`. Systemd creates a private home for caches at `/var/lib/frost`. Provision any required models before starting.
3. Review the unit and run `systemd-analyze verify deploy/frost-isolated.service` on the target. Have the administrator install the reviewed unit under `/etc/systemd/system/`. Start with loopback and test camera, GPU, inventory and control access. The dev GUI is disabled. Use an encrypted tunnel or VPN for remote access and restrict firewall rules to approved clients.

The template hides home directories, `/mnt` and common management sockets. It requires systemd sandbox support. WSL GPU libraries and Windows paths can depend on hidden mounts. On WSL, keep the dev GUI and control API private, avoid forwarding them through Windows and use a dedicated environment without access to personal files. A forwarding proxy can make network requests appear local. Keep listener authentication enabled.

## Optional systemd user service

From the checkout, adapt the unit path to your installation. The unit reads the checkout's config.yaml. Shell exports do not automatically reach systemd. Add service-specific overrides with `systemctl --user edit frost.service` if needed.

```shell
mkdir -p ~/.config/systemd/user
sed "s|%h/frost-ai|$PWD|g" deploy/frost.service > ~/.config/systemd/user/frost.service
systemctl --user daemon-reload
systemctl --user enable --now frost.service
journalctl --user -u frost.service -f
```

Use `systemctl --user disable --now frost.service` to stop and disable it. A user service depends on the user's systemd manager being active.
