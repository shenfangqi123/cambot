"""CIM1 USB framing shared by the live viewer and feature validator."""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
import time
import zlib


MAGIC = b"CIM1"
VERSION = 1
FLAG_INFERENCE_OK = 0x01
WIDTH = 96
HEIGHT = 96
IMAGE_BYTES = WIDTH * HEIGHT
FEATURE_COUNT = 8
HEADER = struct.Struct("<4sBBHIIIB3xII")


@dataclass(frozen=True)
class Packet:
    session_id: int
    sequence: int
    inference_ok: bool
    inference_time_us: int
    image: bytes
    features: bytes


@dataclass
class ParserStats:
    packets: int = 0
    crc_errors: int = 0
    crc_error_sequences: list[int] = field(default_factory=list)
    invalid_headers: int = 0
    timeouts: int = 0
    discarded_bytes: int = 0
    sequence_gaps: int = 0
    duplicates_or_reorders: int = 0
    inference_failures: int = 0
    session_changes: int = 0
    last_session_id: int | None = None
    last_sequence: int | None = None

    def accept_sequence(self, session_id: int, sequence: int) -> None:
        if self.last_session_id is not None and session_id != self.last_session_id:
            self.session_changes += 1
            self.last_sequence = None
        if self.last_sequence is not None:
            expected = (self.last_sequence + 1) & 0xFFFFFFFF
            if sequence == expected:
                pass
            elif sequence == self.last_sequence or sequence < self.last_sequence:
                self.duplicates_or_reorders += 1
            else:
                self.sequence_gaps += (sequence - expected) & 0xFFFFFFFF
        self.last_session_id = session_id
        self.last_sequence = sequence


def _read_exact(stream, size: int, deadline: float) -> bytes | None:
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if chunk:
            data.extend(chunk)
            continue
        if time.monotonic() >= deadline:
            return None
    return bytes(data)


def read_packet(stream, stats: ParserStats, timeout: float = 2.0) -> Packet | None:
    """Find and validate the next packet, resynchronizing after corrupt input."""
    sync = bytearray()
    while True:
        deadline = time.monotonic() + timeout
        byte = _read_exact(stream, 1, deadline)
        if byte is None:
            stats.timeouts += 1
            return None
        sync.extend(byte)
        if len(sync) > len(MAGIC):
            del sync[0]
            stats.discarded_bytes += 1
        if bytes(sync) != MAGIC:
            continue

        rest = _read_exact(stream, HEADER.size - len(MAGIC), deadline)
        if rest is None:
            stats.timeouts += 1
            sync.clear()
            continue
        fields = HEADER.unpack(MAGIC + rest)
        magic, version, flags, header_size, session_id, sequence, image_size, feature_count, \
            inference_time_us, expected_crc = fields
        valid = (
            magic == MAGIC
            and version == VERSION
            and header_size == HEADER.size
            and image_size == IMAGE_BYTES
            and feature_count == FEATURE_COUNT
            and flags & ~FLAG_INFERENCE_OK == 0
        )
        if not valid:
            stats.invalid_headers += 1
            sync.clear()
            continue

        payload = _read_exact(stream, image_size + feature_count, deadline)
        if payload is None:
            stats.timeouts += 1
            sync.clear()
            continue
        if zlib.crc32(payload) & 0xFFFFFFFF != expected_crc:
            stats.crc_errors += 1
            if len(stats.crc_error_sequences) < 20:
                stats.crc_error_sequences.append(sequence)
            sync.clear()
            continue

        stats.packets += 1
        stats.accept_sequence(session_id, sequence)
        inference_ok = bool(flags & FLAG_INFERENCE_OK)
        if not inference_ok:
            stats.inference_failures += 1
        return Packet(
            session_id=session_id,
            sequence=sequence,
            inference_ok=inference_ok,
            inference_time_us=inference_time_us,
            image=payload[:image_size],
            features=payload[image_size:],
        )


def encode_packet(packet: Packet) -> bytes:
    """Encode a packet for parser tests; firmware is the production encoder."""
    if len(packet.image) != IMAGE_BYTES or len(packet.features) != FEATURE_COUNT:
        raise ValueError("invalid CIM1 payload size")
    payload = packet.image + packet.features
    flags = FLAG_INFERENCE_OK if packet.inference_ok else 0
    header = HEADER.pack(
        MAGIC, VERSION, flags, HEADER.size, packet.session_id, packet.sequence, IMAGE_BYTES,
        FEATURE_COUNT, packet.inference_time_us, zlib.crc32(payload) & 0xFFFFFFFF,
    )
    return header + payload
