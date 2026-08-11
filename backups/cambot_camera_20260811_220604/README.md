# Cambot camera firmware backup — 2026-08-11 22:06:04 JST

This package preserves the current ESP32-S3 Cambot camera firmware, its exact
flash images, project source, configuration, and desktop USB viewer.

## Restore the exact firmware

Connect the ESP32-S3 over USB, then run:

```bash
./restore_camera.sh
```

If macOS assigns a different serial port:

```bash
./restore_camera.sh /dev/cu.usbmodemXXXX
```

## Flash map

| Address | Image |
| --- | --- |
| `0x0000` | `firmware/bootloader.bin` |
| `0x8000` | `firmware/partition-table.bin` |
| `0x10000` | `firmware/cambot_camera.bin` |

Flash settings: ESP32-S3, DIO, 80 MHz, 16 MB.

## Contents

- `firmware/`: the three exact binaries needed to restore the board.
- `config/`: full `sdkconfig` plus `sdkconfig.defaults`.
- `source/`: application source, model asset, build metadata, partitions, and USB viewer.
- `SHA256SUMS`: integrity hashes for every preserved file.

The binary restore does not rebuild anything, so later changes to the working project
cannot affect the restored firmware. `source/` is included for inspection and rebuilding.
