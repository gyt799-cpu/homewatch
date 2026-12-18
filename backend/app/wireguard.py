"""内置 WireGuard 服务端管理模块。

特点：
- 使用 cryptography 纯 Python 生成 Curve25519 密钥对与 PresharedKey（不依赖外部 wg 工具即可生成配置）；
- 在具备 NET_ADMIN 权限与 wireguard-tools 的 Linux/Docker 环境下，直接通过 `ip` + `wg setconf` + `iptables` 启停 wg0 接口；
- 不具备权限或非 Linux 环境时自动优雅降级，不影响 HomeWatch 主体运行。
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from . import config, db
from .security import decrypt, encrypt

log = logging.getLogger(__name__)

WG_IFACE = "wg0"
WG_DIR = config.DATA_DIR / "wg"
KV_CFG = "wg_server_config"
KV_PEERS = "wg_peers"


def _gen_keypair() -> tuple[str, str]:
    """生成 WireGuard Curve25519 私钥/公钥（Base64 编码）。"""
    priv = X25519PrivateKey.generate()
    priv_b64 = base64.b64encode(
        priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode()
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode()
    return priv_b64, pub_b64


def _gen_psk() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


def _detect_lan_info() -> tuple[str, str]:
    """自动探测宿主机局域网 IP 与 /24 网段。"""
    ip = "192.168.1.10"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    try:
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        return ip, str(net)
    except ValueError:
        return ip, "192.168.1.0/24"


def _kv_get(key: str, default: Any) -> Any:
    val = db.get_setting(key, None)
    return default if val is None else val


def _kv_set(key: str, val: Any) -> None:
    db.set_setting(key, val)


def get_config() -> dict[str, Any]:
    """读取或初始化 WireGuard 服务端配置（私钥加密存储）。"""
    cfg = _kv_get(KV_CFG, None)
    if not isinstance(cfg, dict) or not cfg.get("private_key_enc"):
        priv, pub = _gen_keypair()
        lan_ip, lan_cidr = _detect_lan_info()
        http_port = int(os.getenv("HW_PORT", "8099"))
        https_port = config.ACTIVE_HTTPS_PORT or config.HTTPS_PORT or 8443
        cfg = {
            "enabled": False,
            "endpoint": "",
            "listen_port": int(os.getenv("HW_WG_PORT", "51820")),
            "address": "10.88.0.1/24",
            "allowed_ips": f"{lan_cidr}, 10.88.0.0/24",
            "dns": "",
            "home_url": f"https://{lan_ip}:{https_port}" if https_port > 0 else f"http://{lan_ip}:{http_port}",
            "lan_url": f"http://{lan_ip}:{http_port}",
            "private_key_enc": encrypt(priv),
            "public_key": pub,
        }
        _kv_set(KV_CFG, cfg)
    return cfg


def get_peers() -> list[dict[str, Any]]:
    peers = _kv_get(KV_PEERS, [])
    return peers if isinstance(peers, list) else []


def _save_peers(peers: list[dict[str, Any]]) -> None:
    _kv_set(KV_PEERS, peers)


def _run(cmd: list[str], timeout: int = 8) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


def _env_capabilities() -> dict[str, Any]:
    is_linux = os.name == "posix" and Path("/proc").exists()
    has_wg = bool(shutil.which("wg"))
    has_ip = bool(shutil.which("ip"))
    has_iptables = bool(shutil.which("iptables"))
    has_net_admin = False
    if is_linux:
        try:
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("CapEff:"):
                    cap_eff = int(line.split(":", 1)[1].strip(), 16)
                    # CAP_NET_ADMIN = bit 12
                    has_net_admin = bool(cap_eff & (1 << 12))
                    break
        except Exception:
            pass
    return {
        "is_linux": is_linux,
        "has_wg": has_wg,
        "has_ip": has_ip,
        "has_iptables": has_iptables,
        "has_net_admin": has_net_admin,
        "supported": is_linux and has_wg and has_ip and has_net_admin,
    }


def _is_running() -> bool:
    if not shutil.which("wg"):
        return False
    code, out, _ = _run(["wg", "show", "interfaces"])
    return code == 0 and WG_IFACE in out.split()


def _live_peer_stats() -> dict[str, dict[str, int]]:
    """读取 `wg show wg0 dump` 获取每个客户端的最新握手时间与流量。"""
    if not _is_running():
        return {}
    code, out, _ = _run(["wg", "show", WG_IFACE, "dump"])
    if code != 0:
        return {}
    stats: dict[str, dict[str, int]] = {}
    lines = out.splitlines()
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) >= 7:
            pub = parts[0]
            stats[pub] = {
                "endpoint": parts[2] if parts[2] != "(none)" else "",
                "latest_handshake": int(parts[4] or 0),
                "rx_bytes": int(parts[5] or 0),
                "tx_bytes": int(parts[6] or 0),
            }
    return stats


def _write_wg_conf(cfg: dict[str, Any], peers: list[dict[str, Any]]) -> Path:
    WG_DIR.mkdir(parents=True, exist_ok=True)
    priv = decrypt(cfg["private_key_enc"])
    lines = [
        "[Interface]",
        f"PrivateKey = {priv}",
        f"ListenPort = {int(cfg.get('listen_port') or 51820)}",
        "",
    ]
    for p in peers:
        if not p.get("enabled", True):
            continue
        lines.append("[Peer]")
        lines.append(f"PublicKey = {p['public_key']}")
        if p.get("psk_enc"):
            lines.append(f"PresharedKey = {decrypt(p['psk_enc'])}")
        lines.append(f"AllowedIPs = {p['ip']}/32")
        lines.append("")
    conf_path = WG_DIR / f"{WG_IFACE}.conf"
    conf_path.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(conf_path, 0o600)
    except OSError:
        pass
    return conf_path


def _ensure_nat(subnet: str) -> None:
    if not shutil.which("iptables"):
        return
    # 允许 IPv4 转发（若宿主机已通过 sysctls 开启则忽略错误）
    try:
        Path("/proc/sys/net/ipv4/ip_forward").write_text("1")
    except OSError:
        pass
    rules = [
        (["-C", "INPUT", "-i", WG_IFACE, "-j", "ACCEPT"],
         ["-I", "INPUT", "1", "-i", WG_IFACE, "-j", "ACCEPT"]),
        (["-t", "nat", "-C", "POSTROUTING", "-s", subnet, "-j", "MASQUERADE"],
         ["-t", "nat", "-A", "POSTROUTING", "-s", subnet, "-j", "MASQUERADE"]),
        (["-C", "FORWARD", "-i", WG_IFACE, "-j", "ACCEPT"],
         ["-A", "FORWARD", "-i", WG_IFACE, "-j", "ACCEPT"]),
        (["-C", "FORWARD", "-o", WG_IFACE, "-j", "ACCEPT"],
         ["-A", "FORWARD", "-o", WG_IFACE, "-j", "ACCEPT"]),
    ]
    for check_args, add_args in rules:
        code, _, _ = _run(["iptables", *check_args])
        if code != 0:
            _run(["iptables", *add_args])


def apply_runtime() -> tuple[bool, str]:
    """根据当前配置启停或热更新 wg0 接口。"""
    cfg = get_config()
    caps = _env_capabilities()
    if not cfg.get("enabled"):
        if _is_running():
            _run(["ip", "link", "del", "dev", WG_IFACE])
        return True, "WireGuard 已停止"

    if not caps["supported"]:
        reasons = []
        if not caps["is_linux"]:
            reasons.append("非 Linux 环境")
        if not caps["has_wg"]:
            reasons.append("未安装 wireguard-tools")
        if not caps["has_net_admin"]:
            reasons.append("Docker 容器缺少 NET_ADMIN 权限")
        return False, "无法启动内置 WireGuard：" + "、".join(reasons)

    peers = get_peers()
    conf_path = _write_wg_conf(cfg, peers)
    addr = cfg.get("address") or "10.88.0.1/24"
    net = str(ipaddress.ip_interface(addr).network)

    if not _is_running():
        code, _, err = _run(["ip", "link", "add", "dev", WG_IFACE, "type", "wireguard"])
        if code != 0 and "File exists" not in err:
            return False, f"创建 wg0 网卡失败（请确认宿主机内核支持 WireGuard）：{err}"
        _run(["ip", "address", "replace", addr, "dev", WG_IFACE])

    code, _, err = _run(["wg", "setconf", WG_IFACE, str(conf_path)])
    if code != 0:
        return False, f"应用 WireGuard 配置失败：{err}"

    # 兼容 5G 移动网络与 IPv6 PPPoE，固定 MTU=1280 防止大包（TLS 证书/网页资源）静默丢包
    _run(["ip", "link", "set", "dev", WG_IFACE, "mtu", "1280"])
    code, _, err = _run(["ip", "link", "set", "up", "dev", WG_IFACE])
    if code != 0:
        return False, f"启用 wg0 网卡失败：{err}"

    _ensure_nat(net)
    log.info("WireGuard %s started on UDP %s (%d peers)", WG_IFACE, cfg.get("listen_port"), len(peers))
    return True, f"WireGuard 运行中（UDP {cfg.get('listen_port')}）"


def update_config(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = get_config()
    for k in ("enabled", "endpoint", "listen_port", "address", "allowed_ips", "dns", "home_url", "lan_url"):
        if k in patch and patch[k] is not None:
            cfg[k] = patch[k]
    cfg["listen_port"] = max(1024, min(65535, int(cfg.get("listen_port") or 51820)))
    cfg["endpoint"] = str(cfg.get("endpoint") or "").strip()
    cfg["allowed_ips"] = str(cfg.get("allowed_ips") or "").strip() or "10.88.0.0/24"
    cfg["dns"] = str(cfg.get("dns") or "").strip()
    cfg["home_url"] = str(cfg.get("home_url") or "").strip().rstrip("/")
    cfg["lan_url"] = str(cfg.get("lan_url") or "").strip().rstrip("/")
    _kv_set(KV_CFG, cfg)
    ok, msg = apply_runtime()
    res = get_status()
    res["apply_ok"] = ok
    res["apply_msg"] = msg
    return res


def _next_peer_ip(cfg: dict[str, Any], peers: list[dict[str, Any]]) -> str:
    iface = ipaddress.ip_interface(cfg.get("address") or "10.88.0.1/24")
    used = {str(iface.ip)} | {p.get("ip") for p in peers}
    for host in iface.network.hosts():
        s = str(host)
        if s not in used:
            return s
    raise ValueError("WireGuard 子网地址已耗尽")


def create_peer(name: str) -> dict[str, Any]:
    cfg = get_config()
    peers = get_peers()
    priv, pub = _gen_keypair()
    psk = _gen_psk()
    peer = {
        "id": secrets.token_hex(6),
        "name": (name or "").strip() or f"手机-{len(peers) + 1}",
        "ip": _next_peer_ip(cfg, peers),
        "public_key": pub,
        "private_key_enc": encrypt(priv),
        "psk_enc": encrypt(psk),
        "enabled": True,
        "created_at": int(time.time()),
    }
    peers.append(peer)
    _save_peers(peers)
    if cfg.get("enabled"):
        apply_runtime()
    return {
        "id": peer["id"],
        "name": peer["name"],
        "ip": peer["ip"],
        "public_key": peer["public_key"],
        "enabled": peer["enabled"],
        "created_at": peer["created_at"],
    }


def delete_peer(peer_id: str) -> bool:
    peers = get_peers()
    nxt = [p for p in peers if p.get("id") != peer_id]
    if len(nxt) == len(peers):
        return False
    _save_peers(nxt)
    cfg = get_config()
    if cfg.get("enabled"):
        apply_runtime()
    return True


def _format_endpoint(host: str, port: int) -> str:
    h = host.strip()
    if not h:
        return f"YOUR_DDNS_OR_IP:{port}"
    # IPv6 字面地址自动加方括号
    if ":" in h and not h.startswith("["):
        try:
            ipaddress.IPv6Address(h)
            return f"[{h}]:{port}"
        except ValueError:
            pass
    if ":" in h and not h.startswith("["):
        return h  # 用户已自带 host:port
    return f"{h}:{port}"


def export_peer(peer_id: str) -> dict[str, Any] | None:
    """导出标准 WireGuard .conf 文本以及供 HomeWatch 安卓 App 一键扫码导入的整合配置。"""
    cfg = get_config()
    peer = next((p for p in get_peers() if p.get("id") == peer_id), None)
    if not peer:
        return None
    priv = decrypt(peer["private_key_enc"])
    psk = decrypt(peer["psk_enc"]) if peer.get("psk_enc") else ""
    ep = _format_endpoint(cfg.get("endpoint") or "", int(cfg.get("listen_port") or 51820))
    allowed = cfg.get("allowed_ips") or "10.88.0.0/24"
    conf_lines = [
        "[Interface]",
        f"PrivateKey = {priv}",
        f"Address = {peer['ip']}/32",
        "MTU = 1280",
    ]
    if cfg.get("dns"):
        conf_lines.append(f"DNS = {cfg['dns']}")
    conf_lines += [
        "",
        "[Peer]",
        f"PublicKey = {cfg['public_key']}",
    ]
    if psk:
        conf_lines.append(f"PresharedKey = {psk}")
    conf_lines += [
        f"AllowedIPs = {allowed}",
        f"Endpoint = {ep}",
        "PersistentKeepalive = 25",
    ]
    conf_text = "\n".join(conf_lines) + "\n"

    # 供 HomeWatch 安卓客户端一次扫码导入：同时包含内网地址、HTTPS 地址与 WireGuard 隧道配置
    app_bundle = {
        "v": 1,
        "app": "homewatch",
        "name": peer["name"],
        "url": cfg.get("home_url") or cfg.get("lan_url") or "",
        "lan_url": cfg.get("lan_url") or "",
        "wg": conf_text,
    }
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in peer["name"]) or "homewatch"
    return {
        "id": peer["id"],
        "name": peer["name"],
        "ip": peer["ip"],
        "filename": f"homewatch-{safe_name}.conf",
        "conf": conf_text,
        "app_payload": json.dumps(app_bundle, ensure_ascii=False, separators=(",", ":")),
    }


def get_status() -> dict[str, Any]:
    cfg = get_config()
    caps = _env_capabilities()
    running = _is_running()
    stats = _live_peer_stats()
    now = int(time.time())
    peers_out = []
    for p in get_peers():
        st = stats.get(p["public_key"], {})
        hs = st.get("latest_handshake", 0)
        peers_out.append({
            "id": p["id"],
            "name": p["name"],
            "ip": p["ip"],
            "public_key": p["public_key"],
            "enabled": p.get("enabled", True),
            "created_at": p.get("created_at", 0),
            "online": bool(hs and now - hs < 180),
            "latest_handshake": hs,
            "rx_bytes": st.get("rx_bytes", 0),
            "tx_bytes": st.get("tx_bytes", 0),
            "remote_endpoint": st.get("endpoint", ""),
        })
    return {
        "capabilities": caps,
        "running": running,
        "config": {
            "enabled": bool(cfg.get("enabled")),
            "endpoint": cfg.get("endpoint") or "",
            "listen_port": int(cfg.get("listen_port") or 51820),
            "address": cfg.get("address") or "10.88.0.1/24",
            "allowed_ips": cfg.get("allowed_ips") or "",
            "dns": cfg.get("dns") or "",
            "home_url": cfg.get("home_url") or "",
            "lan_url": cfg.get("lan_url") or "",
            "public_key": cfg.get("public_key") or "",
        },
        "peers": peers_out,
    }


def startup() -> None:
    """容器启动时自动拉起已启用的 WireGuard 服务端。"""
    try:
        cfg = get_config()
        if cfg.get("enabled"):
            ok, msg = apply_runtime()
            log.info("WireGuard startup: ok=%s msg=%s", ok, msg)
    except Exception as e:
        log.warning("WireGuard startup skipped: %s", e)
