# -*- coding: utf-8 -*-
"""B/D 组视图：电池与硬件、网络与权限诊断、关于/帮助（全部只读）。"""
import tkinter as tk
from tkinter import ttk, messagebox

import core
from widgets import (ViewBase, make_table, set_rows, async_run, base_font,
                     GREEN, ORANGE, RED, MUTED, PANEL)


def kv_grid(parent, pairs, columns=2):
    """pairs: [(label, value)] 网格展示。"""
    frame = ttk.Frame(parent)
    for i, (k, v) in enumerate(pairs):
        r, c = divmod(i, columns)
        ttk.Label(frame, text=k, style="Muted.TLabel").grid(row=r, column=c * 2, sticky="w", padx=(0, 8), pady=3)
        ttk.Label(frame, text=str(v), font=base_font(13, "bold")).grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 28), pady=3)
    return frame


class HardwareView(ViewBase):
    title = "电池与硬件"
    subtitle = "电池健康 · 机型芯片 · 系统版本（只读）"
    badge = "readonly"

    def build(self):
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        self.btn = ttk.Button(bar, text="刷新", command=self.refresh)
        self.btn.pack(side="left")
        self.status = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side="left", padx=12)

        self.batt_frame = ttk.LabelFrame(self.body, text="电池", padding=12)
        self.batt_frame.pack(fill="x", pady=(10, 0))
        self.batt_grid = None
        self.hw_frame = ttk.LabelFrame(self.body, text="硬件", padding=12)
        self.hw_frame.pack(fill="x", pady=(10, 0))
        self.hw_grid = None
        self.sys_frame = ttk.LabelFrame(self.body, text="系统", padding=12)
        self.sys_frame.pack(fill="x", pady=(10, 0))
        self.sys_grid = None

    def on_show(self):
        self.refresh()

    def refresh(self):
        self.status.set("读取中（system_profiler 可能需数秒）…")

        def work():
            return core.battery_info(), core.hardware_info()

        def done(res):
            batt, hw = res
            self.status.set("")
            pairs = []
            if batt.get("present"):
                pairs = [("电量", "%s%%" % batt.get("percent", "?")),
                         ("电源", batt.get("source") or "-"),
                         ("状态", batt.get("state") or "-"),
                         ("剩余时间", batt.get("time_remaining") or "-"),
                         ("循环次数", batt.get("cycles") if batt.get("cycles") is not None else "-"),
                         ("最大容量", batt.get("max_capacity") if batt.get("max_capacity") is not None else "-"),
                         ("设计容量", batt.get("design_capacity") if batt.get("design_capacity") is not None else "-"),
                         ("健康度", ("%.1f%%" % batt["health_pct"]) if batt.get("health_pct") else "-"),
                         ("电池温度", ("%.1f °C" % batt["temp_c"]) if batt.get("temp_c") is not None else "-")]
            else:
                pairs = [("电池", "未检测到（台式机或无电池设备）")]
            if self.batt_grid:
                self.batt_grid.destroy()
            self.batt_grid = kv_grid(self.batt_frame, pairs, columns=3)
            self.batt_grid.pack(anchor="w")

            hp = [("机型", hw.get("model_name") or hw.get("model") or "-"),
                  ("型号标识", hw.get("model_id") or hw.get("model") or "-"),
                  ("芯片", hw.get("chip") or hw.get("cpu") or "-"),
                  ("CPU 核心", hw.get("core_detail") or ("%s 核" % hw.get("cores") if hw.get("cores") else "-")),
                  ("性能/能效核", "%s / %s" % (hw.get("perf_cores") or "?", hw.get("eff_cores") or "?")),
                  ("内存", hw.get("mem") or "-"),
                  ("架构", hw.get("arch") or "-")]
            if self.hw_grid:
                self.hw_grid.destroy()
            self.hw_grid = kv_grid(self.hw_frame, hp, columns=2)
            self.hw_grid.pack(anchor="w")

            sp = [("macOS 版本", "%s (%s)" % (hw.get("version", "?"), hw.get("build", "?"))),
                  ("主机名", hw.get("hostname") or "-"),
                  ("运行时长", hw.get("uptime") or "-"),
                  ("Apple Silicon", "是" if hw.get("apple_silicon") else "否")]
            if self.sys_grid:
                self.sys_grid.destroy()
            self.sys_grid = kv_grid(self.sys_frame, sp, columns=2)
            self.sys_grid.pack(anchor="w")

        async_run(self, work, done, busy_btn=self.btn)


