#!/usr/bin/env python3
"""Export the trained network up to its eight CIM input features."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import numpy as np
import tensorflow as tf
from PIL import Image
from tensorflow.python.framework.convert_to_constants import convert_variables_to_constants_v2


PROJECT = Path(__file__).resolve().parents[1]
MODEL_PATH = PROJECT / "model" / "head_classifier.keras"
OUTPUT_PATH = PROJECT / "model" / "head_features_8d_int8.tflite"
METADATA_PATH = PROJECT / "model" / "head_features_8d_int8.json"
DATASET_PATH = PROJECT / "dataset"


def load_representative_images(limit: int = 200) -> np.ndarray:
    paths = sorted(DATASET_PATH.glob("*/*.png"))
    if not paths:
        raise FileNotFoundError(f"no representative images found under {DATASET_PATH}")
    indices = np.linspace(0, len(paths) - 1, min(limit, len(paths)), dtype=int)
    images = []
    for index in indices:
        with Image.open(paths[index]) as image:
            if image.mode != "L" or image.size != (96, 96):
                raise ValueError(f"invalid representative image: {paths[index]}")
            images.append(np.asarray(image, dtype=np.float32)[..., np.newaxis])
    return np.stack(images)


def tensor_metadata(info: dict) -> dict:
    scale, zero_point = info["quantization"]
    return {
        "name": info["name"],
        "shape": info["shape"].tolist(),
        "dtype": info["dtype"].__name__,
        "scale": float(scale),
        "zero_point": int(zero_point),
        "real_value_formula": "real = (quantized - zero_point) * scale",
    }


def main() -> None:
    full_model = tf.keras.models.load_model(MODEL_PATH)
    feature_layer = full_model.get_layer("cim_features_8d")
    feature_model = tf.keras.Model(
        inputs=full_model.input,
        outputs=feature_layer.output,
        name="head_features_8d",
    )
    representative = load_representative_images()

    # Freeze variables first to avoid a Keras 3 converter issue on Apple Silicon.
    @tf.function(input_signature=[tf.TensorSpec([1, 96, 96, 1], tf.float32)])
    def serving(image: tf.Tensor) -> tf.Tensor:
        return feature_model(image, training=False)

    frozen = convert_variables_to_constants_v2(serving.get_concrete_function())
    converter = tf.lite.TFLiteConverter.from_concrete_functions([frozen])
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = lambda: (
        [image[np.newaxis]] for image in representative
    )
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.uint8
    converter.inference_output_type = tf.int8
    model_bytes = converter.convert()
    OUTPUT_PATH.write_bytes(model_bytes)

    interpreter = tf.lite.Interpreter(model_content=model_bytes)
    interpreter.allocate_tensors()
    input_info = interpreter.get_input_details()[0]
    output_info = interpreter.get_output_details()[0]
    if output_info["shape"].tolist() != [1, 8] or output_info["dtype"] != np.int8:
        raise RuntimeError(
            f"unexpected feature output: {output_info['shape']} {output_info['dtype']}"
        )

    quantized_outputs = []
    for image in representative:
        interpreter.set_tensor(input_info["index"], image[np.newaxis].astype(np.uint8))
        interpreter.invoke()
        quantized_outputs.append(interpreter.get_tensor(output_info["index"])[0])
    quantized_outputs = np.asarray(quantized_outputs)
    output_scale, output_zero = output_info["quantization"]
    dequantized_outputs = (
        quantized_outputs.astype(np.float32) - output_zero
    ) * output_scale
    float_outputs = feature_model.predict(representative, verbose=0)
    absolute_error = np.abs(float_outputs - dequantized_outputs)

    metadata = {
        "source_model": str(MODEL_PATH),
        "cut_layer": "cim_features_8d",
        "tflite_model": str(OUTPUT_PATH),
        "size_bytes": len(model_bytes),
        "representative_images": len(representative),
        "input": tensor_metadata(input_info),
        "output": tensor_metadata(output_info),
        "representative_output_int8_min_per_feature": quantized_outputs.min(axis=0).tolist(),
        "representative_output_int8_max_per_feature": quantized_outputs.max(axis=0).tolist(),
        "representative_output_saturated_high_count": int(
            np.count_nonzero(quantized_outputs == 127)
        ),
        "feature_quantization_mean_absolute_error": float(absolute_error.mean()),
        "feature_quantization_max_absolute_error": float(absolute_error.max()),
    }
    METADATA_PATH.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
