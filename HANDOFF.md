# Cambot handoff: ESP32-S3 deployment and debugging

Updated: 2026-08-11 (Asia/Tokyo)

## Current objective

The model was revised for an external 8x2 CIM classifier. The next session should
start ESP32-S3/CIM deployment and on-device debugging using the frozen INT8 model
described below. Do not retrain or modify the fixed acceptance set unless the user
explicitly starts a new model cycle.

## Model

Input and output:

- Input: `96x96x1` grayscale, `uint8`, quantization scale `1.0`, zero point `0`.
- Camera bytes can be copied directly into the TFLite input tensor.
- Output: two `uint8` Softmax probabilities ordered as `[headless, head]`.
- Output quantization scale `1/256`, zero point `0`.
- Current single-frame threshold: `head_probability >= 0.5`.

Architecture:

```text
96x96x1
Conv 1->8, 3x3, same + ReLU + MaxPool
Conv 8->16, 3x3, same + ReLU + MaxPool
Conv 16->24, 3x3, same + ReLU + MaxPool
Conv 24->32, 3x3, same + ReLU
Global Average Pooling (32)
Digital Dense 32->8 + ReLU
Bias-free CIM Linear 8->2
Softmax
```

- Parameters: 11,952.
- INT8 TFLite size: 19,712 bytes.
- Final classifier has exactly 16 weights with shape 8x2 and no biases.
- Exported CIM weights: `model/cim_8x2_weights.json` and
  `model/cim_8x2_float_weights.csv`.
- Keras model: `model/head_classifier.keras`.
- Deployment model: `model/head_classifier_int8.tflite`.
- Firmware copy: `main/head_classifier_int8.tflite`.
- The model and firmware copy were verified to match after training.

The CIM feature extractor has also been exported separately:

- Truncated model: `model/head_features_8d_int8.tflite` (18,504 bytes).
- Export metadata: `model/head_features_8d_int8.json`.
- Reproducible exporter: `tools/export_cim_feature_model.py`.
- Input is `[1,96,96,1]` `uint8`, scale `1.0`, zero point `0`.
- Output is `[1,8]` `int8`, scale `0.026226934045553207`, zero point `-128`.
- Convert an output byte to a real ReLU feature with
  `feature = (int8_value + 128) * 0.026226934045553207`.
- This truncated model stops immediately after `Dense(32->8) + ReLU`; it does not
  contain the 8x2 classifier or Softmax.

## Training data and internal result

- Dataset: `dataset/`.
- Total: 2,580 PNGs.
- `head`: 1,320.
- `headless`: 1,260.
- Every image is `96x96`, 8-bit grayscale PNG.
- No duplicate content hashes were found.
- Split is by complete recording sequence; adjacent frames never cross splits.
- Training: 2,100 frames.
- Validation: 240 frames.
- Internal test: 240 frames.
- Float internal-test accuracy: 98.33%.
- INT8 internal-test accuracy: 98.33% (4 errors).
- Detailed files: `model/metrics.json` and `model/split_manifest.json`.

## Frozen acceptance set

The acceptance set was recorded after the model was complete. It has never entered
training and has zero hash overlap with `dataset/`.

- Location: `acceptance/`.
- Source videos: 13 (6 head, 7 headless).
- Frames: 780 (360 head, 420 headless).
- Manifest: `acceptance/manifest.csv`.
- Policy: `acceptance/README.md`.
- Results: `acceptance/results_current_model.json`.

Frozen, no-retuning acceptance results:

| Evaluation | Accuracy | Errors |
| --- | ---: | ---: |
| INT8 single frame | 93.85% | 48/780 |
| INT8 causal 3-frame mean | 95.77% | 33/780 |
| INT8 causal 5-frame mean | 95.77% | 33/780 |

INT8 single-frame acceptance details:

- Headless recall: 94.76%.
- Head recall: 92.78%.
- False positives: 22.
- False negatives: 26.
- Detailed CIM-model acceptance results: `acceptance/results_cim8_model.json`.

Do not tune thresholds or model choices against this fixed acceptance result. It is
the stable comparison set for future versions.

## ESP-IDF integration status

- Target: ESP32-S3, ESP-IDF 5.4.4.
- Board: ESP32-S3 with 16 MB flash and 8 MB PSRAM.
- Camera: GC0308, source RGB565 320x240; center-cropped and downsampled to 96x96 gray.
- TFLite Micro component: `espressif/esp-tflite-micro` 1.3.7.
- Inference implementation: `main/head_classifier.cpp`.
- Firmware entry point: `main/app_main.cpp`.
- Tensor arena: 256 KiB, allocated from PSRAM with internal-RAM fallback.
- Model is embedded into the compiled firmware image.
- Latest firmware: `build/cambot_camera.bin` (about 400 KiB).
- Full `idf.py build` succeeds.
- The firmware has NOT been flashed to the physical ESP32-S3 yet.

Important: firmware currently performs only single-frame inference. The previously
evaluated 5-frame causal probability mean is not implemented on-device yet.

Current loop behavior:

1. Capture one 96x96 grayscale camera frame.
2. Run INT8 inference.
3. Log `head=yes/no probability=...` at threshold 0.5.
4. Send the original grayscale frame over USB using the existing `CAM0` framing.

## Recommended next-session sequence

1. Implement a fixed 5-value causal ring buffer in the ESP firmware and classify on
   the mean head probability. Reset/prime it safely at startup.
2. Consider reducing inference log frequency so serial logging does not dominate
   frame timing.
3. Rebuild with ESP-IDF 5.4.4.
4. Connect the board, identify the serial port, then flash only after confirming the
   target port with the user if ambiguous.
5. Monitor boot output and confirm:
   - camera initialization;
   - model schema and tensor allocation;
   - reported tensor-arena usage;
   - repeated successful inference;
   - plausible probability changes with head/no-head scenes.
6. Measure on-device inference latency and effective frame rate.
7. Run a 30-60 minute real-camera soak test and record persistent false positives,
   false negatives, crashes, allocation failures, and USB streaming regressions.

## Commands

```bash
source /Users/shenfangqi/esp/esp-idf-v5.4.4/export.sh
cd /Users/shenfangqi/Code/cambot/prj
idf.py build
idf.py -p /dev/cu.usbmodemXXXX flash monitor
```

Desktop USB viewer:

```bash
cd /Users/shenfangqi/Code/cambot/prj
source /Users/shenfangqi/esp/esp-idf-v5.4.4/export.sh
python tools/usb_viewer.py
```

## Training pipeline reference (do not run for ESP debugging)

- Training script: `tools/train_head_classifier.py`.
- Training dependencies: `requirements-training.txt` and `.venv/`.
- Frame extraction: `tools/extract_training_frames.sh`.
- Headless review helper: `tools/quarantine_suspect_headless.py`.
- The headless helper only quarantines candidates for manual review; model predictions
  must never automatically delete hard-negative frames.
