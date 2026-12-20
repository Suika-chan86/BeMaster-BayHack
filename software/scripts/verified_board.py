"""Back up and verify an ESP32 app0 transaction on one paired CP2102.

Disconnect actuator power before using this USB utility. The legacy board_app.py
commands stay independent. Each transaction keeps the complete original app0.
"""

import argparse
import hashlib
import io
import json
import os
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAIR = Path(os.environ.get("BEMASTER_PAIR_DIR", ROOT.parent / "work/HotspotBench/private"))
BUILD = ROOT / "firmware/.pio/verified-build"
IMAGES = {"Left": ("score_left", b"BM6L 50"), "Right": ("score_right", b"BM6R 50")}
BASE = 0x10000
SIZE = 0x140000
FLASH = 0x400000
# Exact 4 KiB legacy partition table in both paired backups (see legacy_table.c).
TABLE_SHA = "59847e0924a5d436a786a3a3f0cb4a24c4cba4262ef1f55dae2237847dc23ec7"


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("action", choices=("backup", "update", "restore"))
    p.add_argument("port")
    p.add_argument("--sha256", help="SHA-256 of the selected image or complete restore snapshot")
    p.add_argument("--left-sha256")
    p.add_argument("--right-sha256")
    p.add_argument("--backup-id", help="ID printed by the original backup or update")
    p.add_argument("--expect-side", choices=tuple(IMAGES), help="Require a specific paired hand")
    a = p.parse_args(argv)
    for digest in (a.sha256, a.left_sha256, a.right_sha256):
        if digest is not None and not re.fullmatch("[0-9a-f]{64}", digest):
            p.error("Expected a lowercase SHA-256 digest")
    pair = a.left_sha256 or a.right_sha256
    if a.action == "backup":
        if pair or a.sha256 or a.backup_id:
            p.error("backup only takes a port")
    elif a.action == "update":
        if a.backup_id or not (
            (a.sha256 and not pair) or (not a.sha256 and a.left_sha256 and a.right_sha256)
        ):
            p.error("update requires --sha256 or both --left-sha256 and --right-sha256")
    elif pair or not a.sha256 or not re.fullmatch("[0-9a-f]{24}", a.backup_id or ""):
        p.error("restore requires --backup-id and --sha256 from the saved app0 snapshot")
    return a


def identify(mac):
    sides = {}
    for side in IMAGES:
        meta = json.loads((PAIR / (side + ".json")).read_bytes())
        session = json.loads((PAIR / (side + "-session.json")).read_bytes())
        board = meta["mac"]
        require(
            meta["side"] == side
            and re.fullmatch("[0-9a-f]{12}", board)
            and session["mac"] == board
            and session["persistent"] is True
            and board not in sides,
            "Missing, ambiguous or inconsistent paired identity",
        )
        sides[board] = meta
    require(mac in sides, "Unknown ESP32 MAC, refusing to write")
    return sides[mac]


def legacy_layout(meta):
    """Authenticate both pre-existing backups for this exact board."""
    side = meta["side"]
    name = meta["backup"]
    require(Path(name).name == name, "Invalid original backup name")
    primary = (PAIR / name).read_bytes()
    require(len(primary) == FLASH and sha(primary) == meta["sha256"], "Primary backup mismatch")
    base = PAIR / (side + "-before-training.bin")
    second = base.read_bytes()
    require(
        len(second) == FLASH and sha(second) == base.with_suffix(".sha256").read_text().strip(),
        "Before-training backup mismatch",
    )
    table = second[0x8000:0x9000]
    ota = second[0xE000:BASE]
    old = (PAIR / "Wireless-test.bin").read_bytes()
    require(
        table == primary[0x8000:0x9000]
        and sha(table) == TABLE_SHA
        and ota[:4] == b"\x01\0\0\0"
        and old[:1] == b"\xe9"
        and len(old) <= SIZE
        and second[BASE : BASE + len(old)] == old,
        "Incompatible partition table, OTA selection or legacy application",
    )
    return table, ota


def check_image(tool, data, side=None):
    require(0 < len(data) <= SIZE and data[:1] == b"\xe9", "Bad ESP32 image size or magic")
    image = tool.bin_image.LoadFirmwareImage("esp32", io.BytesIO(data))
    require(
        image.chip_id == 0
        and image.append_digest
        and image.stored_digest == image.calc_digest
        and image.checksum == image.calculate_checksum(),
        "Application checksum or chip type mismatch",
    )
    if side is not None:
        require(
            image.data_length + 32 == len(data)
            and all((marker in data) == (s == side) for s, (_, marker) in IMAGES.items()),
            "Unexpected layout or hand in application",
        )


def load_snapshot(meta, token, digest):
    directory = PAIR / "verified-app" / token
    manifest = json.loads((directory / "manifest.json").read_bytes())
    data = (directory / "app0.bin").read_bytes()
    require(
        manifest["side"] == meta["side"]
        and manifest["mac"] == meta["mac"]
        and manifest["id"] == token
        and manifest["offset"] == BASE
        and manifest["size"] == len(data) == SIZE
        and manifest["sha256"] == digest == sha(data),
        "Rollback identity, size or digest mismatch",
    )
    return data


