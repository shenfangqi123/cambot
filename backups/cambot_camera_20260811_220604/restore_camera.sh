#!/usr/bin/env bash
set -euo pipefail

CAMBOT_BACKUP_DIR="$(cd "$(dirname "$0")" && pwd)"
CAMBOT_SERIAL_PORT="${1:-/dev/cu.usbmodem11101}"
CAMBOT_IDF_EXPORT="/Users/shenfangqi/esp/esp-idf-v5.4.4/export.sh"

if [[ ! -e "$CAMBOT_SERIAL_PORT" ]]; then
  echo "找不到串口：$CAMBOT_SERIAL_PORT"
  echo "用法：$0 /dev/cu.usbmodemXXXX"
  exit 1
fi

if ! python -c 'import esptool' >/dev/null 2>&1; then
  if [[ ! -f "$CAMBOT_IDF_EXPORT" ]]; then
    echo "找不到 ESP-IDF 环境：$CAMBOT_IDF_EXPORT"
    exit 1
  fi
  source "$CAMBOT_IDF_EXPORT"
fi

echo "即将把 Cambot 相机固件烧录到 $CAMBOT_SERIAL_PORT"
python -m esptool \
  --chip esp32s3 \
  --port "$CAMBOT_SERIAL_PORT" \
  --baud 460800 \
  --before default-reset \
  --after hard-reset \
  write-flash \
  --flash-mode dio \
  --flash-freq 80m \
  --flash-size 16MB \
  0x0 "$CAMBOT_BACKUP_DIR/firmware/bootloader.bin" \
  0x8000 "$CAMBOT_BACKUP_DIR/firmware/partition-table.bin" \
  0x10000 "$CAMBOT_BACKUP_DIR/firmware/cambot_camera.bin"

echo "恢复完成。"
