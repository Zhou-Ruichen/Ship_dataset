"""Read sonar model identities from swath labels and datagram headers."""

from __future__ import annotations

import gzip
import re
from pathlib import Path
from struct import Struct


SIMRAD2_MODELS = {120, 300, 1002, 2000, 3000, 3001, 3002, 3003, 3004, 3005, 3006, 3007, 3008}
SONAR_MODEL = re.compile(r"(?<![a-z0-9])(em|reson|seabat|seabeam|hs|atlas)[ _-]*(\d{2,5}[a-z0-9]*)(?![a-z0-9])", re.I)

def sonar_model(text: str) -> str | None:
    match = SONAR_MODEL.search(text)
    return "".join(match.groups()).lower() if match else None



# GSF sensor-specific subrecord IDs in the retained MB-System gsf.h.
GSF_SONARS = {
    103: "em12", 104: "em100", 105: "em950", 106: "em121a", 107: "em121", 111: "em1000",
    115: "reson8101", 116: "seabeam2112", 118: "em3000", 119: "em1002", 120: "em300",
    122: "reson8101", 123: "reson8111", 124: "reson8124", 125: "reson8125", 126: "reson8150",
    127: "reson8160", 128: "em120", 129: "em3002", 130: "em3000d", 131: "em3002d", 132: "em121a",
    133: "em710", 134: "em302", 135: "em122", 138: "reson7125", 139: "em2000", 140: "em300",
    141: "em1002", 142: "em2000", 143: "em3000", 144: "em120", 145: "em3002", 146: "em3000d",
    147: "em3002d", 148: "em121a", 149: "em2040",
}
GSF_RECORD = Struct(">II")
FORMAT_SONARS = {32: "seabeam2000", 41: "seabeam2100", 43: "seabeam2100"}
KONGSBERG_MODELS = SIMRAD2_MODELS | {12, 100, 121, 122, 124, 302, 304, 710, 712, 850, 950, 1000, 2040, 2045, 9901, 9902}


def gsf_sonar(stream) -> str | None:
    header = stream.read(GSF_RECORD.size)
    if len(header) != GSF_RECORD.size:
        return None
    size, record = GSF_RECORD.unpack(header)
    version = stream.read(size)
    if record != 1 or not version.startswith(b"GSF-v0"):
        return None
    ping_header_bytes = 56 if version[6:7] >= b"3" else 42
    while len(header := stream.read(GSF_RECORD.size)) == GSF_RECORD.size:
        size, record = GSF_RECORD.unpack(header)
        if record & 0x80000000:
            stream.read(4)
        if record & 0x003FFFFF != 2:
            stream.seek(size, 1)
            continue
        payload = stream.read(size)
        offset = ping_header_bytes
        while offset + 4 <= len(payload):
            sensor_id, length = payload[offset], int.from_bytes(payload[offset + 1:offset + 4], "big")
            if sensor_id in GSF_SONARS:
                return GSF_SONARS[sensor_id]
            offset += 4 + length
        return None
    return None


def kongsberg_sonar(stream, fmt: int) -> str | None:
    kmall = fmt == 261
    header_size = 20 if kmall else 8
    while len(header := stream.read(header_size)) == header_size:
        if kmall:
            if header[4:5] != b"#":
                return None
            order, model = "little", int.from_bytes(header[10:12], "little")
            bathymetry = header[4:8] == b"#MRZ"
        else:
            if header[4] != 2:
                return None
            models = [(order, int.from_bytes(header[6:8], order)) for order in ("little", "big")]
            match = next(((order, model) for order, model in models if model in KONGSBERG_MODELS), None)
            if match is None:
                return None
            order, model = match
            bathymetry = header[5] in {0x44, 0x58, 0xE1, 0xE3, 0xE5}
        if bathymetry and model in KONGSBERG_MODELS:
            return f"em{model}" if model not in {9901, 9902} else "em12"
        remaining = int.from_bytes(header[:4], order) - header_size + (0 if kmall else 4)
        if remaining < 0:
            return None
        stream.seek(remaining, 1)
    return None


def identify_sonar(path: Path, fmt: int | None, label: str) -> str | None:
    name = sonar_model(label) or FORMAT_SONARS.get(fmt)
    if name or fmt not in {56, 57, 58, 59, 121, 261} or not path.is_file():
        return name
    opener = gzip.open if path.suffix.lower() == ".gz" else Path.open
    try:
        with opener(path, "rb") as stream:
            return gsf_sonar(stream) if fmt == 121 else kongsberg_sonar(stream, fmt)
    except (OSError, EOFError):
        return None  # The decoder reports source corruption.