class DiagView(ViewBase):
    title = "网络与权限诊断"
    subtitle = "连接状态 · DNS · 安全开关 · TCC 权限自检（只读）"
    badge = "readonly"

    def build(self):
        nb = ttk.Notebook(self.body)
        nb.pack(fill="both", expand=True)
        self.net_tab = ttk.Frame(nb, padding=10)
        self.sec_tab = ttk.Frame(nb, padding=10)
        nb.add(self.net_tab, text="网络诊断")
        nb.add(self.sec_tab, text="安全与权限")
        self._build_net()
        self._build_sec()

    def _build_net(self):
        bar = ttk.Frame(self.net_tab)
        bar.pack(fill="x")
        self.net_btn = ttk.Button(bar, text="刷新网络信息", command=self.refresh_net)
        self.net_btn.pack(side="left")
        self.route_var = tk.StringVar(value="默认路由: -")
        self.dns_var = tk.StringVar(value="DNS: -")
        self.wifi_var = tk.StringVar(value="Wi-Fi: -")
        for v in (self.route_var, self.dns_var, self.wifi_var):
            ttk.Label(bar, textvariable=v, style="Muted.TLabel").pack(side="left", padx=12)

        tf, self.if_tree = make_table(
            self.net_tab, [("name", "接口"), ("ipv4", "IPv4"), ("ipv6", "IPv6"),
                           ("status", "状态"), ("mac", "MAC")],
            [90, 140, 260, 90, 160], height=7)
        tf.pack(fill="x", pady=(10, 0))

        test = ttk.LabelFrame(self.net_tab, text="连通性测试", padding=10)
        test.pack(fill="both", expand=True, pady=(12, 0))
        row = ttk.Frame(test)
        row.pack(fill="x")
        ttk.Label(row, text="目标主机").pack(side="left")
        self.host = tk.StringVar(value="www.apple.com")
        ttk.Entry(row, textvariable=self.host, width=26).pack(side="left", padx=6)
        self.ping_btn = ttk.Button(row, text="Ping 测试", command=self.do_ping)
        self.ping_btn.pack(side="left", padx=4)
        self.dns_btn = ttk.Button(row, text="域名解析", command=self.do_dns)
        self.dns_btn.pack(side="left", padx=4)
        from widgets import Console
        self.console = Console(test, height=8)
        self.console.pack(fill="both", expand=True, pady=(8, 0))

    def _build_sec(self):
        bar = ttk.Frame(self.sec_tab)
        bar.pack(fill="x")
        self.sec_btn = ttk.Button(bar, text="刷新安全状态", command=self.refresh_sec)
        self.sec_btn.pack(side="left")
        self.sec_frame = ttk.LabelFrame(self.sec_tab, text="系统安全开关", padding=12)
        self.sec_frame.pack(fill="x", pady=(10, 0))
        self.sec_grid = None

        tcc = ttk.LabelFrame(self.sec_tab, text="TCC 权限指引（监控无需授权；清理/登录项需要）", padding=12)
        tcc.pack(fill="x", pady=(10, 0))
        items = [
            ("完全磁盘访问（FDA）", "清理 Mail/容器等受保护目录需要。授权给运行本应用的程序（python3 / MacToolbox）。", "Privacy_AllFiles"),
            ("自动化", "读取登录项、通过 Finder 移废纸篓需要（控制 System Events / Finder）。", "Privacy_Automation"),
            ("定位服务", "macOS 26 读取 Wi-Fi SSID 需要。", "Privacy_LocationServices"),
        ]
        for name, desc, pane in items:
            row = ttk.Frame(tcc)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=name, font=base_font(13, "bold"), width=22).pack(side="left")
            ttk.Label(row, text=desc, style="Muted.TLabel", wraplength=560).pack(side="left", padx=8)
            ttk.Button(row, text="打开设置", command=lambda p=pane: core.open_privacy_pane(p)).pack(side="right")
        ttk.Label(tcc, style="Muted.TLabel", wraplength=860,
                  text="注意：sudo 与 TCC 是两道独立的闸。tmutil 写操作除 sudo 外还需 FDA，且必须授权给你实际敲命令的那个 App"
                       "（给 Terminal 授权对 iTerm2 / VS Code 无效）。本应用不索取管理员权限，所有 sudo 命令只展示供你在终端执行。"
                  ).pack(anchor="w", pady=(8, 0))

    def on_show(self):
        self.refresh_net()
        self.refresh_sec()

    def refresh_net(self):
        def done(d):
            self.route_var.set("默认路由: " + (d.get("default_route") or "-"))
            self.dns_var.set("DNS: " + (", ".join(d.get("dns", [])) or "-"))
            self.wifi_var.set("Wi-Fi: " + (d.get("wifi") or "-"))
            set_rows(self.if_tree, [(i["name"], i["ipv4"] or "-", i["ipv6"] or "-",
                                     i["status"] or "-", i["mac"] or "-") for i in d["interfaces"]])
        async_run(self, core.network_info, done, busy_btn=self.net_btn)

    def refresh_sec(self):
        def done(d):
            pairs = [("SIP 系统完整性保护", d.get("sip", "-")),
                     ("Gatekeeper", d.get("gatekeeper", "-")),
                     ("FileVault 磁盘加密", d.get("filevault", "-")),
                     ("应用防火墙", d.get("firewall", "-")),
                     ("完全磁盘访问自检", d.get("fda", "-"))]
            if self.sec_grid:
                self.sec_grid.destroy()
            self.sec_grid = kv_grid(self.sec_frame, pairs, columns=1)
            self.sec_grid.pack(anchor="w")
        async_run(self, core.security_status, done, busy_btn=self.sec_btn)

    def do_ping(self):
        host = self.host.get().strip()
        self.console.append("→ ping %s" % host)

        def done(res):
            out, ok = res
            self.console.append(out.strip() or "(无输出)")
            self.console.append("结果: %s\n" % ("连通" if ok else "失败/超时"))
        async_run(self, lambda: core.ping_test(host), done, busy_btn=self.ping_btn)

    def do_dns(self):
        host = self.host.get().strip()
        async_run(self, lambda: core.dns_lookup(host),
                  lambda s: self.console.append("→ " + s + "\n"), busy_btn=self.dns_btn)


