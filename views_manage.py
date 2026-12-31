# -*- coding: utf-8 -*-
"""C 组视图：启动项与后台服务、存储空间分析、垃圾清理、系统维护。
全部为「会修改系统」的操作：逐项确认、回收站优先、sudo 只给命令。"""
import os
import json
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import core
from widgets import (ViewBase, make_table, set_rows, confirm, show_command,
                     async_run, Console, base_font, RISK_META,
                     GREEN, ORANGE, RED, PURPLE, MUTED, PANEL, BG)


# ---------------------------------------------------------------------------
class StartupView(ViewBase):
    title = "启动项与后台服务"
    subtitle = "登录项 · LaunchAgents / Daemons · 停用优先于删除 · Apple 组件只读"
    badge = "medium"

    def build(self):
        self._items = []
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        self.refresh_btn = ttk.Button(bar, text="刷新", command=self.refresh)
        self.refresh_btn.pack(side="left")
        ttk.Button(bar, text="停用所选", command=lambda: self.toggle(False)).pack(side="left", padx=6)
        ttk.Button(bar, text="启用所选", command=lambda: self.toggle(True)).pack(side="left", padx=6)
        ttk.Button(bar, text="在 Finder 中显示", command=self.reveal).pack(side="left", padx=6)
        ttk.Button(bar, text="复制 sudo 命令", command=self.copy_sudo).pack(side="left", padx=6)
        self.login_var = tk.StringVar(value="登录项: 读取中…")
        ttk.Label(bar, textvariable=self.login_var, style="Muted.TLabel").pack(side="right")

        tf, self.tree = make_table(
            self.body,
            [("kind", "类型"), ("label", "Label"), ("program", "程序"),
             ("ral", "RunAtLoad"), ("loaded", "已加载"), ("pid", "PID"),
             ("scope", "范围"), ("protect", "保护")],
            [110, 260, 300, 85, 70, 65, 80, 90], height=18)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        ttk.Label(self.body, style="Muted.TLabel", wraplength=1000,
                  text="说明：停用 = launchctl bootout + disable（用户级可直接执行，可重新启用）；系统级服务只给出 sudo 命令。"
                       "com.apple.* 与系统组件标记为只读，禁止修改。删除 plist 文件请自行在 Finder 中移入废纸篓（先停用）。"
                  ).pack(anchor="w", pady=(6, 0))

    def on_show(self):
        self.refresh()

    def refresh(self):
        def work():
            return core.launchd_items(), core.login_items()

        def done(res):
            items, login = res
            self._items = items
            rows = []
            for it in items:
                rows.append((it["kind"], it["label"], it["program"],
                             "是" if it["run_at_load"] else "否",
                             "是" if it["loaded"] else "否", it["pid"],
                             "用户" if it["scope"] == "user" else "系统",
                             "🔒 只读" if it["protected"] else ""))
            set_rows(self.tree, rows,
                     tag_fn=lambda r: ("protected",) if r[7] else ())
            self.tree.tag_configure("protected", foreground=MUTED)
            if login["error"]:
                self.login_var.set("登录项: " + login["error"][:60] + "…")
            else:
                names = ", ".join(i["name"] for i in login["items"]) or "（无）"
                self.login_var.set("登录项(%d): %s" % (len(login["items"]), names[:70]))
        async_run(self, work, done, busy_btn=self.refresh_btn)

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("未选择", "请先选择一行。", parent=self)
            return None
        return self._items[int(sel[0])]

    def toggle(self, enable):
        it = self._selected()
        if not it:
            return
        if it["protected"]:
            messagebox.showinfo("只读保护", "Apple / 系统组件不允许修改。", parent=self)
            return
        action = "启用" if enable else "停用"
        if it["scope"] == "system":
            res = core.toggle_agent(it, enable)
            show_command(self, "%s系统服务" % action, res["command"], res["message"])
            return
        if not confirm(self, "%s用户服务" % action,
                       "%s %s？\n\n程序: %s\nplist: %s\n\n%s" % (
                           action, it["label"], it["program"], it["path"],
                           "停用后该服务不再随登录启动，可随时重新启用。" if not enable
                           else "启用后按 plist 配置加载（RunAtLoad/KeepAlive）。"),
                       risk="medium"):
            return

        def done(res):
            if res.get("ok"):
                messagebox.showinfo("完成", res.get("message", "已执行"), parent=self)
            else:
                messagebox.showwarning("未完全成功", res.get("message", "执行失败"), parent=self)
            self.refresh()
        async_run(self, lambda: core.toggle_agent(it, enable), done)

    def reveal(self):
        it = self._selected()
        if it:
            core.run(["open", "-R", it["path"]], timeout=10)

    def copy_sudo(self):
        it = self._selected()
        if not it:
            return
        label, path = it["label"], it["path"]
        if it["scope"] == "system":
            cmd = ("# 停用\nsudo launchctl bootout system/%s\n"
                   "# 启用\nsudo launchctl enable system/%s && sudo launchctl bootstrap system %s"
                   % (label, label, path))
        else:
            cmd = ("# 停用\nlaunchctl bootout gui/%d/%s && launchctl disable gui/%d/%s\n"
                   "# 启用\nlaunchctl enable gui/%d/%s && launchctl bootstrap gui/%d %s"
                   % (core.UID, label, core.UID, label, core.UID, label, core.UID, path))
        show_command(self, "服务管理命令", cmd, "可自行在终端执行；系统级需 sudo。")


