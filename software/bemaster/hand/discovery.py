"""Authenticated, read-only discovery on the Mac's en0 Wi-Fi LAN."""

import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
import subprocess
import sys
import time

PORT = 39073
_PRIVATE = tuple(
    ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def _wifi():
    if sys.platform != "darwin":
        raise RuntimeError("Wi-Fi discovery requires macOS en0")
    info = subprocess.check_output(["/sbin/ifconfig", "en0"], text=True, timeout=3)
    for line in info.splitlines():
        fields = line.split()
        if fields[:1] != ["inet"] or "netmask" not in fields:
            continue
        ip = ipaddress.IPv4Address(fields[1])
        mask = ipaddress.IPv4Address(int(fields[fields.index("netmask") + 1], 16))
        net = ipaddress.IPv4Network((ip, str(mask)), strict=False)
        if net.prefixlen <= 30 and any(net.subnet_of(block) for block in _PRIVATE):
            return ip, net
    raise RuntimeError("Connect en0 to the same private Wi-Fi LAN as the boards")


def resolve(mac: str, master: bytes, hint: str) -> tuple[str, bytes, str]:
    """Return the authenticated board address, current session key and boot ID."""
    if not re.fullmatch(r"[0-9a-f]{12}", mac) or len(master) != 32:
        raise ValueError("Invalid paired board identity or key size")
    local, net = _wifi()

    def usable(addr):
        return addr in net and addr not in (local, net.network_address, net.broadcast_address)

    try:
        previous = ipaddress.IPv4Address(hint)
    except ipaddress.AddressValueError:
        previous = None
    targets = [previous] * 2 if previous is not None and usable(previous) else []
    targets.extend([net.broadcast_address] * 3)
    nonce = secrets.token_hex(16)
    request = f"FIND {mac} {nonce}".encode("ascii")
    packet = request + b" " + hmac.new(master, request, hashlib.sha256).hexdigest().encode("ascii")
    prefix = f"HERE {mac} {nonce} ".encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        # Darwin's IP_BOUND_IF is absent in some Python builds.
        sock.setsockopt(
            socket.IPPROTO_IP, getattr(socket, "IP_BOUND_IF", 25), socket.if_nametoindex("en0")
        )
        sock.bind((str(local), 0))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for dest in targets:
            sock.settimeout(0.5)
            try:
                sock.sendto(packet, (str(dest), PORT))
            except OSError:
                continue
            deadline = time.monotonic() + 0.65
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                sock.settimeout(remaining)
                try:
                    data, (ip, port) = sock.recvfrom(512)
                except TimeoutError:
                    break
                if port != PORT or not usable(ipaddress.IPv4Address(ip)):
                    continue
                if not data.startswith(prefix) or len(data) != len(prefix) + 32 + 1 + 64:
                    continue
                body, _, tag = data.rpartition(b" ")
                boot = body[len(prefix) :]
                if not re.fullmatch(rb"[0-9a-f]{32}", boot):
                    continue
                expected = hmac.new(master, body, hashlib.sha256).hexdigest().encode("ascii")
                if hmac.compare_digest(tag, expected):
                    session = b"SESSION " + mac.encode("ascii") + b" " + boot
                    return (
                        ip,
                        hmac.new(master, session, hashlib.sha256).digest(),
                        boot.decode("ascii"),
                    )
    raise RuntimeError(
        "No authenticated response on en0. Check power, hotspot and client isolation"
    )
