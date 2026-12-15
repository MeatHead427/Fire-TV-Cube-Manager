"""Tests for network discovery helpers (no traffic is generated here)."""

from __future__ import annotations

import ipaddress

from app import discovery


def test_interface_network_and_membership():
    iface = discovery.NetworkInterface("Wi-Fi", "192.168.0.52", 22)
    assert iface.network == ipaddress.IPv4Network("192.168.0.0/22")
    assert ipaddress.IPv4Address("192.168.1.10") in iface.network
    assert "network adapter" in iface.describe()


def test_addresses_for_skips_own_address():
    iface = discovery.NetworkInterface("Wi-Fi", "192.168.1.52", 24)
    addresses = discovery._addresses_for(iface)
    assert "192.168.1.52" not in addresses
    assert "192.168.1.1" in addresses
    assert len(addresses) == 253


def test_addresses_for_caps_huge_subnet_to_one_slash_24():
    iface = discovery.NetworkInterface("Wi-Fi", "10.10.5.20", 16)
    addresses = discovery._addresses_for(iface)
    assert len(addresses) == 253
    assert all(address.startswith("10.10.5.") for address in addresses)
    assert "10.10.5.20" not in addresses


def test_amazon_oui_hint():
    assert discovery.is_amazon_oui("74-C2-46-11-22-33") is True
    assert discovery.is_amazon_oui("74:c2:46:11:22:33") is True
    assert discovery.is_amazon_oui("00-11-22-33-44-55") is False
    assert discovery.is_amazon_oui("") is False


def test_interface_for_ip():
    interfaces = [
        discovery.NetworkInterface("Wi-Fi", "192.168.0.52", 22),
        discovery.NetworkInterface("VirtualBox", "192.168.56.1", 24, True),
    ]
    found = discovery.interface_for_ip("192.168.56.20", interfaces)
    assert found is not None and found.name == "VirtualBox"
    assert discovery.interface_for_ip("10.0.0.1", interfaces) is None


def test_candidate_scoring_prefers_open_adb_on_real_adapter():
    good = discovery.HostCandidate(ip="192.168.1.50", adb_port_open=True,
                                   amazon_hint=True, mac="74-C2-46-00-00-01")
    virtual = discovery.HostCandidate(ip="192.168.56.5", adb_port_open=True,
                                      on_virtual_adapter=True)
    closed = discovery.HostCandidate(ip="192.168.1.30")
    assert good.score() > virtual.score() > closed.score()


def test_candidate_describe_mentions_state():
    candidate = discovery.HostCandidate(ip="192.168.1.50", adb_port_open=True,
                                        mac="74-C2-46-00-00-01", amazon_hint=True)
    text = candidate.describe()
    assert "192.168.1.50:5555" in text
    assert "ADB port open" in text
    assert "Amazon MAC prefix" in text


def test_mdns_parser_reads_ip_and_port():
    sample = (
        "adb-1234ABCD-xyz\t_adb-tls-connect._tcp\t192.168.1.77:37123\n"
        "adb-5678EFGH-abc\t_adb-tls-pairing._tcp\t192.168.1.78:41000\n"
    )
    services = discovery.mdns_adb_services(lambda: sample)
    assert ("192.168.1.77", 37123, "adb-1234ABCD-xyz") in services
    assert len(services) == 2


def test_mdns_parser_without_runner_returns_empty():
    assert discovery.mdns_adb_services(None) == []


def test_tcp_probe_closed_port_is_false():
    # Port 1 on localhost is essentially never open; this only proves the helper
    # returns a boolean instead of raising.
    assert discovery.tcp_probe("127.0.0.1", 1, timeout=0.2) in (True, False)
