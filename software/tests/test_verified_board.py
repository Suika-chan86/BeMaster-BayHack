"""Exercise app0 updates in RAM only, without importing esptool or opening serial ports."""

import hashlib
import json
import struct
from types import SimpleNamespace

import pytest

from scripts import verified_board as vb

PORT = "/dev/fake-board"
USB = SimpleNamespace(device=PORT, vid=0x10C4, pid=0xEA60)
MAC = {"Left": "123456780001", "Right": "123456780002"}
TABLE = b"".join(
    struct.pack("<HBBII16sI", 0x50AA, kind, slot, offset, size, name, 0)
    for kind, slot, offset, size, name in (
        (1, 2, 0x9000, 0x5000, b"nvs"),
        (1, 0, 0xE000, 0x2000, b"otadata"),
        (0, 0x10, 0x10000, vb.SIZE, b"app0"),
        (0, 0x11, 0x150000, vb.SIZE, b"app1"),
        (1, 0x99, 0x290000, 0x1000, b"eeprom"),
        (1, 0x82, 0x291000, 0x16F000, b"spiffs"),
    )
).ljust(4096, b"\xff")


class Stub:
    secure_download_mode = False
    CHIP_DETECT_MAGIC_REG_ADDR = 0x40001000
    CHIP_DETECT_MAGIC_VALUE = (0xF01D83,)

    def __init__(self, flash):
        self.flash = flash
        self.mac = MAC["Right"]
        self._port = SimpleNamespace(close=lambda: None)
        self.calls = []
        self.writes = []
        self.damage = None
        self.bin_image = SimpleNamespace(LoadFirmwareImage=self.load)
        self.__version__ = "4.8.1"

    def ESP32ROM(self, port, baud):
        assert port == PORT and baud == 115200
        self.calls.append("open")
        return self

    def connect(self):
        self.calls.append("connect")

    def read_reg(self, reg):
        return self.CHIP_DETECT_MAGIC_VALUE[0]

    def get_secure_boot_enabled(self):
        return False

    def get_flash_encryption_enabled(self):
        return False

    def read_mac(self):
        return bytes.fromhex(self.mac)

    def run_stub(self):
        return self

    def change_baud(self, rate):
        assert rate == 460800

    def detect_flash_size(self, dev):
        return "4MB"

    def flash_set_parameters(self, size):
        assert size == vb.FLASH

    def load(self, chip, source):
        data = source.read()
        return SimpleNamespace(
            chip_id=0,
            append_digest=True,
            stored_digest=b"ok",
            calc_digest=b"bad" if b"bad_image" in data else b"ok",
            checksum=3,
            calculate_checksum=lambda: 3,
            data_length=len(data) - 32,
        )

    def read_flash(self, address, size):
        return bytes(self.flash[address : address + size])

    def flash_md5sum(self, address, size):
        return hashlib.md5(self.read_flash(address, size)).hexdigest()

    def write_flash(self, dev, args):
        assert dev.WRITE_FLASH_ATTEMPTS == 1
        assert not (args.force or args.erase_all or args.encrypt)
        ((offset, source),) = args.addr_filename
        assert offset == vb.BASE
        data = source.read()
        assert 0 < len(data) <= vb.SIZE and len(data) % 4096 == 0
        # A verified copy must already be durable at the first flash write.
        current = self.read_flash(vb.BASE, vb.SIZE)
        assert any(path.read_bytes() == current for path in vb.PAIR.glob("verified-app/*/app0.bin"))
        self.flash[offset : offset + len(data)] = data
        self.writes.append(data)
        if self.damage is not None:
            self.flash[self.damage] ^= 1

    def hard_reset(self):
        self.calls.append("reset")

    def invoke(self, op, *flags, ports=(USB,)):
        return vb.execute(vb.arguments([op, PORT, *flags]), self, ports)


@pytest.fixture
def device(tmp_path, monkeypatch):
    pair = tmp_path / "pair"
    pair.mkdir()
    monkeypatch.setattr(vb, "PAIR", pair)
    monkeypatch.setattr(vb, "BUILD", tmp_path / "build")
    flash = bytearray(b"\xff" * vb.FLASH)
    flash[0x8000:0x9000] = TABLE
    flash[0xE000:0xE004] = b"\x01\0\0\0"
    wireless = b"\xe9legacy"
    (pair / "Wireless-test.bin").write_bytes(wireless)
    flash[vb.BASE : vb.BASE + len(wireless)] = wireless
    for side, mac in MAC.items():
        name = side + "-original.bin"
        (pair / name).write_bytes(flash)
        meta = {"side": side, "mac": mac, "backup": name, "sha256": vb.sha(flash)}
        (pair / (side + ".json")).write_text(json.dumps(meta))
        (pair / (side + "-session.json")).write_text(json.dumps({"mac": mac, "persistent": True}))
        (pair / (side + "-before-training.bin")).write_bytes(flash)
        (pair / (side + "-before-training.sha256")).write_text(vb.sha(flash))
        folder, marker = vb.IMAGES[side]
        (vb.BUILD / folder).mkdir(parents=True)
        (vb.BUILD / folder / "firmware.bin").write_bytes(b"\xe9" + marker + b"A" * 5000)
    flash[0x9000:0x9020] = b"n" * 32
    flash[vb.BASE : vb.BASE + 0x3000] = b"\xe9" + b"d" * 0x2FFF
    return Stub(flash)


