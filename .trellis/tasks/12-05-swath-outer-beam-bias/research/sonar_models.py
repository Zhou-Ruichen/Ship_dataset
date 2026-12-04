"""Read sonar identities from selected source record headers."""
from pathlib import Path
import gzip
import os
import re
import struct
import pandas as pd

os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:8])

OUT = Path("/mnt/data3/ship_work/swath_outer_beam_20261205")
SOURCE = Path("/mnt/data2/00-Data/ship/ncei/derived/mbsystem_environments/"
              "5.8.3beta16-1d9a52ce+48093946+readfix/source")
MODEL_IDS = {12, 100, 120, 122, 124, 300, 302, 304, 710, 712, 850,
             1000, 1002, 2000, 2040, 2045, 3000, 3001, 3002}
GSF_IDS = {int(v): k for k, v in re.findall(
    r"#define GSF_SWATH_BATHY_SUBRECORD_(\w+)_SPECIFIC\s+(\d+)u",
    (SOURCE / "src/gsf/gsf.h").read_text())}


def gsf_model(stream, header):
    major = int(re.search(rb"GSF-v(\d+)", header).group(1))
    stream.seek(0)
    while True:
        record_header = stream.read(8)
        if not record_header:
            return "GSF_unspecified"
        size, record = struct.unpack(">II", record_header)
        if record & 0x80000000:
            stream.read(4)
        data = stream.read(size)
        if record & 0x3FFFFF != 2:
            continue
        offset = 56 if major > 2 else 42
        while offset + 4 <= len(data):
            sub = int.from_bytes(data[offset:offset + 4], "big")
            kind, length = sub >> 24, sub & 0xFFFFFF
            if kind in GSF_IDS:
                if GSF_IDS[kind] == "KMALL":
                    model = int.from_bytes(data[offset + 8:offset + 10], "big")
                    return f"EM{model}"
                return GSF_IDS[kind]
            offset += 4 + length
        return "GSF_unspecified"


def identify(row):
    opener = gzip.open if row.source_path.endswith(".gz") else open
    with opener(row.source_path, "rb") as stream:
        h = stream.read(32)
        if row.mb_format in {56, 57, 58, 59}:
            # Installation records in processing formats can use a generic
            # model label; use the first runtime-parameter/bathymetry label.
            stream.seek(0)
            bath_types = {0x52, 0x44, 0x58, 0xE1, 0xE3, 0xE5}
            endian = ("big" if int.from_bytes(h[6:8], "big") in MODEL_IDS else "little")
            while True:
                length = stream.read(4)
                if not length:
                    return "EM_unspecified"
                size = int.from_bytes(length, endian)
                record = stream.read(size)
                if len(record) < 4:
                    return "EM_unspecified"
                if record[0] == 2 and record[1] in bath_types:
                    values = [int.from_bytes(record[2:4], order)
                              for order in ["little", "big"]]
                    return next((f"EM{v}" for v in values if v in MODEL_IDS),
                                "EM_unspecified")
        if row.mb_format == 261:
            return f"EM{int.from_bytes(h[10:12], 'little')}"
        if row.mb_format == 121:
            return gsf_model(stream, h)
        return {15: "SeaBeam_URI_VAX", 41: "SeaBeam_2100", 43: "SeaBeam_2100",
                94: "SeaBeam_XSE", 183: "Hydrosweep_DS2"}[row.mb_format]


def main():
    f = pd.read_parquet(OUT / "selected_files.parquet")
    f["sonar_model"] = [identify(r) for r in f.itertuples(index=False)]
    f[["cruise", "filekey", "mb_format", "sonar_model", "decade"]].to_parquet(
        OUT / "sonar_models.parquet", index=False)
    print(f.groupby(["mb_format", "sonar_model"]).size().to_string())


if __name__ == "__main__":
    main()
