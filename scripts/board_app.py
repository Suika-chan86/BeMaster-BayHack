"""Identity-bound 4 MiB backup and application-only update (esptool 4.8.1)."""

import argparse
import hashlib
import json
import os
from pathlib import Path

import esptool
from serial.tools.list_ports import comports

ROOT = Path(__file__).resolve().parents[1]
PAIR = Path(os.environ.get("BEMASTER_PAIR_DIR", ROOT.parent / "work/HotspotBench/private"))
IMAGE = ROOT / "firmware/.pio/build/hand/firmware.bin"
BASE = 0x10000
os.umask(0o077)


def check(truth, detail):
    if not truth:
        raise SystemExit(detail)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["backup", "update", "restore"])
    p.add_argument("port")
    p.add_argument("--sha256")
    p.add_argument(
        "--right-only",
        action="store_true",
        help="Use the right-hand image only on the matched right ESP32",
    )
    p.add_argument(
        "--right-four",
        action="store_true",
        help="Select BM4R2 for independent right-hand joints 1, 2, 5 and 6",
    )
    a = p.parse_args()
    check(not a.right_four or a.right_only, "Use --right-only with --right-four")
    check(
        any(x.device == a.port and (x.vid, x.pid) == (0x10C4, 0xEA60) for x in comports()),
        "Missing CP2102",
    )
    dev = esptool.ESP32ROM(a.port, 115200)
    dev.connect()
    mac = bytes(dev.read_mac()).hex()
    sides = [
        name
        for name in ("Left", "Right")
        if json.loads((PAIR / (name + ".json")).read_text())["mac"] == mac
    ]
    check(len(sides) == 1, "Unknown board, no changes")
    side = sides[0]
    if a.right_only:
        check(side == "Right", "Not the matched right board, no write")
    target = "hand_right_pair" if a.right_four else "hand_right"
    image = (
        ROOT / "firmware/.pio/candidate-build" / target / "firmware.bin" if a.right_only else IMAGE
    )
    info = json.loads((PAIR / (side + ".json")).read_text())
    original = (PAIR / info["backup"]).read_bytes()
    check(
        info["side"] == side and info["sha256"] == hashlib.sha256(original).hexdigest(),
        "Primary backup mismatch",
    )
    base = PAIR / (side + "-before-training.bin")
    digest = base.with_suffix(".sha256")
    print(side, a.action, flush=True)
    options = ["--chip", "esp32", "--port", a.port, "--baud", "460800"]
    if a.action == "backup":
        check(not base.exists() and not digest.exists(), "Already backed up, no overwrite")
        esptool.main(options + ["read_flash", "--no-progress", "0", "0x400000", str(base)], esp=dev)
    raw = base.read_bytes()
    check(
        len(raw) == 0x400000
        and raw[0x8000:0x9000] == original[0x8000:0x9000]
        and raw[0xE000:0xE004] == b"\x01\0\0\0",
        "Incompatible board layout",
    )
    before = PAIR / "Wireless-test.bin"
    old = before.read_bytes()
    check(raw[BASE : BASE + len(old)] == old, "Expected prior wireless application not found")
    backup_sha = hashlib.sha256(raw).hexdigest()
    if a.action == "backup":
        with digest.open("x") as f:
            f.write(backup_sha)
        print(side, "verified before-training backup", backup_sha)
        return
    check(digest.read_text() == backup_sha, "Backup has changed")
    data = image.read_bytes()
    if a.right_only:
        version = b"BM4R2 50" if a.right_four else b"BM5R2 50"
        check(version in data, "Application does not match the requested right-hand layout")
    check(
        data[0] == 0xE9 and len(data) <= 0x140000 and hashlib.sha256(data).hexdigest() == a.sha256,
        "Build ID mismatch",
    )
    file = image
    if a.action == "restore":
        n = ((max(len(data), len(old)) + 4095) // 4096) * 4096
        file = PAIR / (side + "-before-training-app.bin")
        file.write_bytes(raw[BASE : BASE + n])
    print(side, "writing 0x10000 only", flush=True)
    esptool.main(options + ["write_flash", "0x10000", str(file)], esp=dev)


if __name__ == "__main__":
    main()
