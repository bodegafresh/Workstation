from __future__ import annotations

import ipaddress
import json
import socket
import urllib.request
from dataclasses import dataclass


@dataclass
class CameraInfo:
    ip: str
    http_port: int
    interface: str | None = None
    status: dict | None = None


def _http_get_json(url: str, timeout: float) -> dict | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = resp.read().decode("utf-8", errors="replace")
            return json.loads(data)
    except Exception:
        return None


def probe_camera(ip: str, port: int, timeout: float) -> dict | None:
    url = f"http://{ip}:{port}/gopro/webcam/status"
    data = _http_get_json(url, timeout)
    if isinstance(data, dict) and "status" in data and "error" in data:
        return data
    return None


def _get_local_ipv4s() -> list[tuple[str, str]]:
    """Return (interface, ip/prefix) pairs using /proc/net/fib_trie is complex; parse `ip -j addr`."""
    import subprocess

    try:
        out = subprocess.run(
            ["ip", "-j", "addr"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if out.returncode != 0:
            return []
        items = json.loads(out.stdout)
    except Exception:
        return []
    res = []
    for it in items:
        iface = it.get("ifname")
        for ai in it.get("addr_info", []):
            if ai.get("family") == "inet":
                res.append((iface, f"{ai.get('local')}/{ai.get('prefixlen')}"))
    return res


def discover_camera(configured_ip: str, port: int, timeout: float) -> CameraInfo | None:
    candidates: list[tuple[str | None, str]] = []
    if configured_ip and configured_ip != "auto":
        candidates.append((None, configured_ip))

    # Known fallback
    candidates.append((None, "172.21.187.51"))

    # USB-like interfaces / same-subnet probing: try .51 in /24 as heuristic
    for iface, cidr in _get_local_ipv4s():
        try:
            net = ipaddress.ip_interface(cidr).network
        except Exception:
            continue
        if net.prefixlen != 24:
            continue
        # Heuristic: GoPro USB often uses 172.2x.x.x or interfaces named enp*u*
        if iface.startswith("enp") and "u" in iface or str(net.network_address).startswith("172.2"):
            guess = str(ipaddress.ip_address(int(net.network_address) + 51))
            candidates.append((iface, guess))

    seen = set()
    for iface, ip in candidates:
        if ip in seen:
            continue
        seen.add(ip)
        status = probe_camera(ip, port, timeout)
        if status is not None:
            return CameraInfo(ip=ip, http_port=port, interface=iface, status=status)
    return None