# ---------------------------------------------------------------------------
class StorageView(ViewBase):
    title = "存储空间分析"
    subtitle = "目录体积地图 · 大文件搜索 · 移入废纸篓（可恢复）"
    badge = "medium"

    def build(self):
        self._cancel = False
        self._dir_rows = []
        self._large_rows = []
        nb = ttk.Notebook(self.body)
        nb.pack(fill="both", expand=True)
        self.dir_tab = ttk.Frame(nb, padding=10)
        self.large_tab = ttk.Frame(nb, padding=10)
        nb.add(self.dir_tab, text="目录分析")
        nb.add(self.large_tab, text="大文件搜索")
        self._build_dir()
        self._build_large()

    def _build_dir(self):
        bar = ttk.Frame(self.dir_tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="目录").pack(side="left")
        self.path_var = tk.StringVar(value=core.HOME)
        ttk.Entry(bar, textvariable=self.path_var, width=48).pack(side="left", padx=6)
        ttk.Button(bar, text="选择…", command=self.choose_dir).pack(side="left")
        self.analyze_btn = ttk.Button(bar, text="分析", command=self.analyze)
        self.analyze_btn.pack(side="left", padx=6)
        ttk.Button(bar, text="上级目录", command=self.go_up).pack(side="left")
        ttk.Button(bar, text="停止", command=self.stop).pack(side="left", padx=6)
        self.dir_progress = tk.StringVar(value="双击目录行可钻取")
        ttk.Label(bar, textvariable=self.dir_progress, style="Muted.TLabel").pack(side="right")

        tf, self.dir_tree = make_table(
            self.dir_tab, [("name", "名称"), ("size", "体积"), ("type", "类型"), ("path", "路径")],
            [280, 110, 70, 480], anchors={"size": "e"}, height=16)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        self.dir_tree.bind("<Double-1>", self.drill)
        btns = ttk.Frame(self.dir_tab)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="在 Finder 中打开", command=lambda: self.reveal("dir")).pack(side="left")
        ttk.Button(btns, text="移入废纸篓", command=lambda: self.trash("dir")).pack(side="left", padx=8)
        ttk.Label(btns, text="仅移入废纸篓，可恢复；不做永久删除", style="Muted.TLabel").pack(side="left", padx=10)

    def _build_large(self):
        bar = ttk.Frame(self.large_tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="最小体积").pack(side="left")
        self.min_mb = tk.IntVar(value=500)
        ttk.Spinbox(bar, from_=50, to=10000, increment=50, width=7,
                    textvariable=self.min_mb).pack(side="left", padx=6)
        ttk.Label(bar, text="MB").pack(side="left")
        self.large_btn = ttk.Button(bar, text="搜索主目录大文件", command=self.scan_large)
        self.large_btn.pack(side="left", padx=10)
        ttk.Button(bar, text="停止", command=self.stop).pack(side="left")
        self.large_progress = tk.StringVar(value="跳过 Library/缓存/依赖目录，避免误报")
        ttk.Label(bar, textvariable=self.large_progress, style="Muted.TLabel").pack(side="right")

        tf, self.large_tree = make_table(
            self.large_tab, [("path", "文件路径"), ("size", "体积"), ("mtime", "最后修改")],
            [640, 110, 120], anchors={"size": "e"}, height=16)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        btns = ttk.Frame(self.large_tab)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="在 Finder 中显示", command=lambda: self.reveal("large")).pack(side="left")
        ttk.Button(btns, text="移入废纸篓", command=lambda: self.trash("large")).pack(side="left", padx=8)

    def stop(self):
        self._cancel = True

    def choose_dir(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.path_var.get())
        if d:
            self.path_var.set(d)

    def go_up(self):
        self.path_var.set(os.path.dirname(self.path_var.get().rstrip(os.sep)) or "/")
        self.analyze()

    def drill(self, _event):
        sel = self.dir_tree.selection()
        if not sel:
            return
        row = self._dir_rows[int(sel[0])]
        if row["is_dir"]:
            self.path_var.set(row["path"])
            self.analyze()

    def analyze(self):
        path = self.path_var.get()
        self._cancel = False
        self.dir_progress.set("分析中…")

        def progress(i, n, name):
            try:
                self.after(0, lambda: self.dir_progress.set("分析中 %d/%d · %s" % (i, n, name[:30])))
            except tk.TclError:
                pass

        def work():
            return core.analyze_dir(path, progress=progress, cancelled=lambda: self._cancel)

        def done(res):
            if res["error"]:
                self.dir_progress.set("无法读取: %s" % res["error"])
                return
            self._dir_rows = res["rows"]
            total = sum(r["bytes"] for r in res["rows"])
            set_rows(self.dir_tree, [(r["name"], core.human(r["bytes"]),
                                      "目录" if r["is_dir"] else "文件", r["path"])
                                     for r in self._dir_rows])
            self.dir_progress.set("共 %s · %d 项%s" % (core.human(total), len(self._dir_rows),
                                                      "（已停止）" if self._cancel else ""))
        async_run(self, work, done, busy_btn=self.analyze_btn)

    def scan_large(self):
        self._cancel = False
        self.large_progress.set("搜索中…")

        def progress(n, dp):
            try:
                self.after(0, lambda: self.large_progress.set("已扫 %d 目录 · %s" % (n, dp[-40:])))
            except tk.TclError:
                pass

        def work():
            return core.find_large_files(min_mb=self.min_mb.get(), progress=progress,
                                         cancelled=lambda: self._cancel)

        def done(rows):
            self._large_rows = rows
            set_rows(self.large_tree, [(r["path"], core.human(r["bytes"]), r["mtime"]) for r in rows])
            self.large_progress.set("命中 %d 个%s" % (len(rows), "（已停止）" if self._cancel else ""))
        async_run(self, work, done, busy_btn=self.large_btn)

    def _sel_row(self, which):
        tree = self.dir_tree if which == "dir" else self.large_tree
        rows = self._dir_rows if which == "dir" else self._large_rows
        sel = tree.selection()
        if not sel:
            messagebox.showinfo("未选择", "请先选择一行。", parent=self)
            return None, None
        return rows[int(sel[0])], tree

    def reveal(self, which):
        row, _ = self._sel_row(which)
        if row:
            core.run(["open", "-R", row["path"]], timeout=10)

    def trash(self, which):
        row, tree = self._sel_row(which)
        if not row:
            return
        is_dir = row.get("is_dir", False)
        msg = "将 %s 移入废纸篓？\n\n%s\n体积: %s\n\n移入废纸篓后可恢复；清空废纸篓才会真正释放空间。" % (
            "目录" if is_dir else "文件", row["path"], core.human(row["bytes"]))
        if is_dir:
            msg += "\n\n注意：这是整个目录（含其中全部文件）。请确认不是工程源码或重要资料。"
        if not confirm(self, "移入废纸篓", msg, risk="medium"):
            return

        def done(res):
            ok, detail = res
            if ok:
                messagebox.showinfo("完成", detail, parent=self)
                if which == "dir":
                    self.analyze()
                else:
                    self.scan_large()
            else:
                messagebox.showwarning("失败", detail, parent=self)
        async_run(self, lambda: core.move_to_trash(row["path"]), done)