def image(side="Right"):
    return vb.BUILD / vb.IMAGES[side][0] / "firmware.bin"


@pytest.mark.parametrize("side", ["Left", "Right"])
def test_auto_select_backup_update_and_full_rollback(device, side):
    device.mac = MAC[side]
    before = bytes(device.flash)
    token = device.invoke(
        "update",
        "--left-sha256",
        vb.sha(image("Left").read_bytes()),
        "--right-sha256",
        vb.sha(image().read_bytes()),
    )
    assert device.calls[-1] == "reset"
    assert device.writes == [image(side).read_bytes().ljust(8192, b"\xff")]
    assert before[: vb.BASE] == device.flash[: vb.BASE]
    assert before[vb.BASE + 8192 :] == device.flash[vb.BASE + 8192 :]
    app = before[vb.BASE : vb.BASE + vb.SIZE]
    prior = vb.PAIR / "verified-app" / token / "app0.bin"
    assert prior.read_bytes() == app
    restore_token = device.invoke("restore", "--backup-id", token, "--sha256", vb.sha(app))
    assert restore_token != token and prior.read_bytes() == app
    assert before == device.flash


def test_separate_backups_do_not_overwrite_or_cross_boards(device):
    first, second = device.invoke("backup"), device.invoke("backup")
    assert first != second
    device.mac = MAC["Left"]
    with pytest.raises(SystemExit, match="Rollback"):
        device.invoke(
            "restore", "--backup-id", first, "--sha256", vb.sha(device.read_flash(vb.BASE, vb.SIZE))
        )
    assert not device.writes


@pytest.mark.parametrize("damage", [vb.BASE + 10, vb.BASE + vb.SIZE - 1, 0x9000])
def test_failed_verification_never_reports_success_or_reboots(device, damage):
    device.damage = damage
    with pytest.raises(SystemExit, match="readback|NVS"):
        device.invoke("update", "--sha256", vb.sha(image().read_bytes()))
    assert "reset" not in device.calls
    assert len(device.writes) == 1
    assert len(list((vb.PAIR / "verified-app").iterdir())) == 1


@pytest.mark.parametrize(
    "error",
    [
        "mac",
        "session",
        "primary",
        "secondary",
        "ota",
        "partition",
        "chip_digest",
        "image_sha",
        "wrong_side",
        "checksum",
        "too_long",
    ],
)
def test_identity_originals_layout_and_digest_fail_closed(device, error):
    digest = vb.sha(image().read_bytes())
    if error == "mac":
        device.mac = "ffffffffffff"
    elif error == "session":
        (vb.PAIR / "Right-session.json").write_text('{"mac":"bad","persistent":true}')
    elif error == "primary":
        (vb.PAIR / "Right-original.bin").write_bytes(b"corrupt")
    elif error == "secondary":
        (vb.PAIR / "Right-before-training.sha256").write_text("0" * 64)
    elif error == "ota":
        device.flash[0xE000] = 2
    elif error == "partition":
        device.flash[0x8000] = 0
    elif error == "chip_digest":
        device.flash_md5sum = lambda *_: "0" * 32
    elif error == "image_sha":
        digest = "0" * 64
    else:
        if error == "wrong_side":
            image().write_bytes(image("Left").read_bytes())
        if error == "checksum":
            image().write_bytes(image().read_bytes() + b"bad_image")
        if error == "too_long":
            image().write_bytes(image().read_bytes().ljust(vb.SIZE + 1, b"x"))
        digest = vb.sha(image().read_bytes())
    with pytest.raises(SystemExit):
        device.invoke("update", "--sha256", digest)
    assert not device.writes


def test_usb_and_esptool_checks_precede_open(device):
    with pytest.raises(SystemExit, match="CP2102"):
        device.invoke("backup", ports=[SimpleNamespace(device=PORT, vid=0, pid=0)])
    device.__version__ = "5"
    with pytest.raises(SystemExit, match="4.8.1"):
        device.invoke("backup")
    assert not device.calls


def test_restore_after_interrupted_write_keeps_damaged_snapshot(device):
    initial = bytes(device.flash)
    device.damage = vb.BASE
    with pytest.raises(SystemExit, match="readback"):
        device.invoke("update", "--sha256", vb.sha(image().read_bytes()))
    token = next((vb.PAIR / "verified-app").iterdir()).name
    device.damage = None
    device.invoke(
        "restore",
        "--backup-id",
        token,
        "--sha256",
        vb.sha(initial[vb.BASE : vb.BASE + vb.SIZE]),
    )
    assert bytes(device.flash) == initial


@pytest.mark.parametrize(("actual", "requested"), [("Left", "Right"), ("Right", "Left")])
def test_reject_wrong_expected_side_before_writing(device, actual, requested):
    device.mac = MAC[actual]
    digest = vb.sha(image(actual).read_bytes())
    with pytest.raises(SystemExit, match="Unexpected paired hand"):
        device.invoke("update", "--sha256", digest, "--expect-side", requested)
    assert not device.writes and not (vb.PAIR / "verified-app").exists()


@pytest.mark.parametrize("side", ["Left", "Right"])
def test_expected_side_and_matching_score_image(device, side):
    device.mac = MAC[side]
    data = image(side).read_bytes()
    device.invoke("update", "--sha256", vb.sha(data), "--expect-side", side)
    assert device.writes == [data.ljust(8192, b"\xff")]
    assert device.calls[-1] == "reset"
