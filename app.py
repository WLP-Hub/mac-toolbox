# -*- coding: utf-8 -*-
"""MacToolbox — macOS 系统监控与优化工具箱 · 入口。

用法：
  python3 app.py            启动桌面应用
  python3 app.py --selftest 无 GUI 自检全部采集器
  python3 app.py --smoke    构建完整 UI 后自动退出（冒烟测试）
"""
import os
import sys
import json
import time
import tkinter as tk
from tkinter import ttk

import core
from widgets import setup_style, base_font, BG, PANEL, TEXT, MUTED, ACCENT, GREEN, ORANGE, RED, PURPLE
from views_monitor import DashboardView, ProcessView, DiskNetView
from views_info import HardwareView, DiagView, AboutView
from views_manage import StartupView, StorageView, CleanView, MaintenanceView

GROUPS = [
    ("实时监控 · 只读", GREEN, [
        ("dashboard", "总览仪表盘", DashboardView),
        ("process", "进程监控", ProcessView),
        ("disknet", "磁盘与网络", DiskNetView),
    ]),
    ("系统信息 · 只读", GREEN, [
        ("hardware", "电池与硬件", HardwareView),
        ("diag", "网络与权限诊断", DiagView),
    ]),
    ("管理操作 · 会修改系统", ORANGE, [
        ("startup", "启动项与后台服务", StartupView),
        ("storage", "存储空间分析", StorageView),
        ("clean", "垃圾清理", CleanView),
        ("maintenance", "系统维护", MaintenanceView),
    ]),
    ("帮助", MUTED, [
        ("about", "关于 / 帮助", AboutView),
    ]),
]


class App:
    def __init__(self, root):
        self.root = root
        root.title("MacToolbox · macOS 监控与优化工具箱")
        root.geometry("1260x820")
        root.minsize(1080, 680)
        root.configure(bg=BG)
        setup_style(root)
        self.views = {}
        self.current = None
        self._build_sidebar()
        self.content = ttk.Frame(root)
        self.content.pack(side="left", fill="both", expand=True)
        self._build_statusbar()
        self.select("dashboard")
        root.protocol("WM_DELETE_WINDOW", self.quit)

    def _build_sidebar(self):
        side = tk.Frame(self.root, bg=PANEL, width=230)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="🧰 MacToolbox", bg=PANEL, fg=TEXT,
                 font=base_font(17, "bold"), padx=16, pady=14).pack(anchor="w")
        tk.Label(side, text="监控 · 清理 · 维护 · 诊断", bg=PANEL, fg=MUTED,
                 font=base_font(11), padx=16).pack(anchor="w")
        tk.Frame(side, bg="#e2e5ea", height=1).pack(fill="x", pady=10)
        self._item_labels = {}
        for gname, gcolor, items in GROUPS:
            tk.Label(side, text=gname, bg=PANEL, fg=gcolor,
                     font=base_font(11, "bold"), padx=16).pack(anchor="w", pady=(8, 2))
            for vid, label, cls in items:
                lb = tk.Label(side, text="  " + label, bg=PANEL, fg=TEXT,
                              font=base_font(13), padx=18, pady=6, anchor="w", cursor="hand2")
                lb.pack(fill="x")
                lb.bind("<Button-1>", lambda e, v=vid: self.select(v))
                lb.bind("<Enter>", lambda e, l=lb: l.configure(bg="#eef2ff") if l != self._item_labels.get(self.current) else None)
                lb.bind("<Leave>", lambda e, l=lb: l.configure(bg=PANEL) if l != self._item_labels.get(self.current) else None)
                self._item_labels[vid] = lb
        tk.Frame(side, bg="#e2e5ea", height=1).pack(fill="x", pady=10, side="bottom")
        tk.Label(side, text="v1.0 · 本地运行 · 无遥测", bg=PANEL, fg=MUTED,
                 font=base_font(10), padx=16, pady=8).pack(side="bottom", anchor="w")

    def _build_statusbar(self):
        info = core.macos_info()
        bar = tk.Frame(self.root, bg="#e9ebef", height=28)
        bar.pack(side="bottom", fill="x")
        txt = "macOS %s (%s) · %s · 数据目录: %s" % (
            info.get("version", "?"), info.get("build", "?"),
            "Apple Silicon" if info.get("apple_silicon") else "Intel", core.DATA_DIR)
        tk.Label(bar, text=txt, bg="#e9ebef", fg=MUTED, font=base_font(11), padx=12).pack(side="left")
        tk.Label(bar, text="🟢 只读  🟠 修改系统  🔴 高风险需确认  🟣 sudo 只给命令",
                 bg="#e9ebef", fg=MUTED, font=base_font(11), padx=12).pack(side="right")

    def select(self, vid):
        if self.current == vid:
            return
        if self.current and self.current in self.views:
            old = self.views[self.current]
            old.on_hide()
            old.pack_forget()
            self._item_labels[self.current].configure(bg=PANEL, fg=TEXT)
        if vid not in self.views:
            cls = next(c for _, _, items in GROUPS for i, _, c in items if i == vid)
            self.views[vid] = cls(self.content, self)
        view = self.views[vid]
        view.pack(fill="both", expand=True)
        self.current = vid
        self._item_labels[vid].configure(bg="#e0e7ff", fg=ACCENT)
        view.on_show()

    def quit(self):
        for v in self.views.values():
            try:
                v.on_hide()
            except Exception:
                pass
        self.root.destroy()


# ---------------------------------------------------------------------------
def selftest():
    """无 GUI 验证全部采集器与管理操作定义。"""
    print("== MacToolbox selftest ==")
    results = {}
    checks = [
        ("macos_info", core.macos_info),
        ("cpu", core.cpu_sample),
        ("memory", core.mem_info),
        ("processes", lambda: {"count": len(core.processes()["rows"]),
                               "error": core.processes()["error"]}),
        ("disk_volumes", core.disk_volumes),
        ("disk_io", core.disk_io_sample),
        ("net_counters", core.net_counters),
        ("battery", core.battery_info),
        ("smart", core.smart_status),
        ("hardware", core.hardware_info),
        ("launchd_count", lambda: len(core.launchd_items())),
        ("login_items", core.login_items),
        ("network", core.network_info),
        ("security", core.security_status),
        ("tm_snapshots", lambda: len(core.tm_snapshots())),
        ("dns_lookup", lambda: core.dns_lookup("www.apple.com")),
    ]
    failed = 0
    for name, fn in checks:
        t0 = time.time()
        try:
            val = fn()
            results[name] = val
            print("[OK] %-16s %.1fs  %s" % (name, time.time() - t0,
                                            json.dumps(val, ensure_ascii=False, default=str)[:160]))
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("[FAIL] %-14s %s" % (name, e))
    print("maintenance ops: %d" % len(core.MAINTENANCE_OPS))
    print("vendor scan.py exists:", os.path.exists(os.path.join(core.VENDOR_DIR, "scan.py")))
    print("vendor clean.py exists:", os.path.exists(os.path.join(core.VENDOR_DIR, "clean.py")))
    print("== selftest done, failures=%d ==" % failed)
    return failed


def smoke():
    root = tk.Tk()
    app = App(root)
    # 构建全部视图以验证无构造错误
    for _, _, items in GROUPS:
        for vid, _, cls in items:
            if vid not in app.views:
                app.views[vid] = cls(app.content, app)
    print("SMOKE OK: %d views constructed" % len(app.views))
    root.after(1200, root.destroy)
    root.mainloop()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(1 if selftest() else 0)
    elif "--smoke" in sys.argv:
        smoke()
    else:
        main()