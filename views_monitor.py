# -*- coding: utf-8 -*-
"""A 组视图：总览仪表盘、进程监控、磁盘与网络（全部只读，结束进程除外）。"""
import time
import tkinter as tk
from tkinter import ttk, messagebox

import core
from widgets import (ViewBase, StatCard, make_table, set_rows, sort_by_column,
                     confirm, async_run, base_font, ACCENT, GREEN, ORANGE, RED,
                     PURPLE, MUTED, PANEL)


class DashboardView(ViewBase):
    title = "总览仪表盘"
    subtitle = "CPU · 内存 · 磁盘 · 网络 · 电池 · 进程，自动刷新"
    badge = "readonly"

    def build(self):
        self.interval = tk.IntVar(value=3)
        self.paused = tk.BooleanVar(value=False)
        self._sampling = False
        self._active = False
        self._prev_net = None
        self._prev_t = None

        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        ttk.Label(bar, text="刷新间隔").pack(side="left")
        ttk.Spinbox(bar, from_=2, to=30, width=4, textvariable=self.interval).pack(side="left", padx=6)
        ttk.Label(bar, text="秒").pack(side="left")
        self.pause_btn = ttk.Checkbutton(bar, text="暂停", variable=self.paused)
        self.pause_btn.pack(side="left", padx=14)
        ttk.Button(bar, text="立即刷新", command=self.refresh_now).pack(side="left")
        self.status_var = tk.StringVar(value="等待首次采样…")
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(side="right")

        cards = ttk.Frame(self.body)
        cards.pack(fill="x", pady=(10, 0))
        for i in range(3):
            cards.columnconfigure(i, weight=1, uniform="card")
        self.card_cpu = StatCard(cards, "CPU 使用率", ACCENT, chart_fmt=lambda v: "%.1f%%" % v)
        self.card_mem = StatCard(cards, "内存占用", PURPLE, chart_fmt=lambda v: "%.1f%%" % v)
        self.card_disk = StatCard(cards, "启动卷剩余空间", GREEN, with_chart=False)
        self.card_net = StatCard(cards, "网络下载速率", ORANGE, chart_fmt=lambda v: core.human(v) + "/s")
        self.card_batt = StatCard(cards, "电池", GREEN, with_chart=False)
        self.card_sys = StatCard(cards, "系统负载 / 运行时长", MUTED, with_chart=False)
        for idx, c in enumerate((self.card_cpu, self.card_mem, self.card_disk,
                                 self.card_net, self.card_batt, self.card_sys)):
            c.grid(row=idx // 3, column=idx % 3, sticky="nsew", padx=5, pady=5)

        ttk.Label(self.body, text="CPU 占用 Top 6 进程", style="H2.TLabel").pack(anchor="w", pady=(12, 4))
        tf, self.proc_tree = make_table(
            self.body,
            [("pid", "PID"), ("name", "进程"), ("user", "用户"), ("cpu", "CPU %"),
             ("mem", "内存 %"), ("rss", "物理内存")],
            [70, 300, 110, 80, 80, 110],
            anchors={"pid": "e", "cpu": "e", "mem": "e", "rss": "e"}, height=6)
        tf.pack(fill="both", expand=True)

    def on_show(self):
        self._active = True
        self.refresh_now()

    def on_hide(self):
        self._active = False
        self.cancel_timers()

    def refresh_now(self):
        if self._sampling or not self._active:
            return
        self._sampling = True
        self.status_var.set("采样中…")

        def work():
            cpu = core.cpu_sample()
            mem = core.mem_info()
            vols = core.disk_volumes()
            net = core.net_counters()
            batt = core.battery_info()
            procs = core.processes(limit=6)
            return cpu, mem, vols, net, batt, procs

        def done(res):
            self._sampling = False
            if not self._active:
                return
            cpu, mem, vols, net, batt, procs = res
            self._update(cpu, mem, vols, net, batt, procs)
            self.status_var.set("更新于 " + time.strftime("%H:%M:%S"))
            if not self.paused.get():
                self.add_timer(max(2, self.interval.get()) * 1000, self.refresh_now)

        def err(e):
            self._sampling = False
            if self._active:
                self.status_var.set("采样失败: %s" % e)
                self.add_timer(5000, self.refresh_now)

        async_run(self, work, done, on_error=err)

    def _update(self, cpu, mem, vols, net, batt, procs):
        if cpu.get("total") is not None:
            sub = "用户 %.1f%% · 系统 %.1f%%" % (cpu.get("user") or 0, cpu.get("sys") or 0)
            if cpu.get("note"):
                sub += "（%s）" % cpu["note"]
            self.card_cpu.set("%.1f%%" % cpu["total"], sub, cpu["total"])
        else:
            self.card_cpu.set("不可用", "top 受限且无负载数据")
        self.card_mem.set("%.1f%%" % mem.get("used_pct", 0),
                          "已用 %s / %s · 压力%s · Swap %s" % (
                              core.human(mem.get("used", 0)), core.human(mem["total"]),
                              mem.get("pressure", "?"), core.human(mem.get("swap_used", 0))),
                          mem.get("used_pct", 0))
        root_vol = next((v for v in vols if v["mount"] == "/"), None)
        if root_vol:
            self.card_disk.set(core.human(root_vol["avail"]),
                               "共 %s · 已用 %s（%s）" % (core.human(root_vol["total"]),
                                                          core.human(root_vol["used"]), root_vol["cap"]))
        now = time.time()
        down = up = 0.0
        if self._prev_net and self._prev_t:
            dt = max(0.2, now - self._prev_t)
            for name, (ib, ob) in net.items():
                pib, pob = self._prev_net.get(name, (ib, ob))
                down += max(0, ib - pib) / dt
                up += max(0, ob - pob) / dt
        self._prev_net, self._prev_t = net, now
        self.card_net.set(core.human(down) + "/s", "上传 %s/s" % core.human(up), down)
        if batt.get("present"):
            self.card_batt.set("%s%%" % batt.get("percent", "?"),
                               "%s · %s%s" % (batt.get("source", ""), batt.get("state", ""),
                                              (" · 循环 %s 次" % batt["cycles"]) if batt.get("cycles") else ""))
        else:
            self.card_batt.set("无电池", "台式机或未检测到")
        self.card_sys.set("负载 %.2f" % (cpu.get("load1") or 0),
                          "%s 核 · 已运行 %s" % (cpu.get("cores") or "?", core.uptime_str()))
        rows = [(p["pid"], p["name"], p["user"], "%.1f" % p["cpu"],
                 "%.1f" % p["mem"], core.human(p["rss"])) for p in procs.get("rows", [])]
        set_rows(self.proc_tree, rows)


class ProcessView(ViewBase):
    title = "进程监控"
    subtitle = "搜索 / 排序 / 结束进程（结束操作需确认）"
    badge = "readonly"

    def build(self):
        self._rows = []
        self._sort_rev = {}
        self._active = False
        self._busy = False
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        ttk.Label(bar, text="搜索").pack(side="left")
        self.search = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.search, width=24)
        e.pack(side="left", padx=6)
        self.search.trace_add("write", lambda *_: self._render())
        ttk.Label(bar, text="自动刷新").pack(side="left", padx=(16, 4))
        self.interval = tk.StringVar(value="手动")
        cb = ttk.Combobox(bar, textvariable=self.interval, width=6, state="readonly",
                          values=["手动", "2秒", "5秒", "10秒"])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda *_: self._restart_timer())
        ttk.Button(bar, text="刷新", command=self.refresh_now).pack(side="left", padx=10)
        ttk.Button(bar, text="结束进程 (TERM)", command=lambda: self.kill(False)).pack(side="left", padx=4)
        ttk.Button(bar, text="强制结束 (KILL)", style="Danger.TButton",
                   command=lambda: self.kill(True)).pack(side="left", padx=4)
        self.count_var = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.count_var, style="Muted.TLabel").pack(side="right")

        tf, self.tree = make_table(
            self.body,
            [("pid", "PID"), ("name", "进程名"), ("user", "用户"), ("cpu", "CPU %"),
             ("mem", "内存 %"), ("rss", "物理内存"), ("etime", "运行时长"), ("path", "可执行文件路径")],
            [70, 220, 100, 75, 75, 100, 100, 380],
            anchors={"pid": "e", "cpu": "e", "mem": "e", "rss": "e"}, height=20)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        cols = ["pid", "name", "user", "cpu", "mem", "rss", "etime"]
        for c in cols:
            self.tree.heading(c, command=lambda cc=c: sort_by_column(self.tree, cc, self._sort_rev))
        ttk.Label(self.body, style="Muted.TLabel",
                  text="提示：结束系统进程可能提示权限不足（需 sudo）；强制结束(SIGKILL)不会给进程保存数据的机会。"
                  ).pack(anchor="w", pady=(6, 0))

    def on_show(self):
        self._active = True
        self.refresh_now()

    def on_hide(self):
        self._active = False
        self.cancel_timers()

    def _restart_timer(self):
        self.cancel_timers()
        if self._active and self.interval.get() != "手动":
            sec = int(self.interval.get().replace("秒", ""))
            self.add_timer(sec * 1000, self._tick)

    def _tick(self):
        self.refresh_now()
        self._restart_timer()

    def refresh_now(self):
        if self._busy:
            return
        self._busy = True

        def done(res):
            self._busy = False
            if not self._active:
                return
            if res.get("error") and not res.get("rows"):
                self.count_var.set("读取失败: %s" % res["error"])
                return
            self._rows = res["rows"]
            self._render()
            if res.get("error"):
                self.count_var.set("⚠️ %s" % res["error"])

        def err(e):
            self._busy = False
            self.count_var.set("错误: %s" % e)

        async_run(self, core.processes, done, on_error=err)

    def _render(self):
        q = self.search.get().strip().lower()
        rows = self._rows
        if q:
            rows = [p for p in rows if q in p["name"].lower() or q in p["user"].lower()
                    or q == str(p["pid"]) or q in p["path"].lower()]
        data = [(p["pid"], p["name"], p["user"], "%.1f" % p["cpu"], "%.1f" % p["mem"],
                 core.human(p["rss"]), p["etime"], p["path"]) for p in rows]
        set_rows(self.tree, data)
        self.count_var.set("%d / %d 个进程 · %s" % (len(rows), len(self._rows), time.strftime("%H:%M:%S")))

    def _selected_pid(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("未选择", "请先在表中选择一个进程。", parent=self)
            return None
        vals = self.tree.item(sel[0], "values")
        return int(vals[0]), vals[1]

    def kill(self, force):
        got = self._selected_pid()
        if not got:
            return
        pid, name = got
        if force:
            ok = confirm(self, "强制结束进程",
                         "将向 %s (PID %d) 发送 SIGKILL。\n进程立即终止，未保存的数据会丢失，且不可撤销。" % (name, pid),
                         risk="high", detail="PID: %d\n进程: %s\n信号: SIGKILL（不可捕获、不可忽略）" % (pid, name),
                         confirm_text="强制结束")
        else:
            ok = confirm(self, "结束进程",
                         "向 %s (PID %d) 发送 SIGTERM？\n进程可自行清理后退出；系统关键进程请勿结束。" % (name, pid),
                         risk="medium")
        if not ok:
            return
        success, msg = core.kill_process(pid, force)
        if success:
            self.refresh_now()
        else:
            messagebox.showwarning("未能结束", msg, parent=self)


class DiskNetView(ViewBase):
    title = "磁盘与网络"
    subtitle = "卷容量 · 磁盘 I/O · 网卡流量速率 · SMART（只读）"
    badge = "readonly"

    def build(self):
        self._active = False
        self._busy = False
        self._prev_net = None
        self._prev_t = None
        top = ttk.Frame(self.body)
        top.pack(fill="x")
        ttk.Button(top, text="刷新", command=self.refresh_now).pack(side="left")
        self.smart_var = tk.StringVar(value="SMART: 检测中…")
        ttk.Label(top, textvariable=self.smart_var, style="Muted.TLabel").pack(side="left", padx=16)
        self.io_card = StatCard(top, "磁盘 I/O（合计）", ACCENT, chart_fmt=lambda v: "%.2f MB/s" % v)
        self.io_card.pack(side="right")

        ttk.Label(self.body, text="挂载卷", style="H2.TLabel").pack(anchor="w", pady=(12, 4))
        vf, self.vol_tree = make_table(
            self.body, [("fs", "设备"), ("mount", "挂载点"), ("total", "容量"),
                        ("used", "已用"), ("avail", "可用"), ("cap", "使用率")],
            [160, 260, 110, 110, 110, 80],
            anchors={"total": "e", "used": "e", "avail": "e", "cap": "e"}, height=6)
        vf.pack(fill="x")

        ttk.Label(self.body, text="网络接口（累计流量与实时速率）", style="H2.TLabel").pack(anchor="w", pady=(12, 4))
        nf, self.net_tree = make_table(
            self.body, [("name", "接口"), ("ib", "累计接收"), ("ob", "累计发送"),
                        ("down", "下载速率"), ("up", "上传速率")],
            [120, 150, 150, 150, 150],
            anchors={"ib": "e", "ob": "e", "down": "e", "up": "e"}, height=8)
        nf.pack(fill="both", expand=True)

    def on_show(self):
        self._active = True
        self.refresh_now()
        async_run(self, core.smart_status,
                  lambda s: self.smart_var.set("SMART（disk0）: %s" % s))
        self.add_timer(3000, self._tick)

    def on_hide(self):
        self._active = False
        self.cancel_timers()

    def _tick(self):
        if self._active:
            self.refresh_now()
            self.add_timer(3000, self._tick)

    def refresh_now(self):
        if self._busy:
            return
        self._busy = True

        def work():
            return core.disk_volumes(), core.disk_io_sample(), core.net_counters()

        def done(res):
            self._busy = False
            if not self._active:
                return
            vols, io, net = res
            set_rows(self.vol_tree, [(v["fs"], v["mount"], core.human(v["total"]),
                                      core.human(v["used"]), core.human(v["avail"]), v["cap"])
                                     for v in vols])
            self.io_card.set("%.2f MB/s" % io["total_mbps"],
                             " · ".join("%s %.2f" % (k, v) for k, v in io["disks"].items()) or "无数据",
                             io["total_mbps"])
            now = time.time()
            rows = []
            dt = max(0.2, now - self._prev_t) if self._prev_t else None
            for name, (ib, ob) in sorted(net.items()):
                down = up = "-"
                if dt and name in self._prev_net:
                    pib, pob = self._prev_net[name]
                    down = core.human(max(0, ib - pib) / dt) + "/s"
                    up = core.human(max(0, ob - pob) / dt) + "/s"
                rows.append((name, core.human(ib), core.human(ob), down, up))
            self._prev_net, self._prev_t = net, now
            set_rows(self.net_tree, rows)

        def err(e):
            self._busy = False

        async_run(self, work, done, on_error=err)