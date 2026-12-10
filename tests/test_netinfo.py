"""Tests for ``app/netinfo.py``.

No real network traffic happens here:

* the private-IP lookup is tested with a fake ``socket`` module;
* the public-IP lookup is tested with ``httpx.MockTransport``, which answers
  requests from a function instead of the internet.
"""

import httpx
import pytest

import app.netinfo as netinfo
from app.netinfo import _fetch_ip, format_ips, get_private_ip, get_public_ips


# --------------------------------------------------------------------------- #
# format_ips - pure text formatting
# --------------------------------------------------------------------------- #
def test_format_ips_shows_ipv4_as_primary():
    """IPv4 is the preferred address and is tagged '(IPv4)'."""
    text = format_ips("192.168.1.10", "203.0.113.5", None)

    assert "🌐 Network" in text
    assert "Private: 192.168.1.10" in text
    assert "Public:  203.0.113.5 (IPv4)" in text


def test_format_ips_uses_ipv6_when_no_ipv4():
    """Without IPv4, the IPv6 fallback is shown instead."""
    text = format_ips("192.168.1.10", None, "2001:db8::1")

    assert "Public:  2001:db8::1 (IPv6)" in text


def test_format_ips_prefers_ipv4_over_ipv6():
    """When both are known, only IPv4 is displayed."""
    text = format_ips("10.0.0.2", "198.51.100.7", "2001:db8::1")

    assert "(IPv4)" in text
    assert "2001:db8::1" not in text


def test_format_ips_reports_unavailable():
    """No public address at all is stated plainly."""
    text = format_ips("10.0.0.2", None, None)

    assert "Public:  unavailable" in text


# --------------------------------------------------------------------------- #
# get_private_ip - fake socket module
# --------------------------------------------------------------------------- #
class _FakeSocket:
    """Minimal stand-in for a UDP socket used by the lookup."""

    def __init__(self, address, fail):
        self._address = address
        self._fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def connect(self, _target):
        if self._fail:
            raise OSError("no route to host")

    def getsockname(self):
        return (self._address, 54321)


class _FakeSocketModule:
    """Stand-in for the ``socket`` module with controllable results."""

    AF_INET = 2
    SOCK_DGRAM = 2

    def __init__(self, udp_address=None, udp_fails=False, host_address=None):
        self._udp_address = udp_address
        self._udp_fails = udp_fails
        self._host_address = host_address

    def socket(self, *_args):
        return _FakeSocket(self._udp_address, self._udp_fails)

    def gethostname(self):
        return "test-host"

    def gethostbyname(self, _host):
        if self._host_address is None:
            raise OSError("cannot resolve hostname")
        return self._host_address


def test_private_ip_from_udp_socket(monkeypatch):
    """The normal path: the kernel reports the LAN address."""
    monkeypatch.setattr(netinfo, "socket", _FakeSocketModule(udp_address="192.168.0.42"))

    assert get_private_ip() == "192.168.0.42"


def test_private_ip_rejects_zero_address(monkeypatch):
    """A 0.x.x.x address means 'no route', so the hostname fallback is used."""
    fake = _FakeSocketModule(udp_address="0.0.0.0", host_address="192.168.0.7")
    monkeypatch.setattr(netinfo, "socket", fake)

    assert get_private_ip() == "192.168.0.7"


def test_private_ip_rejects_loopback_from_hostname(monkeypatch):
    """A 127.x.x.x hostname answer is useless, so the result is 'unknown'."""
    fake = _FakeSocketModule(udp_fails=True, host_address="127.0.1.1")
    monkeypatch.setattr(netinfo, "socket", fake)

    assert get_private_ip() == "unknown"


def test_private_ip_returns_unknown_when_everything_fails(monkeypatch):
    """Both lookups failing must be a graceful 'unknown', never an exception."""
    fake = _FakeSocketModule(udp_fails=True, host_address=None)
    monkeypatch.setattr(netinfo, "socket", fake)

    assert get_private_ip() == "unknown"


# --------------------------------------------------------------------------- #
# _fetch_ip / get_public_ips - fake HTTP transport
# --------------------------------------------------------------------------- #
# Remember the real constructor: the helper below must not use the patched one.
_REAL_CLIENT = httpx.AsyncClient


