from __future__ import annotations

from screenhelper.env.discovery import (
    EnvProfile,
    NetInfo,
    OsInfo,
    VpnInfo,
    discover,
    match_vpn_signatures,
    parse_hardware_ports,
    parse_ifconfig_output,
    parse_lpstat_output,
    parse_scutil_dns,
    parse_scutil_nc_list,
    parse_sw_vers_output,
)


def test_parse_sw_vers_sonoma_sequoia_and_tahoe():
    raw_15 = "ProductName:\t\tmacOS\nProductVersion:\t\t15.3.1\nBuildVersion:\t\t24D70\n"
    info = parse_sw_vers_output(raw_15, arch="arm64", chip="Apple M3 Pro", ram_bytes=18 * (1024**3), computer_name="Mac-ThanhDT")
    assert info.version == "macos15"
    assert info.codename == "Sequoia"
    assert info.ram_gb == 18.0
    assert "macOS Sequoia 15.3.1" in info.friendly_name
    assert "Apple M3 Pro" in info.friendly_name

    raw_26 = "ProductName:\t\tmacOS\nProductVersion:\t\t26.1\nBuildVersion:\t\t25B40\n"
    info26 = parse_sw_vers_output(raw_26, chip="Apple M4")
    assert info26.version == "macos26"
    assert info26.codename == "Tahoe"


def test_parse_ifconfig_and_hardware_ports_ignores_icloud_ipv6_utun():
    ifconfig_sample = """
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tinet 192.168.10.88 netmask 0xffffff00 broadcast 192.168.10.255
\tstatus: active
awdl0: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tstatus: active
utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet6 fe80::1234%utun0 prefixlen 64 scopeid 0xf
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
\tinet 100.103.12.9 --> 100.103.12.9 netmask 0xffffffff
"""
    lan_ips, devs, utuns = parse_ifconfig_output(ifconfig_sample)
    assert lan_ips == ["192.168.10.88"]
    assert devs == ["en0"]
    # utun0 chỉ có IPv6 của hệ thống phải bị bỏ qua; chỉ utun4 có IPv4 VPN thật mới được ghi nhận
    assert utuns == ["utun4 (100.103.12.9)"]

    ports_sample = "Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: aa:bb:cc:dd:ee:ff\n"
    assert parse_hardware_ports(ports_sample) == {"en0": "Wi-Fi"}


def test_parse_scutil_dns_and_vpn_signatures():
    dns_sample = """
DNS configuration

resolver #1
  search domain[0] : anhkhuewatch.com.vn
  nameserver[0] : 192.168.10.2
  nameserver[1] : 8.8.8.8
"""
    servers, domains = parse_scutil_dns(dns_sample)
    assert servers == ["192.168.10.2", "8.8.8.8"]
    assert domains == ["anhkhuewatch.com.vn"]

    nc_raw = '* (Disconnected)   1111-2222 IPSec "AKW Office VPN" [IPSec]\n'
    profiles, connected = parse_scutil_nc_list(nc_raw)
    assert profiles == ["AKW Office VPN"]
    assert connected == []

    vpn = match_vpn_signatures(
        installed_apps=["FortiClient.app", "Safari.app"],
        running_procs=["netbird"],
        utun_adapters=["utun4 (100.103.12.9)"],
        nc_profiles_raw=nc_raw,
    )
    assert "FortiClient" in vpn.installed_clients
    assert "NetBird" in vpn.running_clients
    assert vpn.connected is True
    assert "AKW Office VPN" in vpn.macos_profiles


def test_parse_lpstat_cups_printers_and_jobs():
    p_out = (
        "printer Canon_Tang2 is idle.  enabled since Wed Dec 16 09:00:00 2026\n"
        "printer HP_KeToan disabled since Wed Dec 16 10:15:00 2026 - Paused\n"
    )
    d_out = "system default destination: HP_KeToan\n"
    v_out = (
        "device for Canon_Tang2: ipp://192.168.10.201/ipp/print\n"
        "device for HP_KeToan: socket://192.168.10.202:9100\n"
    )
    o_out = (
        "HP_KeToan-101  thanhdt  45056  Wed Dec 16 10:14:00 2026\n"
        "HP_KeToan-102  thanhdt  12288  Wed Dec 16 10:15:00 2026\n"
    )
    printers = parse_lpstat_output(p_out, d_out, v_out, o_out)
    by_name = {p.name: p for p in printers}
    assert by_name["Canon_Tang2"].port_kind == "airprint_ipp"
    assert by_name["Canon_Tang2"].work_offline is False
    hp = by_name["HP_KeToan"]
    assert hp.port_kind == "network_socket"
    assert hp.is_default is True
    assert hp.work_offline is True
    assert hp.queued_jobs == 2


def test_corporate_lan_detection_and_vpn_debiased_summary():
    corp_env = EnvProfile(
        os=OsInfo(version="macos15", product_version="15.3", codename="Sequoia"),
        network=NetInfo(
            connected=True,
            connection_types=["Wi-Fi"],
            ipv4=["192.168.10.55"],
            dns_suffixes=["anhkhuewatch.com.vn"],
            internet_ok=True,
            domain="anhkhuewatch.com.vn",
        ),
        vpn=VpnInfo(installed_clients=["FortiClient"], connected=False),
    )
    assert corp_env.on_corporate_lan is True
    prompt_sum = corp_env.to_prompt_summary()
    assert "KHÔNG cần VPN" in prompt_sum
    assert "FortiClient" not in prompt_sum
    assert "FortiClient" in corp_env.to_prompt_summary(include_vpn=True)

    prof = discover(refresh=True)
    assert "Hệ điều hành:" in prof.to_prompt_summary()
