#!/usr/bin/env python3
"""Display Cambot 96x96 grayscale USB frames in a local browser."""

import argparse
from datetime import datetime
import glob
import json
import subprocess
import struct
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import serial


MAGIC = b"CAM0"
HEADER = struct.Struct("<4sIIHH")
WIDTH = 96
HEIGHT = 96
PIXELS = WIDTH * HEIGHT

state_lock = threading.Lock()
latest_frame = None
latest_sequence = 0
reader_status = "正在等待 USB 视频帧…"
capture_dir = Path(__file__).resolve().parent.parent / "captures"
recording_dir = Path(__file__).resolve().parent.parent / "recordings"


class RecordingManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.filename = None
        self.deadline = None
        self.fps = 10

    def start(self, filename=None, duration=60):
        with self.lock:
            if self.process is not None:
                return False, self.status_locked()
            recording_dir.mkdir(parents=True, exist_ok=True)
            if filename is None:
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = recording_dir / f"training_{stamp}.mkv"
            else:
                filename = Path(filename)
                filename.parent.mkdir(parents=True, exist_ok=True)
            self.process = subprocess.Popen([
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "rawvideo", "-pixel_format", "gray", "-video_size", "96x96",
                "-framerate", str(self.fps), "-i", "-", "-an",
                "-c:v", "ffv1", "-level", "3", str(filename),
            ], stdin=subprocess.PIPE)
            self.filename = filename
            self.deadline = time.monotonic() + duration if duration else None
            if duration:
                timer = threading.Timer(duration, self.stop)
                timer.daemon = True
                timer.start()
            print(f"Recording: {filename} (lossless FFV1, {self.fps} fps)")
            return True, self.status_locked()

    def write(self, pixels):
        with self.lock:
            if self.process is None:
                return
            try:
                self.process.stdin.write(pixels)
            except (BrokenPipeError, OSError):
                self._stop_locked()

    def stop(self):
        with self.lock:
            self._stop_locked()

    def _stop_locked(self):
        if self.process is None:
            return
        process = self.process
        self.process = None
        self.deadline = None
        try:
            process.stdin.close()
            process.wait(timeout=10)
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
            process.terminate()
        print(f"Recording finished: {self.filename}")

    def status_locked(self):
        active = self.process is not None
        remaining = max(0, int(self.deadline - time.monotonic() + 0.999)) if self.deadline else None
        return {
            "active": active,
            "remaining": remaining,
            "filename": self.filename.name if self.filename else None,
        }

    def status(self):
        with self.lock:
            return self.status_locked()


recording = RecordingManager()


def find_port():
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        raise RuntimeError("没有发现 /dev/cu.usbmodem*，请检查 USB 连接")
    return ports[0]


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if chunk:
            data.extend(chunk)
    return bytes(data)


