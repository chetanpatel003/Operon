"""The eval tests' "no network" guard (tests only).

It lets this computer's own sockets through (127.0.0.0/8, ::1, localhost, AF_UNIX) and refuses every other address
and every other name's DNS lookup before anything is sent (F229: asyncio on Windows makes its self-pipe with a
loopback TCP connect, so refusing every connect broke asyncio itself). It watches connect, connect_ex and
getaddrinfo: not UDP sendto, nor a Windows Proactor loop's own ConnectEx to a numeric address."""

import ipaddress
import socket

MESSAGE = "the bake-off touched the network"


def _address(host):
    """`host` as an IP address, or None when it is a name."""
    try:
        ip = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def _local(host) -> bool:
    ip = _address(host)
    return ip.is_loopback if ip is not None else str(host).lower() == "localhost"


def install(monkeypatch) -> list:
    """Guard sockets for one test. Returns what was refused, so a test can see it even if the error was caught."""
    blocked: list = []
    unix = getattr(socket, "AF_UNIX", None)

    def refuse(what):
        blocked.append(what)
        raise AssertionError(MESSAGE)

    def guarded(real):
        def call(sock, address):
            if sock.family != unix and not (isinstance(address, tuple) and _local(address[0])):
                refuse(address)
            return real(sock, address)

        return call

    real_lookup = socket.getaddrinfo

    def lookup(host, *a, **k):
        name = host.decode() if isinstance(host, bytes) else host
        if name and _address(name) is None and not _local(name):  # an address needs no lookup: connect judges it
            refuse(name)
        return real_lookup(host, *a, **k)

    for method in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, method, guarded(getattr(socket.socket, method)))
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return blocked
