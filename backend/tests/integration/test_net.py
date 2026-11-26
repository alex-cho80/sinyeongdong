import pytest

from app.integrations import net
from app.integrations.net import UnsafeEndpointError, validate_outbound_url


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda host, port: ["93.184.216.34"])


def test_public_https_host_allowed():
    validate_outbound_url("https://apis.data.go.kr/path")


@pytest.mark.parametrize(
    "url",
    [
        "http://apis.data.go.kr/x",  # not https
        "ftp://example.com/x",
        "mock://local",
        "https://localhost/x",
        "https://LOCALHOST:8443/x",
        "https://foo.localhost/x",
        "https://127.0.0.1/x",
        "https://10.0.0.5/x",
        "https://172.16.0.1/x",
        "https://192.168.1.1/x",
        "https://169.254.169.254/latest/meta-data",
        "https://0.0.0.0/x",
        "https://224.0.0.1/x",
        "https://240.0.0.1/x",
        "https://100.64.0.1/x",
        "https://[::1]/x",
        "https://[fe80::1]/x",
        "https://[fc00::1]/x",
        "https://[ff02::1]/x",
        "https://[::ffff:127.0.0.1]/x",
        "https://[::ffff:10.0.0.1]/x",
        "https://2130706433/x",  # decimal 127.0.0.1
        "https://0x7f000001/x",  # hex
        "https://0x7f.0.0.1/x",
        "https://017700000001/x",  # octal
        "https://127.1/x",  # short form
        "https://user:pw@example.com/x",  # userinfo
        "https:///nohost",
        "",
    ],
)
def test_unsafe_urls_rejected(url):
    with pytest.raises(UnsafeEndpointError):
        validate_outbound_url(url)


@pytest.mark.parametrize("ip", ["10.1.2.3", "127.0.0.1", "169.254.169.254", "::1", "fe80::1"])
def test_hostname_resolving_to_private_ip_rejected(monkeypatch, ip):
    monkeypatch.setattr(net, "_resolve", lambda host, port: [ip])
    with pytest.raises(UnsafeEndpointError):
        validate_outbound_url("https://evil.example.com/x")


def test_any_private_among_resolved_addresses_rejects(monkeypatch):
    monkeypatch.setattr(net, "_resolve", lambda host, port: ["93.184.216.34", "10.0.0.1"])
    with pytest.raises(UnsafeEndpointError):
        validate_outbound_url("https://rebind.example.com/x")


def test_unresolvable_host_rejected(monkeypatch):
    def boom(host, port):
        raise OSError("nope")

    monkeypatch.setattr(net, "_resolve", boom)
    with pytest.raises(UnsafeEndpointError):
        validate_outbound_url("https://nonexistent.example.com/x")
