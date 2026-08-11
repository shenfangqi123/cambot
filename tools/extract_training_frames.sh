#!/usr/bin/env bash
set -euo pipefail

recording_dir="${1:-$(cd "$(dirname "$0")/.." && pwd)/recordings}"
dataset_dir="${2:-$(cd "$(dirname "$0")/.." && pwd)/dataset}"
interval_seconds="${3:-1}"
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
training_python="${TRAINING_PYTHON:-$project_dir/.venv/bin/python}"
head_model="${HEAD_MODEL:-$project_dir/model/head_classifier_int8.tflite}"
quarantine_dir="$dataset_dir/review_headless"
review_manifest="$quarantine_dir/suspects.csv"

command -v ffmpeg >/dev/null || { echo "ffmpeg is required" >&2; exit 1; }
mkdir -p "$dataset_dir/head" "$dataset_dir/headless"
[[ -x "$training_python" ]] || { echo "Training Python not found: $training_python" >&2; exit 1; }
[[ -f "$head_model" ]] || { echo "Head model not found: $head_model" >&2; exit 1; }
mkdir -p "$quarantine_dir"

manifest="$dataset_dir/manifest.csv"
printf 'path,label,source,interval_seconds\n' > "$manifest"

found=0
while IFS= read -r -d '' video; do
    found=1
    filename="$(basename "$video")"
    stem="${filename%.*}"
    case "$stem" in
        *_headless) label="headless" ;;
        *_head) label="head" ;;
        *) echo "Skipping unlabelled recording: $filename" >&2; continue ;;
    esac

    # fps=1/interval performs timestamp-based sampling; gray preserves the model input format.
    ffmpeg -hide_banner -loglevel error -y -i "$video" \
        -vf "fps=1/${interval_seconds},scale=96:96:flags=area,format=gray" \
        -start_number 0 "$dataset_dir/$label/${stem}_t%06d.png"

    if [[ "$label" == "headless" ]]; then
        "$training_python" "$project_dir/tools/quarantine_suspect_headless.py" \
            --model "$head_model" \
            --frames "$dataset_dir/headless" \
            --stem "$stem" \
            --quarantine "$quarantine_dir" \
            --manifest "$review_manifest"
    fi
done < <(find "$recording_dir" -maxdepth 1 -type f -name '*.mkv' -print0 | sort -z)

(( found == 1 )) || { echo "No MKV recordings found in $recording_dir" >&2; exit 1; }

for label in head headless; do
    while IFS= read -r -d '' image; do
        relative="${image#"$dataset_dir/"}"
        basename="$(basename "$image")"
        source="${basename%_t??????.png}.mkv"
        printf '%s,%s,%s,%s\n' "$relative" "$label" "$source" "$interval_seconds" >> "$manifest"
    done < <(find "$dataset_dir/$label" -maxdepth 1 -type f -name '*.png' -print0 | sort -z)
done

echo "Dataset written to $dataset_dir"
