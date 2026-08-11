# Fixed acceptance set

This directory is a frozen, never-train acceptance set recorded after the current
model and data pipeline were developed.

- `recordings/head/` and `recordings/headless/` contain the source videos.
- `frames/head/` and `frames/headless/` contain 1 FPS, 96x96, 8-bit grayscale PNGs.
- `manifest.csv` records every acceptance frame and its source video.

Do not copy these videos or frames into `dataset/`, use them for model selection,
or tune thresholds against their results. Evaluate them only after training and
INT8 conversion are complete. Preserve this set unchanged for comparisons between
future model versions.
