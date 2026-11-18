from types import SimpleNamespace

from app.core.config import Settings
from app.core.deps import rate_limit_ip


def fake_request(host, forwarded=None):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers)


def test_direct_connection_uses_peer_address():
    assert (
        rate_limit_ip(fake_request("5.6.7.8", "1.1.1.1"), Settings(_env_file=None, env="test")) == "5.6.7.8"
    )


def test_forwarded_header_is_trusted_only_from_configured_proxy():
    settings = Settings(_env_file=None, env="test", trusted_proxies=("10.0.0.0/8",))

    assert rate_limit_ip(fake_request("10.0.0.5", "9.9.9.9, 1.2.3.4"), settings) == "1.2.3.4"


def test_spoofed_entries_left_of_the_last_untrusted_hop_are_ignored():
    settings = Settings(_env_file=None, env="test", trusted_proxies=("10.0.0.0/8",))

    assert rate_limit_ip(fake_request("10.0.0.5", "6.6.6.6, 1.2.3.4, 10.0.0.9"), settings) == "1.2.3.4"


def test_ipv6_clients_share_a_slash_64_bucket():
    settings = Settings(_env_file=None, env="test")

    assert rate_limit_ip(fake_request("2001:db8:1:2:aaaa::1"), settings) == "2001:db8:1:2::/64"
    assert rate_limit_ip(fake_request("2001:db8:1:2:bbbb::9"), settings) == "2001:db8:1:2::/64"


def test_missing_client_is_one_bucket():
    request = SimpleNamespace(client=None, headers={})

    assert rate_limit_ip(request, Settings(_env_file=None, env="test")) == "unknown"
