#!/usr/bin/env python3
"""Compare ESP32 TFLM 8D features with desktop TFLite on identical input bytes."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
import glob
import hashlib
import json
from pathlib import Path
import platform
import queue
import signal
import sys
import threading
import time

import numpy as np
import serial

from cim_protocol import FEATURE_COUNT, HEIGHT, ParserStats, WIDTH, read_packet


PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = PROJECT / "model" / "head_features_8d_int8.tflite"
DEFAULT_WEIGHTS = PROJECT / "model" / "cim_8x2_float_weights.csv"
OUTPUT_SCALE = 0.026226934045553207
OUTPUT_ZERO_POINT = -128


def find_port() -> str:
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        raise RuntimeError("没有发现 /dev/cu.usbmodem*，请检查 USB 连接")
    if len(ports) != 1:
        raise RuntimeError(f"发现多个串口，请用 --port 明确指定：{ports}")
    return ports[0]


def make_interpreter(model: Path, reference: bool = False):
    runtime_name = "TensorFlow Lite reference kernels" if reference else \
        "TensorFlow Lite builtin kernels"
    try:
        import tensorflow as tf
        # Preserving all tensors disables default delegates such as XNNPACK. This is
        # the deterministic desktop baseline; it still need not round identically to TFLM.
        resolver_type = (
            tf.lite.experimental.OpResolverType.BUILTIN_REF if reference else
            tf.lite.experimental.OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES
        )
        interpreter = tf.lite.Interpreter(
            model_path=str(model),
            experimental_preserve_all_tensors=True,
            experimental_op_resolver_type=resolver_type,
        )
        runtime_version = tf.__version__
    except ImportError:
        from ai_edge_litert.interpreter import Interpreter
        interpreter = Interpreter(model_path=str(model))
        runtime_name = "LiteRT"
        runtime_version = "unknown"
    interpreter.allocate_tensors()
    input_info = interpreter.get_input_details()[0]
    output_info = interpreter.get_output_details()[0]
    if (input_info["shape"].tolist() != [1, HEIGHT, WIDTH, 1] or
            input_info["dtype"] != np.uint8 or input_info["quantization"] != (1.0, 0)):
        raise RuntimeError(f"unexpected model input: {input_info}")
    out_scale, out_zero = output_info["quantization"]
    if (output_info["shape"].tolist() != [1, FEATURE_COUNT] or
            output_info["dtype"] != np.int8 or out_zero != OUTPUT_ZERO_POINT or
            abs(out_scale - OUTPUT_SCALE) >= 1e-8):
        raise RuntimeError(f"unexpected model output: {output_info}")
    return interpreter, input_info, output_info, runtime_name, runtime_version


def load_weights(path: Path) -> np.ndarray:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    weights = np.asarray(
        [[float(row["headless"]), float(row["head"])] for row in rows],
        dtype=np.float32,
    )
    if weights.shape != (FEATURE_COUNT, 2):
        raise RuntimeError(f"unexpected CIM weight shape: {weights.shape}")
    return weights


def classify(features: np.ndarray, weights: np.ndarray) -> int:
    real = (features.astype(np.float32) - OUTPUT_ZERO_POINT) * OUTPUT_SCALE
    return int(np.argmax(real @ weights))


@dataclass
class ComparisonStats:
    compared_frames: int = 0
    exact_frames: int = 0
    compared_elements: int = 0
    different_elements: int = 0
    absolute_error_sum: int = 0
    error_gt_1: int = 0
    error_gt_2: int = 0
    classification_matches: int = 0
    reference_exact_frames: int = 0
    reference_different_elements: int = 0
    reference_absolute_error_sum: int = 0
    reference_error_gt_1: int = 0
    reference_error_gt_2: int = 0
    reference_classification_matches: int = 0
    saved_mismatches: int = 0
    inference_time_us_sum: int = 0
    max_inference_time_us: int = 0

    def __post_init__(self):
        self.max_abs_error_per_feature = [0] * FEATURE_COUNT
        self.reference_max_abs_error_per_feature = [0] * FEATURE_COUNT


def save_mismatch(directory: Path, session_id: int, sequence: int, image: bytes,
                  esp: np.ndarray, desktop: np.ndarray, reference: np.ndarray,
                  difference: np.ndarray, reference_difference: np.ndarray,
                  esp_prediction: int, desktop_prediction: int,
                  reference_prediction: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    stem = directory / f"session_{session_id:08x}_sequence_{sequence:010d}"
    stem.with_suffix(".pgm").write_bytes(f"P5\n{WIDTH} {HEIGHT}\n255\n".encode() + image)
    stem.with_suffix(".json").write_text(json.dumps({
        "sequence": sequence,
        "session_id": session_id,
        "esp_features": esp.tolist(),
        "desktop_features": desktop.tolist(),
        "reference_features": reference.tolist(),
        "difference_desktop_minus_esp": difference.tolist(),
        "difference_reference_minus_esp": reference_difference.tolist(),
        "esp_prediction": esp_prediction,
        "desktop_prediction": desktop_prediction,
        "reference_prediction": reference_prediction,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", help="USB 串口；只有一个候选时可省略")
    parser.add_argument("--baud", type=int, default=2_000_000,
                        help="串口兼容参数；USB Serial/JTAG 实际忽略波特率")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS)
    parser.add_argument("--frames", type=int, default=1000, help="0 表示持续运行")
    parser.add_argument("--duration-minutes", type=float, default=0,
                        help="达到指定分钟数后停止；0表示不按时间停止")
    parser.add_argument("--report-every", type=int, default=100)
    parser.add_argument("--max-saved-mismatches", type=int, default=100)
    parser.add_argument("--report", type=Path, help="同时将最终 JSON 报告写入此路径")
    args = parser.parse_args()

    port = args.port or find_port()
    model_bytes = args.model.read_bytes()
    model_sha256 = hashlib.sha256(model_bytes).hexdigest()
    interpreter, input_info, output_info, runtime_name, runtime_version = \
        make_interpreter(args.model)
    reference_interpreter, reference_input_info, reference_output_info, \
        reference_runtime_name, _ = make_interpreter(args.model, reference=True)
    weights = load_weights(args.weights)
    parser_stats = ParserStats()
    comparison = ComparisonStats()
    stopped = False
    reader_queue_drops = 0
    max_queue_depth = 0
    reader_error = None
    started_at = time.monotonic()
    mismatch_dir = PROJECT / "validation_failures" / datetime.now().strftime("%Y%m%d_%H%M%S")

    def request_stop(_signum, _frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, request_stop)
    print(json.dumps({
        "port": port,
        "model": str(args.model),
        "model_sha256": model_sha256,
        "desktop_runtime": runtime_name,
        "reference_runtime": reference_runtime_name,
        "desktop_runtime_version": runtime_version,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "xnnpack_enabled": False,
        "tflm_version": "espressif/esp-tflite-micro 1.3.7",
    }, ensure_ascii=False, indent=2))

    packet_queue = queue.Queue(maxsize=4096)
    reader_stop = threading.Event()
    capture_deadline = (
        started_at + args.duration_minutes * 60 if args.duration_minutes > 0 else None
    )

    with serial.Serial(port, args.baud, timeout=0.1) as stream:
        def usb_reader():
            nonlocal reader_queue_drops, reader_error
            try:
                while (not reader_stop.is_set() and not stopped and
                       (capture_deadline is None or time.monotonic() < capture_deadline)):
                    packet = read_packet(stream, parser_stats)
                    if packet is None:
                        continue
                    try:
                        packet_queue.put(packet, timeout=0.5)
                    except queue.Full:
                        reader_queue_drops += 1
            except (OSError, serial.SerialException) as exc:
                reader_error = str(exc)
            finally:
                reader_stop.set()

        reader_thread = threading.Thread(target=usb_reader, daemon=True)
        reader_thread.start()
        while not stopped and (args.frames == 0 or comparison.compared_frames < args.frames):
            if reader_stop.is_set() and packet_queue.empty():
                break
            try:
                packet = packet_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            max_queue_depth = max(max_queue_depth, packet_queue.qsize())
            if not packet.inference_ok:
                continue
            image = np.frombuffer(packet.image, dtype=np.uint8).reshape(1, HEIGHT, WIDTH, 1)
            interpreter.set_tensor(input_info["index"], image)
            interpreter.invoke()
            desktop = interpreter.get_tensor(output_info["index"])[0].astype(np.int16)
            reference_interpreter.set_tensor(reference_input_info["index"], image)
            reference_interpreter.invoke()
            reference = reference_interpreter.get_tensor(
                reference_output_info["index"]
            )[0].astype(np.int16)
            esp = np.frombuffer(packet.features, dtype=np.int8).astype(np.int16)
            difference = desktop - esp
            reference_difference = reference - esp
            absolute = np.abs(difference)
            reference_absolute = np.abs(reference_difference)
            esp_prediction = classify(esp, weights)
            desktop_prediction = classify(desktop, weights)
            reference_prediction = classify(reference, weights)

            comparison.compared_frames += 1
            comparison.inference_time_us_sum += packet.inference_time_us
            comparison.max_inference_time_us = max(
                comparison.max_inference_time_us, packet.inference_time_us
            )
            comparison.compared_elements += FEATURE_COUNT
            comparison.different_elements += int(np.count_nonzero(absolute))
            comparison.absolute_error_sum += int(absolute.sum())
            comparison.error_gt_1 += int(np.count_nonzero(absolute > 1))
            comparison.error_gt_2 += int(np.count_nonzero(absolute > 2))
            comparison.classification_matches += int(esp_prediction == desktop_prediction)
            comparison.reference_different_elements += int(
                np.count_nonzero(reference_absolute)
            )
            comparison.reference_absolute_error_sum += int(reference_absolute.sum())
            comparison.reference_error_gt_1 += int(np.count_nonzero(reference_absolute > 1))
            comparison.reference_error_gt_2 += int(np.count_nonzero(reference_absolute > 2))
            comparison.reference_classification_matches += int(
                esp_prediction == reference_prediction
            )
            if not np.any(absolute):
                comparison.exact_frames += 1
            else:
                comparison.max_abs_error_per_feature = np.maximum(
                    comparison.max_abs_error_per_feature, absolute
                ).astype(int).tolist()
            if not np.any(reference_absolute):
                comparison.reference_exact_frames += 1
            else:
                comparison.reference_max_abs_error_per_feature = np.maximum(
                    comparison.reference_max_abs_error_per_feature, reference_absolute
                ).astype(int).tolist()
            if np.any(absolute) or np.any(reference_absolute):
                if comparison.saved_mismatches < args.max_saved_mismatches:
                    save_mismatch(mismatch_dir, packet.session_id, packet.sequence, packet.image, esp,
                                  desktop, reference, difference, reference_difference,
                                  esp_prediction, desktop_prediction, reference_prediction)
                    comparison.saved_mismatches += 1
            if args.report_every and comparison.compared_frames % args.report_every == 0:
                print(f"frames={comparison.compared_frames} exact={comparison.exact_frames} "
                      f"different_elements={comparison.different_elements} "
                      f"crc_errors={parser_stats.crc_errors} queue={packet_queue.qsize()}")
        reader_stop.set()
        reader_thread.join(timeout=2.5)

    exact_rate = (comparison.exact_frames / comparison.compared_frames
                  if comparison.compared_frames else 0.0)
    class_rate = (comparison.classification_matches / comparison.compared_frames
                  if comparison.compared_frames else 0.0)
    reference_class_rate = (
        comparison.reference_classification_matches / comparison.compared_frames
        if comparison.compared_frames else 0.0
    )
    mean_abs_error = (comparison.absolute_error_sum / comparison.compared_elements
                      if comparison.compared_elements else 0.0)
    elapsed_seconds = time.monotonic() - started_at
    average_inference_time_us = (
        comparison.inference_time_us_sum / comparison.compared_frames
        if comparison.compared_frames else 0.0
    )
    max_error = max(comparison.max_abs_error_per_feature, default=0)
    reference_max_error = max(
        comparison.reference_max_abs_error_per_feature, default=0
    )
    transport_clean = (
        parser_stats.crc_errors == 0
        and parser_stats.invalid_headers == 0
        and parser_stats.sequence_gaps == 0
        and parser_stats.duplicates_or_reorders == 0
        and parser_stats.inference_failures == 0
        and parser_stats.session_changes == 0
        and reader_queue_drops == 0
        and reader_error is None
    )
    if (comparison.compared_frames and transport_clean and
            comparison.exact_frames == comparison.compared_frames and
            comparison.reference_exact_frames == comparison.compared_frames):
        grade = "A_EXACT"
    elif (comparison.compared_frames and transport_clean and
          comparison.reference_exact_frames == comparison.compared_frames):
        grade = "A_REFERENCE_EXACT_BUILTIN_KERNEL_DIFF"
    elif (comparison.compared_frames and transport_clean and reference_max_error <= 1 and
          reference_class_rate == 1.0):
        grade = "B_REFERENCE_CANDIDATE_REQUIRES_KERNEL_ROUNDING_EXPLANATION"
    else:
        grade = "FAIL"
    report = {
        "grade": grade,
        **asdict(comparison),
        "max_abs_error_per_feature": comparison.max_abs_error_per_feature,
        "reference_max_abs_error_per_feature": (
            comparison.reference_max_abs_error_per_feature
        ),
        "exact_frame_rate": exact_rate,
        "classification_match_rate": class_rate,
        "reference_exact_frame_rate": (
            comparison.reference_exact_frames / comparison.compared_frames
            if comparison.compared_frames else 0.0
        ),
        "reference_classification_match_rate": reference_class_rate,
        "mean_absolute_error": mean_abs_error,
        "reference_mean_absolute_error": (
            comparison.reference_absolute_error_sum / comparison.compared_elements
            if comparison.compared_elements else 0.0
        ),
        "average_inference_time_us": average_inference_time_us,
        "elapsed_seconds": elapsed_seconds,
        "effective_compared_fps": (
            comparison.compared_frames / elapsed_seconds if elapsed_seconds else 0.0
        ),
        "transport_clean": transport_clean,
        "reader_queue_drops": reader_queue_drops,
        "max_queue_depth": max_queue_depth,
        "reader_error": reader_error,
        "parser": asdict(parser_stats),
        "model_sha256": model_sha256,
        "mismatch_directory": str(mismatch_dir) if comparison.saved_mismatches else None,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 0 if grade != "FAIL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
