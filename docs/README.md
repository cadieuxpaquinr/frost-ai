---
type: overview
title: "FROST"
description: "Learn how FROST tracks food and where to start."
---

# FROST

FROST tracks what’s in your fridge with one fixed camera. When you reach in, it compares the shelves before and after. It updates your inventory when the door closes.

Everything runs locally. Live cameras and video replays share the same RTSP pipeline, so recognition can start during recording. Door signals are simulated.

[Documentation](index.md) · [Contributing](CONTRIBUTING.md) · [Backlog](../TODO.md)

## Inventory

Two identical milk cartons count as two items. Take one out and the other stays on the list.

- **Packaged goods** can match an exact product in your catalog using barcodes, packaging photos and label text.
- **Loose food** can appear by category. You can give an opaque container a name like “Leftover soup”.
- **Hidden items** keep their last known position. If FROST thinks you took something out, it moves it to `recently_removed` and checks again next time.

## Ask your agent to set up FROST

```text
Set up FROST on this machine. Use the existing checkout or clone
https://github.com/cadieuxpaquinr/frost-ai and follow docs/setup/install.md.

Check my hardware, install the dependencies and models, and run the
replay test. Preserve any existing config, catalog and inventory.
Ask me for product photos and a video or camera URL if you need them.

Start the inventory web app on localhost. Tell me what you verified,
what still needs my input, and how to open the app.
```

Prefer to do it yourself? Follow [the setup guide](setup/install.md).

## Web apps

- [Inventory](http://127.0.0.1:22330/) shows what’s in the fridge. You can remove one item at a time.
- [Dashboard](http://127.0.0.1:22331/) shows what the camera sees and which frames each model is processing. Test runs use a separate inventory.

[Server](operation/server.md) · [Phone access](operation/web.md) · [Profiles](operation/profiles.md#processing-profiles) · [Tracking](reference/recognition.md#spatial-tracking) · [Replacing a node](reference/workers.md#worker-protocol)

## License

[AGPL-3.0-only](../LICENSE) · [Third-party licenses](reference/third-party-notices.md)