def snapshot(meta, data):
    token = secrets.token_hex(12)
    directory = PAIR / "verified-app" / token
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    manifest = {
        "id": token,
        "side": meta["side"],
        "mac": meta["mac"],
        "offset": BASE,
        "size": SIZE,
        "sha256": sha(data),
    }
    for name, raw in (("app0.bin", data), ("manifest.json", json.dumps(manifest).encode())):
        with (directory / name).open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    require(load_snapshot(meta, token, manifest["sha256"]) == data, "Backup readback failed")
    print(meta["side"], "app0 backup:", token, "sha256:", manifest["sha256"], flush=True)
    return token


def read_exact(dev, address, size):
    data = dev.read_flash(address, size)
    require(len(data) == size, "Incomplete flash read")
    return data


def program(tool, dev, payload):
    # Never let esptool reopen a port and retry a write without validating its MAC.
    dev.WRITE_FLASH_ATTEMPTS = 1
    source = io.BytesIO(payload)
    source.name = "app0.bin"
    tool.write_flash(
        dev,
        argparse.Namespace(
            addr_filename=[(BASE, source)],
            flash_mode="keep",
            flash_freq="keep",
            flash_size="keep",
            erase_all=False,
            force=False,
            encrypt=False,
            encrypt_files=None,
            compress=True,
            no_compress=False,
            no_stub=False,
            verify=False,
        ),
    )


def execute(a, tool, ports):
    require(tool.__version__ == "4.8.1", "Use esptool 4.8.1")
    matches = [p for p in ports if p.device == a.port]
    require(
        len(matches) == 1 and (matches[0].vid, matches[0].pid) == (0x10C4, 0xEA60),
        "Expected a CP2102 on the specified USB port",
    )
    rom = tool.ESP32ROM(a.port, 115200)
    try:
        rom.connect()
        require(
            not rom.secure_download_mode
            and rom.read_reg(rom.CHIP_DETECT_MAGIC_REG_ADDR) in rom.CHIP_DETECT_MAGIC_VALUE
            and not rom.get_secure_boot_enabled()
            and not rom.get_flash_encryption_enabled(),
            "Unsupported chip or flash security mode",
        )
        meta = identify(bytes(rom.read_mac()).hex())
        side = meta["side"]
        require(not a.expect_side or a.expect_side == side, "Unexpected paired hand, no write")
        print(side, a.action, flush=True)
        table, ota = legacy_layout(meta)
        if a.action == "update":
            folder, _ = IMAGES[side]
            data = (BUILD / folder / "firmware.bin").read_bytes()
            expected = a.sha256 or (a.left_sha256 if side == "Left" else a.right_sha256)
            require(sha(data) == expected, "Firmware SHA-256 mismatch")
            check_image(tool, data, side)
            payload = data.ljust((len(data) + 4095) & ~4095, b"\xff")
        elif a.action == "restore":
            payload = load_snapshot(meta, a.backup_id, a.sha256)
            check_image(tool, payload)

        dev = rom.run_stub()
        dev.change_baud(460800)
        require(tool.detect_flash_size(dev) == "4MB", "Expected 4 MiB flash")
        dev.flash_set_parameters(FLASH)
        prefix = read_exact(dev, 0, BASE)
        require(
            prefix[0x8000:0x9000] == table and prefix[0xE000:] == ota,
            "Live partition table or OTA selection differs from the verified backup",
        )
        print(side, "reading complete app0 before any write", flush=True)
        current = read_exact(dev, BASE, SIZE)
        require(
            dev.flash_md5sum(BASE, SIZE) == hashlib.md5(current).hexdigest(),
            "Device and snapshot digest differ",
        )
        require(bytes(dev.read_mac()).hex() == meta["mac"], "Board identity changed")
        token = snapshot(meta, current)
        if a.action != "backup":
            # A failed earlier transaction may leave a damaged application.
            # Keep its bytes but allow recovery from a known-good snapshot.
            if a.action == "update":
                check_image(tool, current)
            expected = payload + current[len(payload) :]
            require(bytes(dev.read_mac()).hex() == meta["mac"], "Board identity changed")
            if expected != current:
                print(side, "writing app0 at 0x10000 only", flush=True)
                program(tool, dev, payload)
            print(side, "reading back app0 and checking preserved configuration", flush=True)
            require(read_exact(dev, BASE, SIZE) == expected, "App0 readback failed")
            require(read_exact(dev, 0, BASE) == prefix, "Bootloader, NVS or OTA data changed")
            require(bytes(dev.read_mac()).hex() == meta["mac"], "Board identity changed")
            print(side, "verified app0 SHA-256:", sha(expected), flush=True)
        dev.hard_reset()
        return token
    finally:
        rom._port.close()


if __name__ == "__main__":
    os.umask(0o077)
    args = arguments()
    import esptool
    from serial.tools.list_ports import comports

    execute(args, esptool, comports())
