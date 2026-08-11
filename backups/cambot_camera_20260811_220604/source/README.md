# Cambot ESP32-S3 Camera

ESP32-S3 camera USB grayscale streamer. It does not start Wi-Fi. Frames are sent through
the built-in USB Serial/JTAG connection to the desktop viewer.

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
