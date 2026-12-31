# -*- coding: utf-8 -*-
"""MacToolbox 核心采集层：命令安全执行器 + 全部只读数据源 + 管理操作。

设计纪律：
- 所有外部命令统一走 run()：which 预检、超时、异常捕获，失败降级不崩溃。
- 需要 sudo 的操作一律只生成命令文本，绝不代跑。
- 解析器逐字段容错，单项失败不影响整体。
"""
import os
import re
import glob
import json
import time
import shutil
import signal
import plistlib
import platform
import subprocess

HOME = os.path.expanduser("~")
UID = os.getuid()
APP_DIR = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(APP_DIR, "vendor")
DATA_DIR = os.path.join(HOME, "Library", "Application Support", "MacToolbox")


def ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)
    return DATA_DIR


def human(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "-"
    if n < 1024:
        return "%.0f B" % n
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        n /= 1024.0
        if n < 1024.0:
            return "%.1f %s" % (n, unit)
    return "%.1f PB" % (n / 1024.0)


class CmdResult:
    def __init__(self, ok, out="", err="", rc=-1):
        self.ok, self.out, self.err, self.rc = ok, out, err, rc


def run(argv, timeout=20, env=None):
    """安全执行外部命令。argv 为列表；返回 CmdResult，绝不抛异常。"""
    if not argv:
        return CmdResult(False, err="空命令")
    exe = shutil.which(argv[0])
    if exe is None:
        return CmdResult(False, err="命令不存在: %s" % argv[0])
    try:
        r = subprocess.run([exe] + list(argv[1:]), capture_output=True,
                           text=True, timeout=timeout, env=env)
        return CmdResult(r.returncode == 0, r.stdout or "", r.stderr or "", r.returncode)
    except subprocess.TimeoutExpired:
        return CmdResult(False, err="命令超时（%ss）: %s" % (timeout, argv[0]))
    except Exception as e:  # noqa: BLE001
        return CmdResult(False, err=str(e))


def sysctl(key, timeout=8):
    r = run(["sysctl", "-n", key], timeout=timeout)
    return r.out.strip() if r.ok else ""


# ---------------------------------------------------------------------------
# 环境信息
# ---------------------------------------------------------------------------
def macos_info():
    info = {"version": "", "build": "", "arch": platform.machine(),
            "apple_silicon": platform.machine() == "arm64", "hostname": platform.node()}
    r = run(["sw_vers"], timeout=8)
    for line in r.out.splitlines():
        k, _, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k == "ProductVersion":
            info["version"] = v
        elif k == "BuildVersion":
            info["build"] = v
    return info


def uptime_str():
    r = run(["uptime"], timeout=8)
    m = re.search(r"up\s+(.+?),\s+\d+\s+user", r.out)
    return m.group(1).strip() if m else (r.out.strip() or "-")


# ---------------------------------------------------------------------------
# A1/A2 实时监控
# ---------------------------------------------------------------------------
def cpu_sample():
    """返回 {user, sys, idle, total, load1, cores}。top 受限时降级为负载均值。"""
    d = {"user": None, "sys": None, "idle": None, "total": None,
         "load1": None, "cores": int(sysctl("hw.ncpu") or 0)}
    la = sysctl("vm.loadavg")
    m = re.search(r"([\d.]+)", la)
    if m:
        d["load1"] = float(m.group(1))
    r = run(["top", "-l", "2", "-n", "0", "-s", "1"], timeout=15)
    usage = re.findall(r"CPU usage:\s*([\d.]+)% user,\s*([\d.]+)% sys,\s*([\d.]+)% idle", r.out)
    if usage:
        u, s, i = (float(x) for x in usage[-1])
        d.update(user=u, sys=s, idle=i, total=round(u + s, 1))
    elif d["load1"] is not None and d["cores"]:
        d["total"] = round(min(100.0, d["load1"] / d["cores"] * 100), 1)
        d["note"] = "top 受限，按负载均值估算"
    return d


def mem_info():
    """内存构成（字节）。vm_stat 页计数 × 页大小。"""
    total = int(sysctl("hw.memsize") or 0)
    d = {"total": total, "free": 0, "active": 0, "inactive": 0, "speculative": 0,
         "wired": 0, "compressed": 0, "swap_used": 0, "swap_total": 0, "pressure": "未知"}
    page = 4096
    r = run(["vm_stat"], timeout=8)
    m = re.search(r"page size of (\d+) bytes", r.out)
    if m:
        page = int(m.group(1))
    keys = {"Pages free": "free", "Pages active": "active", "Pages inactive": "inactive",
            "Pages speculative": "speculative", "Pages wired down": "wired",
            "Pages occupied by compressor": "compressed"}
    for line in r.out.splitlines():
        for k, field in keys.items():
            if line.startswith(k):
                mm = re.search(r"(\d+)\.?\s*$", line.strip())
                if mm:
                    d[field] = int(mm.group(1)) * page
    sw = sysctl("vm.swapusage")
    m = re.search(r"total\s*=\s*([\d.]+)M.*used\s*=\s*([\d.]+)M", sw)
    if m:
        d["swap_total"] = int(float(m.group(1)) * 1048576)
        d["swap_used"] = int(float(m.group(2)) * 1048576)
    if total:
        avail = d["free"] + d["inactive"] + d["speculative"]
        pct = avail / total
        d["pressure"] = "正常" if pct > 0.25 else ("警告" if pct > 0.10 else "危险")
        d["used"] = total - avail
        d["used_pct"] = round((1 - pct) * 100, 1)
    else:
        d["used"], d["used_pct"] = 0, 0
    return d


def processes(limit=None):
    """进程表。ps 受限时降级为 pgrep（仅 PID/名称，无资源占用）。"""
    r = run(["ps", "-axo", "pid=,user=,%cpu=,%mem=,rss=,etime=,comm="], timeout=15)
    if not r.ok:
        r2 = run(["pgrep", "-l", "."], timeout=15)
        if r2.ok and r2.out.strip():
            rows = []
            for line in r2.out.splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2 and parts[0].isdigit():
                    rows.append({"pid": int(parts[0]), "user": "-", "cpu": 0.0,
                                 "mem": 0.0, "rss": 0, "etime": "-",
                                 "name": parts[1], "path": parts[1]})
            return {"error": "ps 受限（%s），已降级为 pgrep：仅 PID/名称" % (r.err or "拒绝"),
                    "rows": rows, "degraded": True}
        return {"error": r.err or "ps 执行失败（可能受沙箱限制）", "rows": []}
    rows = []
    for line in r.out.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 7:
            continue
        try:
            pid = int(parts[0])
            rows.append({
                "pid": pid, "user": parts[1],
                "cpu": float(parts[2]), "mem": float(parts[3]),
                "rss": int(parts[4]) * 1024, "etime": parts[5],
                "name": os.path.basename(parts[6]) or parts[6],
                "path": parts[6],
            })
        except ValueError:
            continue
    rows.sort(key=lambda x: x["cpu"], reverse=True)
    if limit:
        rows = rows[:limit]
    return {"error": None, "rows": rows}


def kill_process(pid, force=False):
    try:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        return True, "已发送 %s" % ("SIGKILL" if force else "SIGTERM")
    except ProcessLookupError:
        return False, "进程已不存在"
    except PermissionError:
        return False, "权限不足（系统进程或他人进程需 sudo，请在终端处理）"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def disk_volumes():
    r = run(["df", "-k"], timeout=10)
    vols = []
    for line in r.out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 9:
            continue
        fs = parts[0]
        mount = " ".join(parts[8:])
        if not (fs.startswith("/dev/") or mount == "/System/Volumes/Data"):
            continue
        if mount.startswith("/System/Volumes/") and mount not in ("/System/Volumes/Data",):
            continue
        try:
            total, used, avail = (int(x) * 1024 for x in parts[1:4])
            cap = parts[4]
        except ValueError:
            continue
        vols.append({"fs": fs, "mount": mount, "total": total, "used": used,
                     "avail": avail, "cap": cap})
    # 去重：同一设备只保留一条
    seen, out = set(), []
    for v in vols:
        if v["fs"] in seen:
            continue
        seen.add(v["fs"])
        out.append(v)
    return out


def disk_io_sample():
    """iostat 两次采样取最后一组，返回 {disk: MB/s} 与合计。
    输出为双行表头：设备名行 + 'KB/t tps MB/s' 行；数据行每盘 3 列。"""
    r = run(["iostat", "-d", "-w", "1", "-c", "2"], timeout=12)
    disks, total = {}, 0.0
    lines = r.out.splitlines()
    last_hdr = -1
    for i, ln in enumerate(lines):
        if "KB/t" in ln:
            last_hdr = i
    if last_hdr >= 1:
        devices = re.findall(r"disk\d+", lines[last_hdr - 1])
        samples = []
        for ln in lines[last_hdr + 1:]:
            parts = ln.split()
            if len(parts) >= 3 * len(devices) and devices:
                try:
                    samples.append([float(x) for x in parts])
                except ValueError:
                    continue
        if samples:
            vals = samples[-1]  # 最后一个采样块
            for i, dev in enumerate(devices):
                mb = vals[i * 3 + 2]
                disks[dev] = mb
                total += mb
    return {"disks": disks, "total_mbps": round(total, 2)}


def net_counters():
    """各接口累计字节（跳过 lo0）。UI 层做差分得速率。"""
    r = run(["netstat", "-ibn"], timeout=10)
    counters = {}
    for line in r.out.splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        name = parts[0]
        if name.startswith("lo") or not parts[2].startswith("<Link"):
            continue
        try:
            # 从右侧定位：Coll Obytes Oerrs Opkts Ibytes Ierrs Ipkts
            # （部分行无 Address 列，左侧索引会漂移）
            ib, ob = int(parts[-5]), int(parts[-2])
        except ValueError:
            continue
        prev = counters.get(name)
        if prev is None or ib + ob >= prev[0] + prev[1]:
            counters[name] = (ib, ob)
    return counters


def battery_info():
    d = {"present": False, "percent": None, "source": "", "state": "",
         "cycles": None, "max_capacity": None, "design_capacity": None,
         "temp_c": None, "time_remaining": "", "charging": False}
    r = run(["pmset", "-g", "batt"], timeout=8)
    if r.ok and "InternalBattery" in r.out:
        d["present"] = True
        m = re.search(r"from '(.+?)'", r.out)
        if m:
            d["source"] = m.group(1)
        m = re.search(r"(\d+)%", r.out)
        if m:
            d["percent"] = int(m.group(1))
        if "charging" in r.out and "discharging" not in r.out:
            d["state"] = "充电中"
            d["charging"] = True
        elif "discharging" in r.out:
            d["state"] = "使用电池"
        elif "charged" in r.out:
            d["state"] = "已充满"
        elif "AC attached" in r.out:
            d["state"] = "接电源未充电"
        m = re.search(r"(\d+:\d+) remaining", r.out)
        if m:
            d["time_remaining"] = m.group(1)
    r2 = run(["ioreg", "-rn", "AppleSmartBattery", "-w0"], timeout=10)
    if r2.ok:
        def grab(key):
            m = re.search(r'"%s"\s*=\s*(\d+)' % key, r2.out)
            return int(m.group(1)) if m else None
        d["cycles"] = grab("CycleCount")
        d["max_capacity"] = grab("MaxCapacity")
        d["design_capacity"] = grab("DesignCapacity")
        t = grab("Temperature")
        if t:
            c = t / 10.0 - 273.15
            if not (-20 <= c <= 90):
                c = t / 100.0
            if -20 <= c <= 90:
                d["temp_c"] = round(c, 1)
        if d["max_capacity"] and d["design_capacity"]:
            d["health_pct"] = round(d["max_capacity"] / d["design_capacity"] * 100, 1)
    return d


def smart_status():
    r = run(["diskutil", "info", "disk0"], timeout=12)
    m = re.search(r"SMART Status:\s*(.+)", r.out)
    return m.group(1).strip() if m else "未知"


def hardware_info():
    d = {
        "model": sysctl("hw.model"),
        "cpu": sysctl("machdep.cpu.brand_string"),
        "cores": sysctl("hw.ncpu"),
        "perf_cores": sysctl("hw.perflevel0.physicalcpu"),
        "eff_cores": sysctl("hw.perflevel1.physicalcpu"),
        "mem": human(int(sysctl("hw.memsize") or 0)),
        "arch": platform.machine(),
        "uptime": uptime_str(),
    }
    d.update(macos_info())
    r = run(["system_profiler", "SPHardwareDataType"], timeout=45)
    for line in r.out.splitlines():
        line = line.strip()
        for key, field in (("Model Name", "model_name"), ("Model Identifier", "model_id"),
                           ("Chip", "chip"), ("Total Number of Cores", "core_detail"),
                           ("Serial Number", "serial")):
            if line.startswith(key + ":"):
                d[field] = line.split(":", 1)[1].strip()
    return d


# ---------------------------------------------------------------------------
# C1 启动项与后台服务
# ---------------------------------------------------------------------------
def login_items():
    """登录项（System Events）。未授权自动化时返回错误与指引。"""
    r = run(["osascript", "-e",
             'tell application "System Events" to get the name of every login item'], timeout=15)
    if not r.ok:
        err = r.err or ""
        if "-1743" in err or "-10004" in err or "not authorized" in err.lower() or "权限违例" in err:
            return {"error": "需要「自动化」权限：系统设置 → 隐私与安全性 → 自动化，允许本应用控制 System Events。",
                    "items": []}
        return {"error": err or "读取失败", "items": []}
    names = [x.strip() for x in r.out.strip().split(",") if x.strip()]
    r2 = run(["osascript", "-e",
              'tell application "System Events" to get the path of every login item'], timeout=15)
    paths = [x.strip() for x in r2.out.strip().split(",")] if r2.ok else []
    items = []
    for i, n in enumerate(names):
        items.append({"name": n, "path": paths[i] if i < len(paths) else ""})
    return {"error": None, "items": items}


def launchd_items():
    """扫描 LaunchAgents/LaunchDaemons plist + launchctl 加载状态。"""
    loaded = {}
    r = run(["launchctl", "list"], timeout=12)
    for line in r.out.splitlines()[1:]:
        parts = line.split(None, 2)
        if len(parts) == 3:
            loaded[parts[2]] = {"pid": parts[0], "status": parts[1]}
    dirs = [
        (os.path.join(HOME, "Library", "LaunchAgents"), "用户 Agent", "user"),
        ("/Library/LaunchAgents", "全局 Agent", "system"),
        ("/Library/LaunchDaemons", "系统 Daemon", "system"),
    ]
    items = []
    for d, kind, scope in dirs:
        if not os.path.isdir(d):
            continue
        for p in sorted(glob.glob(os.path.join(d, "*.plist"))):
            try:
                with open(p, "rb") as f:
                    data = plistlib.load(f)
            except Exception:
                data = {}
            label = data.get("Label") or os.path.splitext(os.path.basename(p))[0]
            prog = data.get("Program") or " ".join((data.get("ProgramArguments") or [])[:3])
            st = loaded.get(label, {})
            protected = label.startswith("com.apple.") or p.startswith("/System/")
            items.append({
                "label": label, "kind": kind, "scope": scope, "path": p,
                "program": prog or "-",
                "run_at_load": bool(data.get("RunAtLoad", False)),
                "keep_alive": bool(data.get("KeepAlive", False)),
                "disabled": bool(data.get("Disabled", False)),
                "loaded": label in loaded,
                "pid": st.get("pid", "-"),
                "protected": protected,
            })
    return items


def toggle_agent(item, enable):
    """启停用户级 agent。系统级返回 sudo 命令文本（不代跑）。"""
    label, path, scope = item["label"], item["path"], item["scope"]
    if scope == "system":
        if enable:
            cmd = "sudo launchctl enable system/%s && sudo launchctl bootstrap system %s" % (label, path)
        else:
            cmd = "sudo launchctl bootout system/%s" % label
        return {"ran": False, "command": cmd,
                "message": "系统级服务需管理员权限，请在终端执行以下命令："}
    domain = "gui/%d" % UID
    if enable:
        r1 = run(["launchctl", "enable", "%s/%s" % (domain, label)], timeout=15)
        r2 = run(["launchctl", "bootstrap", domain, path], timeout=15)
        ok = r2.ok or "already loaded" in (r2.err or "").lower()
        return {"ran": True, "ok": ok, "message": (r2.out + r2.err).strip() or "已启用"}
    r1 = run(["launchctl", "bootout", "%s/%s" % (domain, label)], timeout=15)
    r2 = run(["launchctl", "disable", "%s/%s" % (domain, label)], timeout=15)
    ok = r1.ok or "not found" in (r1.err or "").lower() or "no such process" in (r1.err or "").lower()
    return {"ran": True, "ok": ok, "message": (r1.out + r1.err + r2.err).strip() or "已停用"}


# ---------------------------------------------------------------------------
# B2 网络与权限诊断
# ---------------------------------------------------------------------------
def network_info():
    d = {"interfaces": [], "default_route": "", "dns": [], "wifi": ""}
    r = run(["ifconfig"], timeout=10)
    cur = None
    for line in r.out.splitlines():
        if line and not line[0].isspace() and ":" in line:
            name = line.split(":")[0]
            cur = {"name": name, "ipv4": "", "ipv6": "", "status": "", "mac": ""}
            d["interfaces"].append(cur)
            if "status: active" in line:
                cur["status"] = "active"
        elif cur is not None:
            s = line.strip()
            if s.startswith("inet "):
                cur["ipv4"] = s.split()[1]
            elif s.startswith("inet6 ") and not s.split()[1].startswith("fe80"):
                cur["ipv6"] = s.split()[1]
            elif s.startswith("status:"):
                cur["status"] = s.split(":", 1)[1].strip()
            elif s.startswith("ether "):
                cur["mac"] = s.split()[1]
    d["interfaces"] = [i for i in d["interfaces"]
                       if i["ipv4"] or i["status"] == "active" or i["name"].startswith(("en", "bridge", "utun"))]
    r = run(["route", "-n", "get", "default"], timeout=10)
    m = re.search(r"interface:\s*(\S+)", r.out)
    g = re.search(r"gateway:\s*(\S+)", r.out)
    if m:
        d["default_route"] = "%s → %s" % (m.group(1), g.group(1) if g else "?")
    r = run(["scutil", "--dns"], timeout=10)
    for m in re.finditer(r"nameserver\[\d+\]\s*:\s*(\S+)", r.out):
        if m.group(1) not in d["dns"]:
            d["dns"].append(m.group(1))
    r = run(["networksetup", "-getairportnetwork", "en0"], timeout=10)
    if r.ok and ":" in r.out:
        d["wifi"] = r.out.split(":", 1)[1].strip()
    else:
        r2 = run(["ipconfig", "getsummary", "en0"], timeout=10)
        m = re.search(r"SSID\s*:\s*(.+)", r2.out)
        d["wifi"] = m.group(1).strip() if m else "未知（macOS 26 读取 SSID 需定位权限）"
    return d


def ping_test(host="www.apple.com", count=3):
    host = re.sub(r"[^A-Za-z0-9.\-:_]", "", host)[:253] or "www.apple.com"
    r = run(["ping", "-c", str(count), "-t", "8", host], timeout=8 * count + 6)
    return r.out + r.err, r.ok


def dns_lookup(host):
    import socket
    host = re.sub(r"[^A-Za-z0-9.\-:_]", "", host)[:253]
    if not host:
        return "请输入域名"
    try:
        t0 = time.time()
        infos = socket.getaddrinfo(host, None)
        ms = (time.time() - t0) * 1000
        addrs = sorted({i[4][0] for i in infos})
        return "%s → %s（%.0f ms）" % (host, ", ".join(addrs), ms)
    except Exception as e:  # noqa: BLE001
        return "解析失败: %s" % e


def security_status():
    d = {}
    r = run(["csrutil", "status"], timeout=10)
    d["sip"] = r.out.strip() or r.err.strip() or "未知"
    r = run(["spctl", "--status"], timeout=10)
    d["gatekeeper"] = r.out.strip() or r.err.strip() or "未知"
    r = run(["fdesetup", "status"], timeout=10)
    d["filevault"] = r.out.strip() or r.err.strip() or "未知"
    r = run(["defaults", "read", "/Library/Preferences/com.apple.alf", "globalstate"], timeout=10)
    if r.ok:
        v = r.out.strip()
        d["firewall"] = {"0": "关闭", "1": "开启", "2": "开启（阻止所有传入）"}.get(v, v)
    else:
        r2 = run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"], timeout=10)
        d["firewall"] = r2.out.strip() if r2.ok else "无法读取（需管理员权限）"
    # TCC 完全磁盘访问自检：尝试读取受保护目录
    fda = "未授予（读取 ~/Library/Mail 被拒）"
    try:
        os.listdir(os.path.join(HOME, "Library", "Mail"))
        fda = "已授予（可读取受保护目录）"
    except PermissionError:
        pass
    except FileNotFoundError:
        fda = "无法判定（Mail 目录不存在）"
    except Exception:
        pass
    d["fda"] = fda
    return d


def open_privacy_pane(pane="Privacy_AllFiles"):
    run(["open", "x-apple.systempreferences:com.apple.preference.security?%s" % pane], timeout=10)


def tm_snapshots():
    r = run(["tmutil", "listlocalsnapshots", "/"], timeout=20)
    snaps = []
    for ln in r.out.splitlines():
        ln = ln.strip()
        if ln.startswith("com.apple.TimeMachine."):
            stamp = ln[len("com.apple.TimeMachine."):]
            if stamp.endswith(".local"):
                stamp = stamp[:-6]
            snaps.append({"name": ln, "stamp": stamp,
                          "delete_cmd": "sudo tmutil deletelocalsnapshots %s" % stamp})
    return snaps


# ---------------------------------------------------------------------------
# C2 存储分析
# ---------------------------------------------------------------------------
def du_bytes(path):
    total = 0
    try:
        if os.path.islink(path):
            return 0
        if os.path.isfile(path):
            return os.path.getsize(path)
        stack = [path]
        while stack:
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_file(follow_symlinks=False):
                                total += e.stat(follow_symlinks=False).st_size
                            elif e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                        except OSError:
                            continue
            except OSError:
                continue
    except OSError:
        return 0
    return total


def analyze_dir(path, progress=None, cancelled=None):
    """深度 1 目录体积分析。返回 [{name,path,bytes,is_dir}]，按体积降序。"""
    entries = []
    try:
        with os.scandir(path) as it:
            children = list(it)
    except OSError as e:
        return {"error": str(e), "rows": []}
    for i, e in enumerate(children):
        if cancelled and cancelled():
            break
        try:
            is_dir = e.is_dir(follow_symlinks=False)
            size = du_bytes(e.path) if is_dir else e.stat(follow_symlinks=False).st_size
            entries.append({"name": e.name, "path": e.path, "bytes": size, "is_dir": is_dir})
        except OSError:
            continue
        if progress:
            progress(i + 1, len(children), e.name)
    entries.sort(key=lambda x: x["bytes"], reverse=True)
    return {"error": None, "rows": entries}


def find_large_files(base=None, min_mb=500, limit=100, progress=None, cancelled=None):
    base = base or HOME
    skip = {"Library", ".Trash", "node_modules", ".git", "Caches", "Containers",
            "Application Support", "DerivedData", ".npm", ".cache"}
    hits, scanned = [], 0
    min_bytes = min_mb * 1048576
    for dp, dns, fns in os.walk(base):
        if cancelled and cancelled():
            break
        dns[:] = [x for x in dns if x not in skip and not x.startswith(".")]
        for fn in fns:
            p = os.path.join(dp, fn)
            try:
                st = os.lstat(p)
                if st.st_size >= min_bytes:
                    hits.append({"path": p, "bytes": st.st_size,
                                 "mtime": time.strftime("%Y-%m-%d", time.localtime(st.st_mtime))})
            except OSError:
                continue
        scanned += 1
        if progress and scanned % 200 == 0:
            progress(scanned, dp)
    hits.sort(key=lambda x: x["bytes"], reverse=True)
    return hits[:limit]


def move_to_trash(path):
    """移入废纸篓：优先 Finder（可恢复元数据），降级 shutil.move。绝不永久删除。"""
    if not os.path.exists(path):
        return False, "路径不存在"
    r = run(["osascript", "-e",
             'tell application "Finder" to delete (POSIX file "%s" as alias)' % path.replace('"', '')],
            timeout=30)
    if r.ok:
        return True, "已移入废纸篓（Finder）"
    trash = os.path.join(HOME, ".Trash")
    try:
        os.makedirs(trash, exist_ok=True)
        name = os.path.basename(path.rstrip(os.sep))
        target = os.path.join(trash, name)
        i = 1
        while os.path.exists(target):
            base, ext = os.path.splitext(name)
            target = os.path.join(trash, "%s_%d%s" % (base, i, ext))
            i += 1
        shutil.move(path, target)
        return True, "已移入废纸篓：%s" % target
    except Exception as e:  # noqa: BLE001
        return False, "移动失败（可能是 TCC 权限边界）：%s" % e


# ---------------------------------------------------------------------------
# C3 垃圾清理（集成 vendor/scan.py + clean.py）
# ---------------------------------------------------------------------------
def cleaner_scan(include_system=False, no_large=True, no_docker=False, extra=None):
    ensure_data_dir()
    manifest = os.path.join(DATA_DIR, "manifest.json")
    argv = ["python3", os.path.join(VENDOR_DIR, "scan.py"), "--out", manifest]
    if include_system:
        argv.append("--include-system")
    if no_large:
        argv.append("--no-large")
    if no_docker:
        argv.append("--no-docker")
    if extra:
        argv.extend(extra)
    r = run(argv, timeout=900)
    if not os.path.exists(manifest):
        return {"error": r.err or r.out or "扫描未产出 manifest", "manifest": None}
    try:
        with open(manifest, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {"error": None, "manifest": manifest, "data": data, "summary": r.out}
    except Exception as e:  # noqa: BLE001
        return {"error": "manifest 解析失败: %s" % e, "manifest": None}


def cleaner_preview(categories):
    manifest = os.path.join(DATA_DIR, "manifest.json")
    argv = ["python3", os.path.join(VENDOR_DIR, "clean.py"),
            "--manifest", manifest, "--categories", ",".join(categories)]
    r = run(argv, timeout=120)
    return r.out + ("\n" + r.err if r.err else ""), r.ok


def cleaner_apply(categories, approved_paths=None):
    """执行清理（移入废纸篓）。approved_paths 用于逐项确认类目。"""
    manifest = os.path.join(DATA_DIR, "manifest.json")
    argv = ["python3", os.path.join(VENDOR_DIR, "clean.py"),
            "--manifest", manifest, "--categories", ",".join(categories), "--apply"]
    if approved_paths:
        ap = os.path.join(DATA_DIR, "approved.json")
        with open(ap, "w", encoding="utf-8") as f:
            json.dump(sorted(set(approved_paths)), f, ensure_ascii=False, indent=1)
        argv += ["--approved", ap]
    r = run(argv, timeout=1800)
    log_path = os.path.join(DATA_DIR, "cleanup_log.json")
    log = None
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8") as f:
                log = json.load(f)
        except Exception:
            pass
    return {"output": r.out + ("\n" + r.err if r.err else ""), "ok": r.ok,
            "log": log, "log_path": log_path}


def cleaner_system_command(categories):
    manifest = os.path.join(DATA_DIR, "manifest.json")
    return ("python3 %s --manifest %s --categories %s --apply --system --sudo"
            % (os.path.join(VENDOR_DIR, "clean.py"), manifest, ",".join(categories)))


# ---------------------------------------------------------------------------
# C4 系统维护操作注册表
# kind: run=可直接执行（需确认）；sudo=只给命令；info=只读
# risk: low / medium / high / readonly
# ---------------------------------------------------------------------------
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
              "LaunchServices.framework/Support/lsregister")

MAINTENANCE_OPS = [
    {"id": "flush_dns", "name": "刷新 DNS 缓存", "risk": "sudo",
     "desc": "解析异常/切换网络后使用。只清解析器缓存，不影响路由与 VPN。",
     "command": "sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder"},
    {"id": "purge", "name": "释放非活跃内存", "risk": "sudo",
     "desc": "强制把非活跃内存页换出。仅排障时使用，日常无益（系统自管内存）。",
     "command": "sudo purge"},
    {"id": "font_cache", "name": "清除字体缓存", "risk": "sudo",
     "desc": "字体显示异常/重复时使用。清除后需注销或重启，系统自动重建。",
     "command": "sudo atsutil databases -remove"},
    {"id": "tm_delete", "name": "删除 Time Machine 本地快照", "risk": "sudo",
     "desc": "快照是恢复点，删除即失去对应还原能力；系统缺空间时会自动回收，通常无需手动。需 sudo + 完全磁盘访问（授权给实际执行命令的 App）。",
     "command": "sudo tmutil deletelocalsnapshots <日期戳>"},
    {"id": "spotlight", "name": "重建 Spotlight 索引", "risk": "sudo",
     "desc": "⚠️ 仅在确诊索引故障后使用：数小时 CPU/发热/耗电。不要当作例行维护。",
     "command": "sudo mdutil -E /"},
    {"id": "lsregister", "name": "重建 LaunchServices 数据库", "risk": "low",
     "desc": "修复「打开方式」错乱/图标异常。耗时 1-3 分钟，期间 Dock 可能短暂刷新。",
     "argv": [LSREGISTER, "-kill", "-r", "-domain", "local", "-domain", "system", "-domain", "user"],
     "timeout": 600},
    {"id": "quicklook", "name": "重置 QuickLook 缩略图缓存", "risk": "low",
     "desc": "预览卡住/缩略图损坏时使用。重建后首次预览稍慢，属预期。",
     "argv": ["qlmanage", "-r", "cache"], "timeout": 60},
    {"id": "restart_dock", "name": "重启 Dock", "risk": "low",
     "desc": "Dock 卡死/图标异常时使用。窗口不受影响，Dock 自动重启。",
     "argv": ["killall", "Dock"], "timeout": 15},
    {"id": "restart_finder", "name": "重启 Finder", "risk": "low",
     "desc": "Finder 无响应时使用。已打开的 Finder 窗口会关闭，桌面短暂消失后恢复。",
     "argv": ["killall", "Finder"], "timeout": 15},
    {"id": "verify_disk", "name": "校验启动卷文件系统（只读）", "risk": "readonly",
     "desc": "diskutil verifyVolume /：只检查不修复，耗时数分钟。修复需在恢复模式用磁盘工具急救。",
     "argv": ["diskutil", "verifyVolume", "/"], "timeout": 900},
    {"id": "tm_list", "name": "列出本地快照（只读）", "risk": "readonly",
     "desc": "查看当前 APFS 本地快照。删除命令见上方「删除本地快照」。",
     "argv": ["tmutil", "listlocalsnapshots", "/"], "timeout": 30},
    {"id": "empty_trash", "name": "清空废纸篓", "risk": "high",
     "desc": "⚠️ 不可恢复！废纸篓内所有文件将被永久删除。移入废纸篓≠释放空间，清空才真正腾出磁盘。",
     "special": "empty_trash"},
]


def empty_trash():
    r = run(["osascript", "-e", 'tell application "Finder" to empty trash'], timeout=300)
    if r.ok:
        return True, "废纸篓已清空"
    return False, (r.err or "执行失败").strip() + "（可在 Finder 中手动清空）"


def run_maintenance(op):
    if op.get("special") == "empty_trash":
        ok, msg = empty_trash()
        return {"ok": ok, "output": msg}
    argv = op.get("argv")
    if not argv:
        return {"ok": False, "output": "该操作只提供命令，请在终端执行。"}
    if not os.path.exists(argv[0]) and shutil.which(argv[0]) is None:
        return {"ok": False, "output": "命令不存在: %s" % argv[0]}
    r = run(argv, timeout=op.get("timeout", 60))
    return {"ok": r.ok, "output": (r.out + "\n" + r.err).strip() or "（无输出）"}