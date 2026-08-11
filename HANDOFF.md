# Cambot handoff: ESP32-S3 deployment and debugging

Updated: 2026-08-11 (Asia/Tokyo)

## Current objective

The 8D truncated model and robust host comparison tooling are now integrated and build
successfully. The next session should flash the physical ESP32-S3, validate at least
1000 matched frames, and run a 30-60 minute soak test. Do not retrain or modify the fixed
acceptance set unless the user explicitly starts a new model cycle.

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
- Inference implementation: `main/head_features.cpp`.
- Firmware entry point: `main/app_main.cpp`.
- Tensor arena: 256 KiB, allocated from PSRAM with internal-RAM fallback.
- Model is embedded into the compiled firmware image.
- Embedded model: `main/head_features_8d_int8.tflite`; SHA-256
  `a9632970d23d101a3c71e1c043d3643e08de00486c4955c6642da73e452e5a94`.
- Latest firmware: `build/cambot_camera.bin` (399,024 bytes after the current build).
- Full `idf.py build` succeeds.
- `idf.py size` reports 398,904 bytes total image size and 81% of the app partition free.
  IRAM is currently 16,383/16,384 bytes; future IRAM-resident additions may fail to link
  unless component/configuration usage is reduced.
- Flashed and verified on ESP32-S3 USB serial/JTAG device `44:1b:f6:94:1c:58` at
  `/dev/cu.usbmodem11101` on 2026-08-11.

The firmware intentionally stops at the 8D int8 feature tensor. It does not run the
8x2 classifier or Softmax.

Current loop behavior:

1. Capture one 96x96 grayscale camera frame.
2. Run the truncated INT8 model and retain all eight raw int8 outputs.
3. Send one `CIM1` packet containing session ID, sequence, inference status/time,
   the exact 9216 input bytes, eight feature bytes and payload CRC32.
4. Log features once per 30 frames; inference errors are logged immediately.

## Recommended next-session sequence

1. Connect the board, identify the serial port, then flash only after confirming the
   target port with the user if ambiguous.
2. Monitor boot output and confirm:
   - camera initialization;
   - model schema and tensor allocation;
   - reported tensor-arena usage;
   - repeated successful inference;
   - output tensor is `[1,8]` int8 with expected quantization.
3. Run `tools/usb_feature_validator.py --frames 1000`. Target `A_EXACT`; the B grade is
   only a candidate pending a demonstrated TFLite/TFLM rounding explanation.
4. Inspect every saved mismatch before changing any threshold or acceptance rule.
5. Run a 30-60 minute soak test and record CRC errors, sequence gaps, session changes,
   inference failures, resets, latency, effective frame rate and comparison grade.

## Physical-device result (2026-08-11)

The initial three-write USB implementation showed intermittent CRC failures. Firmware
was changed to construct one contiguous 9,256-byte `CIM1` packet and submit it with one
`usb_serial_jtag_write_bytes` loop. A subsequent 1,000-frame run was transport-clean:

- CRC errors: 0; sequence gaps/reorders: 0; inference failures: 0; session changes: 0.
- ESP vs desktop builtin: 664/1,000 exact frames; 536/8,000 differing elements;
  maximum error 2; reconstructed classification 1,000/1,000 equal.
- ESP vs desktop reference: 993/1,000 exact frames; 7/8,000 differing elements;
  every difference exactly 1; reconstructed classification 1,000/1,000 equal.
- Device inference: 100.886 ms average, 146.100 ms maximum; effective 9.157 fps.
- Grade: `B_REFERENCE_CANDIDATE_REQUIRES_KERNEL_ROUNDING_EXPLANATION`.
- Report: `acceptance/device/esp32s3_8d_1000frames_20260811.json`.

Evidence for the B-grade explanation: for the previously observed builtin error-2 frame,
the same image run through desktop `BUILTIN_REF` matched all eight ESP bytes exactly.
Across the formal run only seven ESP/reference elements differed, all by one, while all
three feature sources reconstructed the same class on all 1,000 frames. This localizes
the residual to quantized-kernel rounding paths, but it is intentionally not labeled
byte-exact A. The required 30-60 minute soak test remains pending.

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

Feature validator:

```bash
.venv/bin/python tools/usb_feature_validator.py \
  --port /dev/cu.usbmodemXXXX --frames 1000
```

## Training pipeline reference (do not run for ESP debugging)

- Training script: `tools/train_head_classifier.py`.
- Training dependencies: `requirements-training.txt` and `.venv/`.
- Frame extraction: `tools/extract_training_frames.sh`.
- Headless review helper: `tools/quarantine_suspect_headless.py`.
- The headless helper only quarantines candidates for manual review; model predictions
  must never automatically delete hard-negative frames.
