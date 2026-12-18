"""飞牛 NAS（fnOS）/ 任意 Linux 主机 硬件性能监控驱动，通过 SSH 读取 /proc、/sys、df、smartctl、docker。

飞牛需先在「系统设置 -> SSH」中开启 SSH 服务。
"""
from __future__ import annotations

import asyncio
import json
import re
import shlex
import time
from typing import Any

import asyncssh

from .base import Driver, DriverError

SCRIPT = r"""
echo '==STAT=='; grep '^cpu' /proc/stat
echo '==MEM=='; cat /proc/meminfo
echo '==LOAD=='; cat /proc/loadavg
echo '==UPTIME=='; cat /proc/uptime
echo '==NET=='; cat /proc/net/dev
echo '==DF=='; df -P -B1 2>/dev/null
echo '==HWMON=='; for d in /sys/class/hwmon/hwmon*; do n=$(cat $d/name 2>/dev/null); for t in $d/temp*_input; do [ -f "$t" ] && echo "$n|$(cat ${t%_input}_label 2>/dev/null)|$(cat $t 2>/dev/null)"; done; done
echo '==THERMAL=='; for z in /sys/class/thermal/thermal_zone*; do [ -f $z/temp ] && echo "$(cat $z/type 2>/dev/null)|$(cat $z/temp 2>/dev/null)"; done
echo '==DISKSTATS=='; cat /proc/diskstats
echo '==HOST=='; hostname; uname -r; grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d= -f2 | tr -d '"'; nproc; grep -m1 'model name' /proc/cpuinfo | cut -d: -f2
echo '==END=='
"""

NET_EXCLUDE = ("lo", "veth", "docker", "br-", "virbr", "tun", "tap", "dummy", "sit", "ip6tnl", "kube", "cni",
               "flannel", "zt", "tailscale")
DISK_RE = re.compile(r"^(sd[a-z]+|nvme\d+n\d+|vd[a-z]+|hd[a-z]+|mmcblk\d+)$")
CPU_TEMP_NAMES = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "soc_thermal", "x86_pkg_temp", "acpitz")


def _sections(out: str) -> dict[str, list[str]]:
    sec: dict[str, list[str]] = {}
    cur = None
    for line in out.splitlines():
        m = re.match(r"^==(\w+)==$", line.strip())
        if m:
            cur = m.group(1)
            sec[cur] = []
        elif cur:
            sec[cur].append(line)
    return sec


