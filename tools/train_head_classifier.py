#!/usr/bin/env python3
"""Train, evaluate, and fully integer-quantize the 96x96 head classifier."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import matplotlib.pyplot as plt
import numpy as np
import tensorflow as tf
from PIL import Image
from sklearn.metrics import classification_report, confusion_matrix


SEED = 20260811
IMAGE_SIZE = (96, 96)
CLASS_NAMES = ["headless", "head"]
GROUP_PATTERN = re.compile(r"_t\d+\.png$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    project = Path(__file__).resolve().parents[1]
    parser.add_argument("--dataset", type=Path, default=project / "dataset")
    parser.add_argument("--output", type=Path, default=project / "model")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=32)
    return parser.parse_args()


def sequence_name(path: Path) -> str:
    return GROUP_PATTERN.sub("", path.name)


def discover_and_split(dataset: Path) -> dict[str, list[tuple[Path, int, str]]]:
    by_class: dict[int, dict[str, list[Path]]] = {}
    for label, name in enumerate(CLASS_NAMES):
        groups: dict[str, list[Path]] = {}
        for path in sorted((dataset / name).glob("*.png")):
            groups.setdefault(sequence_name(path), []).append(path)
        if len(groups) < 5:
            raise ValueError(f"{name} requires at least five video sequences")
        by_class[label] = groups

    rng = random.Random(SEED)
    result = {"train": [], "validation": [], "test": []}
    for label, groups in by_class.items():
        names = sorted(groups)
        rng.shuffle(names)
        assignment = {
            "test": names[:2],
            "validation": names[2:4],
            "train": names[4:],
        }
        for split, selected in assignment.items():
            for group in selected:
                result[split].extend((p, label, group) for p in groups[group])
        rng.shuffle(result["train"])
    return result


def validate_image(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        if image.mode != "L" or image.size != IMAGE_SIZE:
            raise ValueError(f"invalid image {path}: mode={image.mode}, size={image.size}")
        return np.asarray(image, dtype=np.uint8)[..., np.newaxis]


def load_split(items: list[tuple[Path, int, str]]) -> tuple[np.ndarray, np.ndarray]:
    images = np.stack([validate_image(path) for path, _, _ in items])
    labels = np.asarray([label for _, label, _ in items], dtype=np.int64)
    return images, labels


def build_model() -> tf.keras.Model:
    inputs = tf.keras.Input(shape=(96, 96, 1), dtype=tf.float32, name="gray96")
    x = tf.keras.layers.Rescaling(1.0 / 255.0, name="normalize")(inputs)
    x = tf.keras.layers.Conv2D(8, 3, padding="same", name="conv1")(x)
    x = tf.keras.layers.ReLU(name="relu1")(x)
    x = tf.keras.layers.MaxPooling2D(2, name="max_pool1")(x)
    x = tf.keras.layers.Conv2D(16, 3, padding="same", name="conv2")(x)
    x = tf.keras.layers.ReLU(name="relu2")(x)
    x = tf.keras.layers.MaxPooling2D(2, name="max_pool2")(x)
    x = tf.keras.layers.Conv2D(24, 3, padding="same", name="conv3")(x)
    x = tf.keras.layers.ReLU(name="relu3")(x)
    x = tf.keras.layers.MaxPooling2D(2, name="max_pool3")(x)
    x = tf.keras.layers.Conv2D(32, 3, padding="same", name="conv4")(x)
    x = tf.keras.layers.ReLU(name="relu4")(x)
    x = tf.keras.layers.GlobalAveragePooling2D(name="features_32d")(x)
    x = tf.keras.layers.Dense(8, activation="relu", name="cim_features_8d")(x)
    # Exactly 8x2 weights for the external CIM classifier; biases are intentionally absent.
    logits = tf.keras.layers.Dense(2, use_bias=False, name="classifier_8x2_cim")(x)
    outputs = tf.keras.layers.Softmax(name="probabilities")(logits)
    return tf.keras.Model(inputs, outputs, name="head_classifier")


def augment(images: tf.Tensor, labels: tf.Tensor) -> tuple[tf.Tensor, tf.Tensor]:
    images = tf.image.random_flip_left_right(images, seed=SEED)
    images = tf.image.random_brightness(images, 0.12 * 255.0, seed=SEED)
    images = tf.image.random_contrast(images, 0.85, 1.15, seed=SEED)
    # Translate by at most five pixels using reflection padding.
    dy = tf.random.uniform([], -5, 6, dtype=tf.int32, seed=SEED)
    dx = tf.random.uniform([], -5, 6, dtype=tf.int32, seed=SEED + 1)
    images = tf.pad(images, [[0, 0], [5, 5], [5, 5], [0, 0]], mode="REFLECT")
    images = images[:, 5 + dy : 101 + dy, 5 + dx : 101 + dx, :]
    return tf.clip_by_value(images, 0.0, 255.0), labels


def make_dataset(images: np.ndarray, labels: np.ndarray, batch: int, training: bool):
    ds = tf.data.Dataset.from_tensor_slices((images.astype(np.float32), labels))
    if training:
        ds = ds.shuffle(len(images), seed=SEED, reshuffle_each_iteration=True)
    ds = ds.batch(batch)
    if training:
        ds = ds.map(augment, num_parallel_calls=tf.data.AUTOTUNE)
    return ds.prefetch(tf.data.AUTOTUNE)


def save_confusion_matrix(matrix: np.ndarray, output: Path, title: str) -> None:
    fig, ax = plt.subplots(figsize=(4.5, 4))
    image = ax.imshow(matrix, cmap="Blues")
    ax.set(xticks=range(2), yticks=range(2), xticklabels=CLASS_NAMES,
           yticklabels=CLASS_NAMES, xlabel="Predicted", ylabel="Actual", title=title)
    for row in range(2):
        for col in range(2):
            ax.text(col, row, str(matrix[row, col]), ha="center", va="center")
    fig.colorbar(image, ax=ax)
    fig.tight_layout()
    fig.savefig(output, dpi=160)
    plt.close(fig)


def convert_int8(model: tf.keras.Model, representative: np.ndarray, output: Path) -> bytes:
    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = lambda: (
        [x[np.newaxis].astype(np.float32)] for x in representative
    )
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.uint8
    converter.inference_output_type = tf.uint8
    model_bytes = converter.convert()
    output.write_bytes(model_bytes)
    return model_bytes


def evaluate_tflite(path: Path, images: np.ndarray) -> tuple[np.ndarray, dict]:
    interpreter = tf.lite.Interpreter(model_path=str(path))
    interpreter.allocate_tensors()
    input_info = interpreter.get_input_details()[0]
    output_info = interpreter.get_output_details()[0]
    predictions = []
    for image in images:
        interpreter.set_tensor(input_info["index"], image[np.newaxis].astype(input_info["dtype"]))
        interpreter.invoke()
        raw = interpreter.get_tensor(output_info["index"])[0]
        scale, zero = output_info["quantization"]
        predictions.append((raw.astype(np.float32) - zero) * scale)
    details = {
        "input_dtype": input_info["dtype"].__name__,
        "input_quantization": list(input_info["quantization"]),
        "output_dtype": output_info["dtype"].__name__,
        "output_quantization": list(output_info["quantization"]),
    }
    return np.asarray(predictions), details


def main() -> None:
    args = parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    random.seed(SEED)
    np.random.seed(SEED)
    tf.keras.utils.set_random_seed(SEED)

    split_items = discover_and_split(args.dataset)
    splits = {name: load_split(items) for name, items in split_items.items()}
    manifest = {
        name: {
            "count": len(items),
            "class_counts": {class_name: sum(label == i for _, label, _ in items)
                             for i, class_name in enumerate(CLASS_NAMES)},
            "sequences": sorted(set(group for _, _, group in items)),
        }
        for name, items in split_items.items()
    }
    (args.output / "split_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    model = build_model()
    model.compile(optimizer=tf.keras.optimizers.Adam(1e-3),
                  loss=tf.keras.losses.SparseCategoricalCrossentropy(),
                  metrics=["accuracy"])
    train_labels = splits["train"][1]
    class_weight = {
        label: len(train_labels) / (len(CLASS_NAMES) * int(np.sum(train_labels == label)))
        for label in range(len(CLASS_NAMES))
    }
    callbacks = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=12,
                                         restore_best_weights=True),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", patience=5,
                                             factor=0.5, min_lr=1e-5),
    ]
    history = model.fit(
        make_dataset(*splits["train"], args.batch_size, training=True),
        validation_data=make_dataset(*splits["validation"], args.batch_size, training=False),
        epochs=args.epochs,
        callbacks=callbacks,
        class_weight=class_weight,
        verbose=2,
    )
    model.save(args.output / "head_classifier.keras")

    test_images, test_labels = splits["test"]
    float_probabilities = model.predict(test_images.astype(np.float32), verbose=0)
    float_predictions = float_probabilities.argmax(axis=1)
    float_report = classification_report(test_labels, float_predictions,
                                         target_names=CLASS_NAMES, output_dict=True, zero_division=0)
    save_confusion_matrix(confusion_matrix(test_labels, float_predictions),
                          args.output / "confusion_matrix_float.png", "Float model")

    train_images, _ = splits["train"]
    representative = train_images[::max(1, len(train_images) // 200)][:200]
    tflite_path = args.output / "head_classifier_int8.tflite"
    model_bytes = convert_int8(model, representative, tflite_path)
    shutil.copyfile(tflite_path, args.output.parent / "main" / tflite_path.name)
    int8_probabilities, quantization = evaluate_tflite(tflite_path, test_images)
    int8_predictions = int8_probabilities.argmax(axis=1)
    int8_report = classification_report(test_labels, int8_predictions,
                                        target_names=CLASS_NAMES, output_dict=True, zero_division=0)
    save_confusion_matrix(confusion_matrix(test_labels, int8_predictions),
                          args.output / "confusion_matrix_int8.png", "INT8 TFLite model")

    mistakes = []
    for item, actual, predicted, probability in zip(
            split_items["test"], test_labels, int8_predictions, int8_probabilities):
        if actual != predicted:
            mistakes.append({"file": str(item[0].relative_to(args.dataset)),
                             "actual": CLASS_NAMES[actual], "predicted": CLASS_NAMES[predicted],
                             "probabilities": dict(zip(CLASS_NAMES, map(float, probability)))})

    metrics = {
        "seed": SEED,
        "epochs_completed": len(history.history["loss"]),
        "model_parameters": model.count_params(),
        "tflite_size_bytes": len(model_bytes),
        "float": float_report,
        "int8": int8_report,
        "quantization": quantization,
        "int8_mistakes": mistakes,
        "history": {key: list(map(float, values)) for key, values in history.history.items()},
    }
    (args.output / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"split": manifest, "metrics": metrics}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
