# Cambot ESP32-S3 Camera

ESP32-S3 camera USB grayscale and 8D feature streamer. It does not start Wi-Fi. Each
camera tensor and its TFLite Micro output are sent together through the built-in USB
Serial/JTAG connection.

Detected board hardware: ESP32-S3 rev 0.2, 16 MB quad Flash and 8 MB embedded PSRAM.
Detected camera: GC0308. It captures stable 320x240 RGB565 frames, center-crops 240x240,
then downsamples to 96x96 grayscale with fixed-point luminance math. `/gray` returns exactly
9216 raw uint8 pixels, `/capture.pgm` returns a grayscale PGM, and the web UI renders `/gray`
directly without MJPEG overhead.

## Build and flash

```bash
source ~/esp/esp-idf-v5.4.4/export.sh
cd /Users/shenfangqi/Code/cambot/prj
idf.py set-target esp32s3
idf.py build
idf.py -p /dev/cu.usbmodemXXXX flash monitor
```

Start the desktop viewer after flashing:

```bash
source ~/esp/esp-idf-v5.4.4/export.sh
python tools/usb_viewer.py
```

Click the image or press Space to save a 96x96 grayscale PGM under `captures/`.

Validate ESP32 TFLite Micro output against desktop TFLite on the exact same image bytes:

```bash
.venv/bin/python tools/usb_feature_validator.py --port /dev/cu.usbmodemXXXX --frames 1000
```

USB uses the versioned `CIM1` packet defined in `tools/cim_protocol.py`. A packet contains
a random boot/session ID, sequence, inference status, inference time, 9216 image bytes,
8 raw int8 feature bytes and an IEEE CRC32. The parser rejects invalid lengths/versions,
resynchronizes on the next magic, detects session changes and records CRC, sequence and
inference failures.

Validator grades are intentionally strict:

- `A_EXACT`: ESP, desktop builtin and desktop reference outputs are all byte-identical.
- `A_REFERENCE_EXACT_BUILTIN_KERNEL_DIFF`: ESP and reference are byte-identical while
  the optimized desktop builtin path differs.
- `B_REFERENCE_CANDIDATE_REQUIRES_KERNEL_ROUNDING_EXPLANATION`: ESP/reference differences
  are at most 1 and reconstructed classifications all agree; retain the evidence and do
  not silently relax the byte-exact target.
- `FAIL`: larger/systematic differences, classification disagreement or no valid frames.

## Head classifier training

The classifier is `96x96x1 -> Conv(8) -> Pool -> Conv(16) -> Pool -> Conv(24) ->
Pool -> Conv(32) -> GlobalAveragePooling(32) -> Dense(32x8) -> bias-free CIM
Dense(8x2) -> Softmax`. Dataset splits
are made by complete recording sequence, never by individual adjacent frames.

```bash
cd /Users/shenfangqi/Code/cambot/prj
python3 -m venv .venv
.venv/bin/pip install -r requirements-training.txt
.venv/bin/python tools/train_head_classifier.py
```

Outputs are written to `model/`, including the Keras model, fully integer-quantized
TFLite model, split manifest, metrics, mistakes and confusion matrices. The TFLite
file is also copied into `main/` for embedding in the firmware. Rebuild after every
retraining run.

During frame extraction, headless frames predicted as containing a head are moved to
`dataset/review_headless/<recording>/` and listed in `suspects.csv`. Review these
frames manually: delete true label contamination, and move false alarms back to
`dataset/headless/` because they are valuable hard-negative examples.

Check `model/metrics.json` after training before treating the embedded model as
production-ready.

## Camera pins

The defaults are the Freenove ESP32-S3-WROOM CAM mapping. `ESP32-S3-WROOM-1`
is the radio module name, not the camera board name, so boards can use different camera
GPIO wiring. If the serial log says `camera init failed`, compare the board schematic and
run `idf.py menuconfig` -> `Cambot camera configuration` -> `Camera GPIO pins`.