# ---------------------------------------------------------------------------
class ItemSelectDialog(tk.Toplevel):
    """逐项确认：列出类目内每个条目，默认全不选，用户逐条勾选。"""

    def __init__(self, parent, categories):
        super().__init__(parent)
        self.title("逐项确认 — 请勾选同意清理的条目")
        self.configure(bg=PANEL)
        self.result = None
        self.cats = categories
        self._paths = []
        body = ttk.Frame(self, style="Panel.TFrame", padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, style="Panel.TLabel", font=base_font(13, "bold"),
                  text="以下类目要求逐条确认（默认全不选）。点击行切换勾选：").pack(anchor="w")
        tf, self.tree = make_table(
            body, [("sel", "勾选"), ("cat", "类目"), ("path", "条目"),
                   ("size", "体积"), ("note", "说明")],
            [55, 130, 430, 90, 300], height=16)
        tf.pack(fill="both", expand=True, pady=(8, 0))
        self._checked = set()
        for c in categories:
            for it in c["items"]:
                note = it.get("note", "")
                if it.get("kind") == "command":
                    note = "⚠️ 命令式·不可恢复: docker " + " ".join(it.get("cmd", []))
                elif it.get("kind") == "manual":
                    note = "只给命令: " + it.get("manual", "")
                self._paths.append((c["id"], it["path"]))
                self.tree.insert("", "end", iid=str(len(self._paths) - 1),
                                 values=("", c["name"], it["path"],
                                         core.human(it.get("bytes", 0)), note))
        self.tree.bind("<Button-1>", self._click)
        btns = ttk.Frame(body, style="Panel.TFrame")
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="全选", command=lambda: self._all(True)).pack(side="left")
        ttk.Button(btns, text="全不选", command=lambda: self._all(False)).pack(side="left", padx=6)
        ttk.Button(btns, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(btns, text="确认勾选条目", style="Accent.TButton",
                   command=self._ok).pack(side="right", padx=8)
        self.transient(parent)
        self.grab_set()
        self.geometry("1020x620")

    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid in self._checked:
            self._checked.discard(iid)
        else:
            self._checked.add(iid)
        vals = list(self.tree.item(iid, "values"))
        vals[0] = "✓" if iid in self._checked else ""
        self.tree.item(iid, values=vals)

    def _all(self, on):
        for iid in self.tree.get_children():
            if on:
                self._checked.add(iid)
            else:
                self._checked.discard(iid)
            vals = list(self.tree.item(iid, "values"))
            vals[0] = "✓" if on else ""
            self.tree.item(iid, values=vals)

    def _ok(self):
        self.result = [self._paths[int(i)][1] for i in sorted(self._checked, key=int)]
        self.destroy()


class CleanView(ViewBase):
    title = "垃圾清理"
    subtitle = "扫描 → 勾选 → 预览 → 确认 → 移入废纸篓 · 全程可审计"
    badge = "high"

    def build(self):
        self._data = None
        self._selected = set()
        bar = ttk.Frame(self.body)
        bar.pack(fill="x")
        self.scan_btn = ttk.Button(bar, text="开始扫描（只读）", style="Accent.TButton",
                                   command=self.scan)
        self.scan_btn.pack(side="left")
        self.opt_system = tk.BooleanVar(value=False)
        self.opt_large = tk.BooleanVar(value=False)
        self.opt_nodocker = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="含系统级类目", variable=self.opt_system).pack(side="left", padx=8)
        ttk.Checkbutton(bar, text="含大文件扫描(慢)", variable=self.opt_large).pack(side="left", padx=4)
        ttk.Checkbutton(bar, text="跳过 Docker 探测", variable=self.opt_nodocker).pack(side="left", padx=4)
        self.status = tk.StringVar(value="尚未扫描")
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side="right")

        tf, self.tree = make_table(
            self.body, [("sel", "选择"), ("name", "类目"), ("size", "体积"),
                        ("count", "条目"), ("level", "级别"), ("desc", "说明")],
            [55, 210, 100, 60, 90, 520], anchors={"size": "e", "count": "e"}, height=13)
        tf.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<Button-1>", self._click)

        btns = ttk.Frame(self.body)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="预览所选（dry-run）", command=self.preview).pack(side="left")
        ttk.Button(btns, text="清理所选（移入废纸篓）", style="Danger.TButton",
                   command=self.apply).pack(side="left", padx=8)
        ttk.Button(btns, text="查看审计日志", command=self.show_log).pack(side="left", padx=8)
        ttk.Button(btns, text="复制系统级清理命令", command=self.copy_system_cmd).pack(side="left")
        self.console = Console(self.body, height=7)
        self.console.pack(fill="x", pady=(8, 0))

    def scan(self):
        self.status.set("扫描中（可能需 1-3 分钟）…")
        self.console.clear()
        opts = dict(include_system=self.opt_system.get(),
                    no_large=not self.opt_large.get(),
                    no_docker=self.opt_nodocker.get())

        def done(res):
            if res["error"]:
                self.status.set("扫描失败")
                self.console.append("❌ " + res["error"])
                return
            self._data = res["data"]
            self._selected = set()
            self._render()
            mac = self._data.get("macos", {})
            tm = self._data.get("time_machine", {})
            self.status.set("macOS %s · %s · TM自动备份:%s · 快照:%s" % (
                mac.get("version", "?"), "Apple Silicon" if mac.get("apple_silicon") else "Intel",
                {True: "开", False: "关", None: "未配置"}.get(tm.get("auto_backup"), "?"),
                tm.get("snapshot_count", "?")))
            self.console.append(res.get("summary", ""))
        async_run(self, lambda: core.cleaner_scan(**opts), done, busy_btn=self.scan_btn)

    def _render(self):
        self.tree.delete(*self.tree.get_children())
        if not self._data:
            return
        for i, c in enumerate(self._data["categories"]):
            level = {"safe": "安全", "caution": "谨慎", "system": "系统级"}.get(c["severity"], c["severity"])
            if c.get("per_item_confirm"):
                level += "·逐项"
            sel = "✓" if c["id"] in self._selected else ("🔒" if c["scope"] == "system" else "")
            self.tree.insert("", "end", iid=c["id"],
                             values=(sel, c["name"], core.human(c["total_bytes"]),
                                     c["item_count"], level, c["desc"][:80]))
        self.tree.tag_configure("sys", foreground=MUTED)

    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or not self._data:
            return
        cat = next((c for c in self._data["categories"] if c["id"] == iid), None)
        if not cat:
            return
        if cat["scope"] == "system":
            messagebox.showinfo("系统级类目", "系统级清理需 sudo，本应用不代跑。\n请用「复制系统级清理命令」在终端执行。",
                                parent=self)
            return
        if iid in self._selected:
            self._selected.discard(iid)
        else:
            self._selected.add(iid)
        vals = list(self.tree.item(iid, "values"))
        vals[0] = "✓" if iid in self._selected else ""
        self.tree.item(iid, values=vals)

    def _selected_cats(self):
        if not self._data:
            messagebox.showinfo("未扫描", "请先执行扫描。", parent=self)
            return None
        cats = [c for c in self._data["categories"]
                if c["id"] in self._selected and c["scope"] != "system"]
        if not cats:
            messagebox.showinfo("未选择", "请勾选至少一个用户级类目。", parent=self)
            return None
        return cats

    def preview(self):
        cats = self._selected_cats()
        if not cats:
            return
        self.console.clear()
        async_run(self, lambda: core.cleaner_preview([c["id"] for c in cats]),
                  lambda res: self.console.append(res[0]))

    def apply(self):
        cats = self._selected_cats()
        if not cats:
            return
        per_item = [c for c in cats if c.get("per_item_confirm")]
        normal = [c for c in cats if not c.get("per_item_confirm")]
        approved = []
        if per_item:
            dlg = ItemSelectDialog(self, per_item)
            self.wait_window(dlg)
            if dlg.result is None:
                return
            approved = dlg.result
            # 只保留有条目被批准的逐项类目
            per_item = [c for c in per_item
                        if any(it["path"] in approved for it in c["items"])]
        final = normal + per_item
        if not final:
            messagebox.showinfo("无确认条目", "逐项确认类目没有勾选任何条目，未执行清理。", parent=self)
            return
        total = sum(c["total_bytes"] for c in final)
        lines = []
        has_cmd = False
        for c in final:
            tag = " [逐项确认]" if c.get("per_item_confirm") else ""
            lines.append("• %s — %s，%d 项%s" % (c["name"], core.human(c["total_bytes"]),
                                                c["item_count"], tag))
            for it in c["items"]:
                if it.get("kind") == "command" and it["path"] in approved:
                    has_cmd = True
                    lines.append("    ⚠️ 不可恢复命令: docker %s" % " ".join(it.get("cmd", [])))
                if it.get("kind") == "manual":
                    lines.append("    ℹ️ 只给命令不代跑: %s" % it.get("manual", ""))
        detail = "\n".join(lines)
        if has_cmd:
            ok = confirm(self, "确认清理（含不可恢复操作）",
                         "文件类条目将移入废纸篓（可恢复）。\n但勾选的 Docker 命令式条目为永久操作，不经废纸篓、不可恢复！\n\n合计约 %s。" % core.human(total),
                         risk="high", detail=detail, confirm_text="确认清理")
        else:
            ok = confirm(self, "确认清理",
                         "将清理 %d 个类目（约 %s），文件移入废纸篓（可恢复）。\n建议先点「预览所选」核对清单。" % (len(final), core.human(total)),
                         risk="medium", detail=detail)
        if not ok:
            return
        self.console.clear()
        self.status.set("清理执行中…")
        ids = [c["id"] for c in final]

        def done(res):
            self.console.append(res["output"])
            log = res.get("log") or {}
            actions = log.get("actions", [])
            ok_n = sum(1 for a in actions if a.get("result") == "ok")
            fail_n = sum(1 for a in actions if a.get("result") == "fail")
            skip_n = sum(1 for a in actions if a.get("result") == "skipped")
            manual_n = sum(1 for a in actions if a.get("result") == "manual")
            freed = sum(a.get("bytes", 0) for a in actions if a.get("result") == "ok")
            self.status.set("完成")
            summary = ("成功 %d 项（约 %s）· 失败 %d · 跳过 %d · 需手动 %d\n"
                       "文件已移入废纸篓（可恢复）；清空废纸篓才真正释放空间。\n审计日志: %s"
                       % (ok_n, core.human(freed), fail_n, skip_n, manual_n, res["log_path"]))
            self.console.append(summary)
            messagebox.showinfo("清理完成", summary, parent=self)
            self.scan()
        async_run(self, lambda: core.cleaner_apply(ids, approved or None), done)

    def show_log(self):
        p = os.path.join(core.DATA_DIR, "cleanup_log.json")
        if not os.path.exists(p):
            messagebox.showinfo("无日志", "还没有清理记录。", parent=self)
            return
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.console.clear()
            self.console.append("清理时间: %s · 模式: %s" % (data.get("cleaned_at"), data.get("mode")))
            for a in data.get("actions", []):
                self.console.append("[%s] %s (%s) → %s" % (
                    a.get("result"), a.get("path"), core.human(a.get("bytes", 0)),
                    str(a.get("detail", ""))[:100]))
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("读取失败", str(e), parent=self)

    def copy_system_cmd(self):
        sys_cats = []
        if self._data:
            sys_cats = [c["id"] for c in self._data["categories"] if c["scope"] == "system"]
        if not sys_cats:
            messagebox.showinfo("无系统级类目", "扫描时勾选「含系统级类目」后才会出现。", parent=self)
            return
        show_command(self, "系统级清理命令（需 sudo）",
                     core.cleaner_system_command(sys_cats),
                     "系统级类目需管理员权限，本应用不代跑。请在终端执行；文件移入 /.Trashes/<uid>（可恢复）。")