def usb_reader(port, stopped):
    global latest_frame, latest_sequence, reader_status
    while not stopped.is_set():
        try:
            with serial.Serial(port, 2_000_000, timeout=1) as stream:
                with state_lock:
                    reader_status = f"已连接 {port}，等待首帧…"
                sync = bytearray()
                while not stopped.is_set():
                    sync.extend(read_exact(stream, 1))
                    if len(sync) > len(MAGIC):
                        del sync[:-len(MAGIC)]
                    if bytes(sync) != MAGIC:
                        continue

                    rest = read_exact(stream, HEADER.size - len(MAGIC))
                    magic, sequence, size, width, height = HEADER.unpack(MAGIC + rest)
                    if magic != MAGIC or size != PIXELS or width != WIDTH or height != HEIGHT:
                        sync.clear()
                        continue
                    pixels = read_exact(stream, size)
                    recording.write(pixels)
                    with state_lock:
                        latest_frame = pixels
                        latest_sequence = sequence
                        reader_status = f"USB 正常 · 帧 {sequence}"
                    sync.clear()
        except (OSError, serial.SerialException) as exc:
            with state_lock:
                reader_status = f"USB 连接中断：{exc}，正在重试…"
            time.sleep(1)


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cambot USB · 96×96 Gray</title>
<style>
  body { margin:0; min-height:100vh; display:grid; place-items:center; background:#181a1b;
         color:#eee; font:15px -apple-system,BlinkMacSystemFont,sans-serif; }
  main { text-align:center; }
  canvas { width:min(72vmin,576px); height:min(72vmin,576px); background:#333;
           image-rendering:pixelated; border-radius:8px; box-shadow:0 12px 45px #0009; }
  #status { margin:14px 0 10px; color:#b9c0c7; }
  .buttons { display:flex; justify-content:center; gap:10px; }
  button { border:0; border-radius:7px; padding:9px 18px; cursor:pointer; font-size:14px; }
  button:disabled { cursor:not-allowed; opacity:.55; }
  #record { background:#d9363e; color:white; }
  #recordStatus { min-height:22px; margin-top:10px; color:#ff9ca1; }
</style>
<main>
  <canvas id="view" width="96" height="96"></canvas>
  <div id="status">正在等待 USB 视频帧…</div>
  <div class="buttons">
    <button id="save">保存当前灰度图</button>
    <button id="record">录制 60 秒</button>
  </div>
  <div id="recordStatus"></div>
</main>
<script>
const canvas = document.querySelector('#view');
const ctx = canvas.getContext('2d');
const status = document.querySelector('#status');
const recordButton = document.querySelector('#record');
const recordStatus = document.querySelector('#recordStatus');
const image = ctx.createImageData(96, 96);
let busy = false;
async function update() {
  if (busy) return;
  busy = true;
  try {
    const response = await fetch('/frame?t=' + Date.now(), {cache:'no-store'});
    if (!response.ok) { status.textContent = await response.text(); return; }
    const gray = new Uint8Array(await response.arrayBuffer());
    for (let i=0, p=0; i<gray.length; i++, p+=4) {
      image.data[p]=gray[i]; image.data[p+1]=gray[i]; image.data[p+2]=gray[i]; image.data[p+3]=255;
    }
    ctx.putImageData(image, 0, 0);
    status.textContent = 'USB 正常 · 帧 ' + response.headers.get('X-Sequence') + ' · 96×96 灰度';
  } catch (error) { status.textContent = '读取失败：' + error; }
  finally { busy = false; }
}
setInterval(update, 100);
update();
document.querySelector('#save').onclick = async () => {
  const response = await fetch('/save');
  const result = await response.json();
  status.textContent = result.message;
};
recordButton.onclick = async () => {
  recordButton.disabled = true;
  const response = await fetch('/record/start');
  const result = await response.json();
  if (!response.ok) recordStatus.textContent = result.message;
  await updateRecordingStatus();
};
async function updateRecordingStatus() {
  try {
    const response = await fetch('/record/status?t=' + Date.now(), {cache:'no-store'});
    const result = await response.json();
    recordButton.disabled = result.active;
    recordStatus.textContent = result.active
      ? `● 正在录制：还剩 ${result.remaining} 秒 · ${result.filename}`
      : (result.filename ? `录制完成：${result.filename}` : '');
  } catch (error) {
    recordStatus.textContent = '录制状态读取失败：' + error;
  }
}
setInterval(updateRecordingStatus, 500);
updateRecordingStatus();
</script>
</html>"""


class ViewerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global latest_frame
        path = urlparse(self.path).path
        if path == "/":
            self.send_bytes(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/frame":
            with state_lock:
                frame = latest_frame
                sequence = latest_sequence
                status = reader_status
            if frame is None:
                self.send_bytes(status.encode("utf-8"), "text/plain; charset=utf-8", 503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Sequence", str(sequence))
            self.end_headers()
            self.wfile.write(frame)
            return
        if path == "/save":
            with state_lock:
                frame = latest_frame
                sequence = latest_sequence
            if frame is None:
                self.send_json({"message": "尚未收到视频帧"}, 503)
                return
            capture_dir.mkdir(parents=True, exist_ok=True)
            filename = capture_dir / f"gray96_{int(time.time())}_{sequence}.pgm"
            filename.write_bytes(f"P5\n{WIDTH} {HEIGHT}\n255\n".encode() + frame)
            self.send_json({"message": f"已保存：{filename}"})
            return
        if path == "/record/start":
            with state_lock:
                has_frame = latest_frame is not None
            if not has_frame:
                self.send_json({"message": "尚未收到视频帧，无法开始录制"}, 503)
                return
            started, result = recording.start(duration=60)
            if not started:
                result["message"] = "录像已经在进行中"
                self.send_json(result, 409)
                return
            self.send_json(result)
            return
        if path == "/record/status":
            self.send_json(recording.status())
            return
        self.send_error(404)

    def send_bytes(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, value, status=200):
        self.send_bytes(json.dumps(value, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    def log_message(self, *_args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", help="USB 串口，例如 /dev/cu.usbmodem11101")
    parser.add_argument("--listen", type=int, default=8765, help="本机网页端口")
    parser.add_argument("--record", type=Path, help="将收到的帧无损录制为 MKV 文件")
    parser.add_argument("--fps", type=int, default=10, help="录制视频帧率（默认 10）")
    args = parser.parse_args()
    port = args.port or find_port()

    stopped = threading.Event()
    recording.fps = args.fps
    if args.record:
        recording.start(args.record, duration=None)
    threading.Thread(target=usb_reader, args=(port, stopped), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.listen), ViewerHandler)
    url = f"http://127.0.0.1:{args.listen}/"
    print(f"USB viewer: {url}")
    print(f"Serial port: {port}")
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stopped.set()
        server.server_close()
        recording.stop()


if __name__ == "__main__":
    main()
