#!/usr/bin/env python3
"""Quarantine headless frames that the deployed model suspects contain a head."""

from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path

import numpy as np
import tensorflow as tf
from PIL import Image


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--stem", required=True)
    parser.add_argument("--quarantine", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.5)
    args = parser.parse_args()

    interpreter = tf.lite.Interpreter(model_path=str(args.model))
    interpreter.allocate_tensors()
    input_info = interpreter.get_input_details()[0]
    output_info = interpreter.get_output_details()[0]
    output_scale, output_zero = output_info["quantization"]

    candidates: list[tuple[Path, float]] = []
    for path in sorted(args.frames.glob(f"{args.stem}_t*.png")):
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("L"), dtype=input_info["dtype"])
        if pixels.shape != (96, 96):
            raise ValueError(f"unexpected image shape for {path}: {pixels.shape}")
        interpreter.set_tensor(input_info["index"], pixels[None, ..., None])
        interpreter.invoke()
        raw = int(interpreter.get_tensor(output_info["index"])[0, 1])
        probability = (raw - output_zero) * output_scale
        if probability >= args.threshold:
            candidates.append((path, float(probability)))

    destination = args.quarantine / args.stem
    destination.mkdir(parents=True, exist_ok=True)
    write_header = not args.manifest.exists()
    with args.manifest.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        if write_header:
            writer.writerow(["quarantined_path", "source", "head_probability", "threshold", "status"])
        for path, probability in candidates:
            target = destination / path.name
            if target.exists():
                raise FileExistsError(f"quarantine target already exists: {target}")
            shutil.move(str(path), str(target))
            writer.writerow([target.relative_to(args.quarantine.parent),
                             f"{args.stem}.mkv", f"{probability:.6f}", args.threshold,
                             "pending_review"])

    print(f"{args.stem}: quarantined {len(candidates)} suspect frame(s) for manual review")


if __name__ == "__main__":
    main()