class FnosDriver(Driver):
    type = "fnos"
    label = "飞牛 NAS"
    icon = "server"
    description = "飞牛 fnOS / Linux 主机：CPU、内存、温度、磁盘、网络、SMART、Docker"
    url_label = "SSH 地址"
    url_placeholder = "192.168.1.40 或 192.168.1.40:22"
    username_label = "SSH 用户名"
    username_required = True
    password_label = "SSH 密码"
    password_required = True
    help = "需在飞牛「系统设置 → SSH」中开启 SSH。SMART 与 Docker 信息需要 sudo 权限（管理员账号即可）。"
    option_fields = [
        {"key": "smart", "label": "采集硬盘 SMART（需 sudo）", "type": "bool", "default": True},
        {"key": "smart_interval", "label": "SMART 采集间隔（秒）", "type": "number", "default": 600},
        {"key": "docker", "label": "采集 Docker 容器状态（需 sudo 或 docker 组）", "type": "bool", "default": True},
    ]
    metrics = {
        "online": {"label": "在线", "unit": ""},
        "cpu": {"label": "CPU", "unit": "%"},
        "mem": {"label": "内存", "unit": "%"},
        "swap": {"label": "Swap", "unit": "%"},
        "load1": {"label": "1分钟负载", "unit": ""},
        "temp_cpu": {"label": "CPU 温度", "unit": "°C"},
        "temp_disk_max": {"label": "硬盘最高温度", "unit": "°C"},
        "disk_max_pct": {"label": "存储最高占用", "unit": "%"},
        "net_rx": {"label": "下行速率", "unit": "B/s"},
        "net_tx": {"label": "上行速率", "unit": "B/s"},
        "disk_read": {"label": "磁盘读", "unit": "B/s"},
        "disk_write": {"label": "磁盘写", "unit": "B/s"},
        "smart_failed": {"label": "SMART 异常盘数", "unit": "块"},
    }

    def __init__(self, device):
        super().__init__(device)
        host = self.url.replace("ssh://", "").split("/")[0]
        if ":" in host:
            host, port = host.rsplit(":", 1)
            self.host, self.port = host, int(port)
        else:
            self.host, self.port = host, 22
        self._conn: asyncssh.SSHClientConnection | None = None
        self._prev: dict[str, Any] | None = None
        self._smart_cache: list[dict] = []
        self._smart_at = 0.0

    async def _connection(self) -> asyncssh.SSHClientConnection:
        if self._conn is not None and not self._conn.is_closed():
            return self._conn
        try:
            self._conn = await asyncio.wait_for(asyncssh.connect(
                self.host, port=self.port, username=self.username, password=self.password,
                known_hosts=None, client_keys=None, keepalive_interval=30), timeout=10)
        except asyncssh.PermissionDenied as e:
            raise DriverError("SSH 用户名或密码错误") from e
        except (OSError, asyncssh.Error, asyncio.TimeoutError) as e:
            raise DriverError(f"SSH 连接失败: {e or type(e).__name__}") from e
        return self._conn

    async def run(self, cmd: str, sudo: bool = False, timeout: float = 15) -> str:
        conn = await self._connection()
        stdin = None
        if sudo and self.username != "root":
            cmd = f"sudo -S -p '' sh -c {shlex.quote(cmd)}"
            stdin = self.password + "\n"
        try:
            res = await asyncio.wait_for(conn.run(cmd, input=stdin, check=False), timeout=timeout)
        except (asyncssh.Error, OSError, asyncio.TimeoutError) as e:
            self._conn = None
            raise DriverError(f"SSH 命令执行失败: {e or type(e).__name__}") from e
        return str(res.stdout or "")

    async def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        await super().close()

    # ---------- 解析 ----------
    async def collect(self) -> dict[str, Any]:
        out = await self.run(SCRIPT)
        sec = _sections(out)
        if "END" not in sec:
            raise DriverError("SSH 输出不完整")
        now = time.time()

        # CPU
        cpu_raw: dict[str, list[int]] = {}
        for line in sec.get("STAT", []):
            p = line.split()
            if p and p[0].startswith("cpu"):
                cpu_raw[p[0]] = [int(x) for x in p[1:]]

        def cpu_pct(name: str) -> float | None:
            if not self._prev or name not in self._prev["cpu"] or name not in cpu_raw:
                return None
            a, b = self._prev["cpu"][name], cpu_raw[name]
            idle_a, idle_b = a[3] + (a[4] if len(a) > 4 else 0), b[3] + (b[4] if len(b) > 4 else 0)
            total = sum(b) - sum(a)
            if total <= 0:
                return None
            return round((1 - (idle_b - idle_a) / total) * 100, 1)

        # 内存
        mi: dict[str, int] = {}
        for line in sec.get("MEM", []):
            k, _, v = line.partition(":")
            try:
                mi[k.strip()] = int(v.strip().split()[0]) * 1024
            except (ValueError, IndexError):
                pass
        mem_total = mi.get("MemTotal", 0)
        mem_avail = mi.get("MemAvailable", mi.get("MemFree", 0))
        swap_total = mi.get("SwapTotal", 0)
        swap_used = swap_total - mi.get("SwapFree", 0)

        load = (sec.get("LOAD") or ["0 0 0"])[0].split()
        uptime = float((sec.get("UPTIME") or ["0"])[0].split()[0])

        # 网络
        net_raw: dict[str, tuple[int, int]] = {}
        for line in sec.get("NET", [])[2:]:
            name, _, rest = line.partition(":")
            name = name.strip()
            if not name or name.startswith(NET_EXCLUDE):
                continue
            f = rest.split()
            net_raw[name] = (int(f[0]), int(f[8]))

        # 磁盘 IO（扇区 512 字节）
        disk_raw: dict[str, tuple[int, int]] = {}
        for line in sec.get("DISKSTATS", []):
            f = line.split()
            if len(f) >= 10 and DISK_RE.match(f[2]):
                disk_raw[f[2]] = (int(f[5]) * 512, int(f[9]) * 512)

        dt = now - self._prev["ts"] if self._prev else 0
        interfaces = []
        rx_rate = tx_rate = 0.0
        for name, (rx, tx) in net_raw.items():
            r = t = 0.0
            if dt > 0 and self._prev and name in self._prev["net"]:
                r = max(0.0, (rx - self._prev["net"][name][0]) / dt)
                t = max(0.0, (tx - self._prev["net"][name][1]) / dt)
            rx_rate += r
            tx_rate += t
            interfaces.append({"name": name, "rx": round(r), "tx": round(t), "rx_total": rx, "tx_total": tx})

        read_rate = write_rate = 0.0
        disks_io = {}
        for name, (rd, wr) in disk_raw.items():
            r = w = 0.0
            if dt > 0 and self._prev and name in self._prev["disk"]:
                r = max(0.0, (rd - self._prev["disk"][name][0]) / dt)
                w = max(0.0, (wr - self._prev["disk"][name][1]) / dt)
            read_rate += r
            write_rate += w
            disks_io[name] = {"read": round(r), "write": round(w)}

        first = self._prev is None
        cores = [cpu_pct(f"cpu{i}") for i in range(len(cpu_raw) - 1)]
        cpu_total = cpu_pct("cpu")
        self._prev = {"ts": now, "cpu": cpu_raw, "net": net_raw, "disk": disk_raw}

        # 文件系统
        filesystems = []
        seen = set()
        for line in sec.get("DF", [])[1:]:
            f = line.split()
            if len(f) < 6 or not f[0].startswith("/dev/") or f[0] in seen:
                continue
            mount = " ".join(f[5:])
            if mount.startswith(("/boot", "/snap")):
                continue
            total, used, avail = int(f[1]), int(f[2]), int(f[3])
            if total < 1 << 30:
                continue
            seen.add(f[0])
            filesystems.append({"device": f[0], "mount": mount, "total": total, "used": used, "avail": avail,
                                "pct": round(used / (used + avail) * 100, 1) if used + avail else 0})

        # 温度
        sensors = []
        cpu_pkg = cpu_other = None
        disk_temps = []
        for line in sec.get("HWMON", []):
            parts = line.split("|")
            if len(parts) != 3:
                continue
            name, lbl, val = parts
            try:
                t = round(int(val) / 1000, 1)
            except ValueError:
                continue
            sensors.append({"chip": name, "label": lbl or name, "temp": t})
            if name in ("drivetemp", "nvme"):
                disk_temps.append(t)
            elif name in CPU_TEMP_NAMES:
                if lbl.startswith(("Package", "Tctl", "Tdie")):
                    cpu_pkg = t
                else:
                    cpu_other = max(cpu_other or 0, t)
        cpu_temp = cpu_pkg if cpu_pkg is not None else cpu_other
        if cpu_temp is None:
            for line in sec.get("THERMAL", []):
                parts = line.split("|")
                if len(parts) == 2 and parts[1].strip().lstrip("-").isdigit():
                    t = round(int(parts[1]) / 1000, 1)
                    if parts[0] in CPU_TEMP_NAMES or cpu_temp is None:
                        cpu_temp = t

        host = sec.get("HOST", [])
        info = {
            "hostname": host[0] if len(host) > 0 else "",
            "kernel": host[1] if len(host) > 1 else "",
            "os": host[2] if len(host) > 2 else "",
            "cpu_count": int(host[3]) if len(host) > 3 and host[3].isdigit() else len(cores),
            "cpu_model": host[4].strip() if len(host) > 4 else "",
        }

        # SMART（低频）
        smart = await self._collect_smart()
        for d in smart:
            if d.get("temp") is not None:
                disk_temps.append(d["temp"])

        # Docker
        containers = await self._collect_docker() if self.options.get("docker", True) else []

        metrics: dict[str, float | None] = {
            "cpu": cpu_total,
            "mem": round((1 - mem_avail / mem_total) * 100, 1) if mem_total else None,
            "swap": round(swap_used / swap_total * 100, 1) if swap_total else 0,
            "load1": float(load[0]),
            "disk_max_pct": max((f["pct"] for f in filesystems), default=None),
            "smart_failed": sum(1 for d in smart if d.get("passed") is False),
        }
        if not first:
            metrics.update({"net_rx": round(rx_rate), "net_tx": round(tx_rate),
                            "disk_read": round(read_rate), "disk_write": round(write_rate)})
        if cpu_temp is not None:
            metrics["temp_cpu"] = cpu_temp
        if disk_temps:
            metrics["temp_disk_max"] = max(disk_temps)

        return {
            "metrics": {k: v for k, v in metrics.items() if v is not None},
            "data": {
                **info,
                "uptime": uptime,
                "load": [float(x) for x in load[:3]],
                "cpu_cores": cores,
                "mem_total": mem_total,
                "mem_used": mem_total - mem_avail,
                "mem_cached": mi.get("Cached", 0) + mi.get("Buffers", 0),
                "swap_total": swap_total,
                "swap_used": swap_used,
                "filesystems": filesystems,
                "interfaces": sorted(interfaces, key=lambda x: -x["rx_total"]),
                "disks_io": disks_io,
                "sensors": sensors,
                "smart": smart,
                "containers": containers,
            },
        }

    async def _collect_smart(self) -> list[dict]:
        if not self.options.get("smart", True):
            return []
        interval = int(self.options.get("smart_interval") or 600)
        if time.time() - self._smart_at < interval:
            return self._smart_cache
        self._smart_at = time.time()
        cmd = ("for d in $(lsblk -dno NAME,TYPE 2>/dev/null | awk '$2==\"disk\"{print $1}'); do "
               "echo \"@@$d\"; smartctl -i -A -H -j /dev/$d 2>/dev/null; done")
        try:
            out = await self.run(cmd, sudo=True, timeout=60)
        except DriverError:
            return self._smart_cache
        disks = []
        for chunk in out.split("@@")[1:]:
            name, _, body = chunk.partition("\n")
            try:
                j = json.loads(body)
            except ValueError:
                continue
            if not j.get("device") and not j.get("model_name"):
                continue
            temp = (j.get("temperature") or {}).get("current")
            passed = (j.get("smart_status") or {}).get("passed")
            attrs = {a.get("id"): a for a in (j.get("ata_smart_attributes") or {}).get("table", [])}
            nvme = j.get("nvme_smart_health_information_log") or {}
            disks.append({
                "name": name.strip(),
                "model": j.get("model_name") or j.get("model_family") or "",
                "serial": j.get("serial_number"),
                "capacity": (j.get("user_capacity") or {}).get("bytes"),
                "temp": temp,
                "passed": passed,
                "power_on_hours": (j.get("power_on_time") or {}).get("hours"),
                "reallocated": (attrs.get(5) or {}).get("raw", {}).get("value"),
                "pending": (attrs.get(197) or {}).get("raw", {}).get("value"),
                "percentage_used": nvme.get("percentage_used"),
                "rotation_rate": j.get("rotation_rate"),
            })
        self._smart_cache = disks
        return disks

    async def _collect_docker(self) -> list[dict]:
        fmt = "'{{json .}}'"
        cmd = (f"docker ps -a --format {fmt} && echo '@@STATS' && "
               f"docker stats --no-stream --format {fmt}")
        try:
            out = await self.run(cmd, sudo=False, timeout=20)
            if "@@STATS" not in out:
                out = await self.run(cmd, sudo=True, timeout=20)
        except DriverError:
            return []
        ps_part, _, stats_part = out.partition("@@STATS")
        stats = {}
        for line in stats_part.splitlines():
            try:
                s = json.loads(line)
                stats[s.get("Name")] = s
            except ValueError:
                pass
        res = []
        for line in ps_part.splitlines():
            try:
                c = json.loads(line)
            except ValueError:
                continue
            s = stats.get(c.get("Names"), {})
            res.append({
                "name": c.get("Names"),
                "image": c.get("Image"),
                "state": c.get("State"),
                "status": c.get("Status"),
                "cpu": s.get("CPUPerc"),
                "mem": s.get("MemUsage"),
                "mem_pct": s.get("MemPerc"),
            })
        res.sort(key=lambda x: (x["state"] != "running", x["name"] or ""))
        return res