class AboutView(ViewBase):
    title = "关于 / 帮助"
    subtitle = "功能速查 · 安全纪律 · 调研来源"
    badge = "readonly"

    TEXT = """MacToolbox 1.0 — macOS 系统监控与优化工具箱
运行环境：macOS 12+ · Python 3.9+（Tkinter）· 零第三方依赖 · 不联网、无遥测

【界面分区】
🟢 只读监控：总览仪表盘 / 进程监控 / 磁盘与网络 / 电池与硬件 / 网络与权限诊断
🟠 管理操作（会修改系统）：启动项与后台服务 / 存储空间分析 / 垃圾清理 / 系统维护
🔴 高风险操作（不可恢复）：红色对话框 + 勾选知晓 + 二次确认（如清空废纸篓、强制结束进程）
🟣 需 sudo 的操作：本应用只展示命令并提供复制，绝不代跑管理员权限

【安全纪律】
1. 清理先扫描（只读）→ 勾选 → dry-run 预览 → 确认后才执行；默认移入废纸篓，可恢复。
2. npm / Python / Docker / AI 模型 / 快照 / 模拟器等类目必须逐条勾选确认。
3. 不动用户核心数据：文档、桌面、照片、邮件正文、钥匙串、.app 本体、工程源码。
4. Apple 与受保护系统启动项只读；停用优先于删除。
5. 移入废纸篓 ≠ 释放空间，清空废纸篓才真正腾出磁盘。
6. Docker.raw 体积与 Docker 内部资源（构建缓存/镜像/容器）重叠，分开列、不相加。
7. 每次清理写审计日志：~/Library/Application Support/MacToolbox/cleanup_log.json
8. 不提供路由刷新（route flush）：会打断 VPN/代理；不提供 SMC/NVRAM 重置（Apple Silicon 无此机制）。

【权限需求】
· 监控/诊断：无需特殊权限
· 登录项读取：自动化（System Events）
· 清理受保护目录（Mail/容器）：完全磁盘访问
· 废纸篓操作：Finder 自动化（可选，失败自动降级为直接移入 ~/.Trash）
· Wi-Fi SSID：定位服务（macOS 26）
· 系统级清理/服务/DNS 刷新等：sudo（由你在终端执行）

【异常与兼容性】
· 命令缺失/受限自动降级（top 受限 → 负载均值估算）；TCC 拒绝如实标注并跳过。
· 清理路径跨版本映射由内置 scan.py 引擎处理（Mail Vx、密封系统卷、Rosetta、Docker 布局）。
· 数据目录：~/Library/Application Support/MacToolbox/

【调研来源】
· github.com/exelban/stats（MIT，43k+ star）— 监控模块划分
· pearcleaner.com（11.7k star）— 启动项管理、废纸篓优先、逐项确认
· OnyX（Titanium Software）— 维护操作与按版本适配
· GrandPerspective / OmniDiskSweeper — 存储分析
· MacRumors《10 Minute Mac Fixes》、mole.fit 维护安全指南、MacPaw 博客 — 社区维护共识
· macos-system-cleaner v2.2.0 技能引擎（vendor/scan.py、clean.py）— 36 类跨版本清理
"""

    def build(self):
        from tkinter import scrolledtext
        box = scrolledtext.ScrolledText(self.body, font=base_font(13), bg=PANEL,
                                        relief="solid", borderwidth=1, padx=16, pady=12, wrap="word")
        box.pack(fill="both", expand=True)
        box.insert("1.0", self.TEXT)
        box.configure(state="disabled")