"""Kompiuterio adresai vietiniame tinkle (Phone view): kurį rodyti telefonui ir kas gali jungtis.

Windows: GetAdaptersAddresses (iphlpapi) per ctypes - pavadinimai, tipas, ar yra maršrutizatorius. Admin teisių nereikia.
Qt čia nenaudojamas: kviečiama iš foninės gijos.
"""
from __future__ import annotations

import ctypes
import ipaddress
import re
import socket
import sys
from dataclasses import dataclass

_PRIVATE = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
    "100.64.0.0/10",  # Tailscale
    "::1/128", "fc00::/7", "fe80::/10"))
_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
_LINK_LOCAL = ipaddress.ip_network("169.254.0.0/16")
_VIRTUAL = re.compile(r"hyper-v|vethernet|\bwsl\b|virtualbox|vmware|docker|container|loopback|npcap|bluetooth|teredo|"
                      r"isatap|pseudo|\btap\b|\btun\b|wintun|wireguard|openvpn|\bvpn\b|nordlynx|hamachi|radmin|zerotier|"
                      r"virtual", re.I)


@dataclass(frozen=True)
class Adapter:
    ip: str
    name: str  # kaip Windows nustatymuose: „Wi-Fi“, „Ethernet“
    virtual: bool = False
    gateway: bool = False


def _ip(text):
    try:
        ip = ipaddress.ip_address(str(text).split("%", 1)[0])
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def is_private(text: str) -> bool:
    """Ar adresas vietinio tinklo (ne interneto)."""
    ip = _ip(text)
    return ip is not None and any(ip.version == n.version and ip in n for n in _PRIVATE)


def default_ip() -> str:
    """Adresas, kuriuo kompiuteris eina į tinklą. UDP connect nieko nesiunčia."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


# ---------------------------------------------------------------- Windows
class _SockAddr(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("port", ctypes.c_ushort), ("addr", ctypes.c_ubyte * 4)]


class _SocketAddress(ctypes.Structure):
    _fields_ = [("sockaddr", ctypes.POINTER(_SockAddr)), ("length", ctypes.c_int)]


class _Address(ctypes.Structure):  # IP_ADAPTER_UNICAST_ADDRESS / _GATEWAY_ADDRESS pradžia
    pass


_Address._fields_ = [("head", ctypes.c_ulonglong), ("next", ctypes.POINTER(_Address)), ("address", _SocketAddress)]


class _AdapterAddresses(ctypes.Structure):  # IP_ADAPTER_ADDRESSES_LH pradžia
    pass


_AdapterAddresses._fields_ = [
    ("head", ctypes.c_ulonglong), ("next", ctypes.POINTER(_AdapterAddresses)), ("adapter_name", ctypes.c_char_p),
    ("unicast", ctypes.POINTER(_Address)), ("anycast", ctypes.c_void_p), ("multicast", ctypes.c_void_p),
    ("dns", ctypes.c_void_p), ("dns_suffix", ctypes.c_wchar_p), ("description", ctypes.c_wchar_p),
    ("friendly_name", ctypes.c_wchar_p), ("mac", ctypes.c_ubyte * 8), ("mac_len", ctypes.c_uint32),
    ("flags", ctypes.c_uint32), ("mtu", ctypes.c_uint32), ("if_type", ctypes.c_uint32),
    ("oper_status", ctypes.c_uint32), ("ipv6_index", ctypes.c_uint32), ("zones", ctypes.c_uint32 * 16),
    ("prefix", ctypes.c_void_p), ("tx_speed", ctypes.c_uint64), ("rx_speed", ctypes.c_uint64),
    ("wins", ctypes.c_void_p), ("gateway", ctypes.POINTER(_Address))]


def _chain(ptr, limit=256):
    while ptr and limit:
        yield ptr.contents
        ptr = ptr.contents.next
        limit -= 1


def _read_chain(first) -> list:
    """iphlpapi sąrašas -> [Adapter]; tik veikiantys IPv4."""
    out = []
    for a in _chain(first):
        if a.oper_status != 1 or a.if_type == 24:  # neįjungtas / loopback
            continue
        name, desc = a.friendly_name or "", a.description or ""
        for u in _chain(a.unicast):
            sa = u.address.sockaddr
            if sa and sa.contents.family == 2:  # AF_INET
                out.append(Adapter(".".join(map(str, sa.contents.addr)), name or desc,
                                   bool(_VIRTUAL.search(f"{name} {desc}")) or a.if_type == 131, bool(a.gateway)))
    return out


def _windows() -> list:
    fn = ctypes.WinDLL("iphlpapi").GetAdaptersAddresses
    fn.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    fn.restype = ctypes.c_uint32
    size = ctypes.c_uint32(16 * 1024)
    for _ in range(4):
        buf = (ctypes.c_uint64 * (size.value // 8 + 1))()  # lygiavimas 8 baitams
        # be anycast, multicast, DNS; su maršrutizatoriais
        rc = fn(2, 0x2 | 0x4 | 0x8 | 0x80, None, buf, ctypes.byref(size))
        if rc == 0:
            return _read_chain(ctypes.cast(buf, ctypes.POINTER(_AdapterAddresses)))
        if rc != 111:  # ERROR_BUFFER_OVERFLOW: size - kiek reikia
            break
    return []


def _generic() -> list:
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        ips = set()
    return [Adapter(ip, "Network", False, False) for ip in sorted(ips) if not ip.startswith("127.")]


def adapters() -> list:
    """Tinkamiausias pirmas. Virtualūs (Hyper-V, WSL, VirtualBox, VPN...) - tik jei nieko kito nėra."""
    try:
        found = _windows() if sys.platform == "win32" else _generic()
    except (OSError, AttributeError, ValueError):
        found = []
    main = default_ip()
    if main and all(a.ip != main for a in found):
        found.append(Adapter(main, "Network", False, True))
    return rank(found, main)


def rank(found: list, main: str = "") -> list:
    found = [a for a in dict.fromkeys(found) if is_private(a.ip) and not a.ip.startswith("127.")]

    def tail(a):
        return ipaddress.ip_address(a.ip) in _TAILSCALE

    good = [a for a in found if (not a.virtual or tail(a)) and ipaddress.ip_address(a.ip) not in _LINK_LOCAL]
    return sorted(good or found, key=lambda a: (tail(a), a.ip != main, not a.gateway, a.name.lower(), a.ip))