# ---------------------------------------------------------------------------
class MaintenanceView(ViewBase):
    title = "系统维护"
    subtitle = "保守维护 · 需 sudo 的操作只给命令 · 高风险双重确认"
    badge = "high"

    def build(self):
        self._op = None
        left = ttk.Frame(self.body)
        left.pack(side="left", fill="both", expand=True)
        tf, self.tree = make_table(
            left, [("name", "操作"), ("risk", "级别"), ("kind", "执行方式")],
            [250, 100, 130], height=14)
        tf.pack(fill="both", expand=True)
        for i, op in enumerate(core.MAINTENANCE_OPS):
            label, _ = RISK_META.get(op["risk"], ("", ""))
            kind = "只给命令" if op["risk"] == "sudo" else ("只读" if op["risk"] == "readonly" else "应用内执行")
            self.tree.insert("", "end", iid=str(i), values=(op["name"], label, kind))
        self.tree.bind("<<TreeviewSelect>>", self._select)

        right = ttk.Frame(self.body)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self.desc = tk.StringVar(value="← 选择一个操作查看说明")
        ttk.Label(right, textvariable=self.desc, wraplength=430, style="H2.TLabel").pack(anchor="w")
        self.detail = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.detail, wraplength=430,
                  style="Muted.TLabel", justify="left").pack(anchor="w", pady=(6, 0))
        self.cmd_var = tk.StringVar(value="")
        self.cmd_box = ttk.Label(right, textvariable=self.cmd_var, wraplength=430,
                                 font=("SF Mono", 11), foreground=PURPLE, justify="left")
        self.cmd_box.pack(anchor="w", pady=(8, 0))
        btns = ttk.Frame(right)
        btns.pack(anchor="w", pady=(10, 0))
        self.exec_btn = ttk.Button(btns, text="执行", command=self.execute)
        self.exec_btn.pack(side="left")
        self.copy_btn = ttk.Button(btns, text="复制命令", command=self.copy_cmd)
        self.copy_btn.pack(side="left", padx=8)
        self.console = Console(right, height=9)
        self.console.pack(fill="both", expand=True, pady=(10, 0))

        tm = ttk.LabelFrame(right, text="Time Machine 本地快照", padding=8)
        tm.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(tm)
        row.pack(fill="x")
        ttk.Button(row, text="刷新快照列表", command=self.refresh_tm).pack(side="left")
        ttk.Button(row, text="复制所选快照删除命令", command=self.copy_tm_cmd).pack(side="left", padx=8)
        self.tm_var = tk.StringVar(value="")
        ttk.Label(row, textvariable=self.tm_var, style="Muted.TLabel").pack(side="left", padx=8)
        self.tm_list = tk.Listbox(tm, height=4, font=("SF Mono", 11))
        self.tm_list.pack(fill="x", pady=(6, 0))
        self._snaps = []

    def _select(self, _event):
        sel = self.tree.selection()
        if not sel:
            return
        self._op = core.MAINTENANCE_OPS[int(sel[0])]
        op = self._op
        self.desc.set(op["name"])
        self.detail.set(op["desc"])
        if op["risk"] == "sudo":
            self.cmd_var.set("命令（请在终端执行）：\n" + op["command"])
            self.exec_btn.configure(state="disabled")
            self.copy_btn.configure(state="normal")
        else:
            self.cmd_var.set("")
            self.exec_btn.configure(state="normal")
            self.copy_btn.configure(state="disabled")

    def copy_cmd(self):
        if self._op and self._op.get("command"):
            self.clipboard_clear()
            self.clipboard_append(self._op["command"])
            self.console.append("已复制命令到剪贴板。")

    def execute(self):
        op = self._op
        if not op or op["risk"] == "sudo":
            return
        if op["risk"] == "high":
            if not confirm(self, op["name"], op["desc"] + "\n\n此操作不可恢复！",
                           risk="high", detail="操作: %s\n影响: 废纸篓内全部文件永久删除\n可恢复性: 不可恢复" % op["name"],
                           confirm_text="继续"):
                return
            if not messagebox.askyesno("二次确认", "最后确认：真的要永久清空废纸篓吗？",
                                       icon="warning", parent=self):
                return
        elif op["risk"] in ("low", "medium"):
            if not confirm(self, op["name"], op["desc"] + "\n\n确认执行？", risk="low"):
                return
        self.console.append("→ 执行: %s" % op["name"])
        self.exec_btn.configure(state="disabled")

        def done(res):
            self.exec_btn.configure(state="normal")
            self.console.append(res["output"])
            self.console.append("结果: %s\n" % ("成功" if res["ok"] else "失败/有告警"))
        async_run(self, lambda: core.run_maintenance(op), done)

    def refresh_tm(self):
        def done(snaps):
            self._snaps = snaps
            self.tm_list.delete(0, "end")
            for s in snaps:
                self.tm_list.insert("end", s["name"])
            self.tm_var.set("%d 个快照（删除需 sudo+FDA，只给命令）" % len(snaps))
        async_run(self, core.tm_snapshots, done)

    def copy_tm_cmd(self):
        sel = self.tm_list.curselection()
        if not sel or not self._snaps:
            messagebox.showinfo("未选择", "请先刷新并选择一个快照。", parent=self)
            return
        s = self._snaps[sel[0]]
        show_command(self, "删除本地快照", s["delete_cmd"],
                     "⚠️ 删除快照即失去对应恢复点。需 sudo + 完全磁盘访问（授权给实际执行命令的 App）。本应用永不代跑。")