def _client(handler):
    """Build an httpx client that answers via ``handler`` instead of the network."""
    return _REAL_CLIENT(transport=httpx.MockTransport(handler))


async def test_fetch_ip_reads_the_expected_field():
    """The address is taken from the documented JSON field and trimmed."""
    def handler(_request):
        return httpx.Response(200, json={"YourFuckingIPAddress": "  203.0.113.9 "})

    async with _client(handler) as client:
        assert await _fetch_ip(client, "https://example.test") == "203.0.113.9"


async def test_fetch_ip_missing_field_returns_none():
    """A JSON body without the address field is not an error, just 'no answer'."""
    def handler(_request):
        return httpx.Response(200, json={"ip": "1.2.3.4"})

    async with _client(handler) as client:
        assert await _fetch_ip(client, "https://example.test") is None


async def test_fetch_ip_blank_field_returns_none():
    """A whitespace-only address is treated as missing."""
    def handler(_request):
        return httpx.Response(200, json={"YourFuckingIPAddress": "   "})

    async with _client(handler) as client:
        assert await _fetch_ip(client, "https://example.test") is None


async def test_fetch_ip_raises_on_http_error():
    """_fetch_ip itself propagates HTTP errors; get_public_ips is the one that
    swallows them.  Pinning this makes the layering explicit."""
    def handler(_request):
        return httpx.Response(500, json={})

    async with _client(handler) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await _fetch_ip(client, "https://example.test")


def _patch_transport(monkeypatch, handler):
    """Make ``httpx.AsyncClient(...)`` inside netinfo use the fake transport."""
    monkeypatch.setattr(
        netinfo.httpx,
        "AsyncClient",
        lambda **_kwargs: _client(handler),
    )


async def test_get_public_ips_prefers_ipv4(monkeypatch):
    """When the IPv4 endpoint answers, the IPv6 endpoint is never queried."""
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"YourFuckingIPAddress": "203.0.113.1"})

    _patch_transport(monkeypatch, handler)

    assert await get_public_ips() == ("203.0.113.1", None)
    assert len(calls) == 1


async def test_get_public_ips_falls_back_to_ipv6(monkeypatch):
    """IPv4 failing means the fallback endpoint is tried, reported as ipv6."""
    def handler(request):
        if str(request.url) == netinfo.PUBLIC_IP_URL:
            return httpx.Response(500, json={})
        return httpx.Response(200, json={"YourFuckingIPAddress": "2001:db8::5"})

    _patch_transport(monkeypatch, handler)

    assert await get_public_ips() == (None, "2001:db8::5")


async def test_get_public_ips_never_raises(monkeypatch):
    """Both lookups failing must yield (None, None), not an exception."""
    def handler(_request):
        raise httpx.ConnectError("network is down")

    _patch_transport(monkeypatch, handler)

    assert await get_public_ips() == (None, None)


async def test_get_public_ips_empty_payload_is_no_answer(monkeypatch):
    """A 200 response without a usable address is also (None, None)."""
    def handler(_request):
        return httpx.Response(200, json={})

    _patch_transport(monkeypatch, handler)

    assert await get_public_ips() == (None, None)


# --------------------------------------------------------------------------- #
# collect_ips - the three addresses together
# --------------------------------------------------------------------------- #
async def test_collect_ips_combines_private_and_public(monkeypatch):
    """``collect_ips`` returns private and public addresses as one tuple."""
    def handler(_request):
        return httpx.Response(200, json={"YourFuckingIPAddress": "203.0.113.4"})

    _patch_transport(monkeypatch, handler)
    monkeypatch.setattr(netinfo, "socket", _FakeSocketModule(udp_address="192.168.1.9"))

    assert await netinfo.collect_ips() == ("192.168.1.9", "203.0.113.4", None)


async def test_collect_ips_survives_total_network_failure(monkeypatch):
    """A disconnected machine still yields a 'private unknown, no public' tuple."""
    def handler(_request):
        raise httpx.ConnectError("network is down")

    _patch_transport(monkeypatch, handler)
    monkeypatch.setattr(
        netinfo, "socket", _FakeSocketModule(udp_fails=True, host_address=None)
    )

    assert await netinfo.collect_ips() == ("unknown", None, None)