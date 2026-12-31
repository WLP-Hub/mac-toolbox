# -*- coding: utf-8 -*-
"""MacToolbox UI 组件：主题、曲线图、统计卡片、表格、风险确认、异步助手。"""
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

# ---- 主题（浅色，固定语义色） ----
BG = "#f4f5f7"
PANEL = "#ffffff"
TEXT = "#1f2937"
MUTED = "#6b7280"
BORDER = "#e2e5ea"
ACCENT = "#2563eb"
GREEN = "#16a34a"
ORANGE = "#d97706"
RED = "#dc2626"
PURPLE = "#7c3aed"

RISK_META = {
    "readonly": ("只读", GREEN),
    "safe": ("安全", GREEN),
    "low": ("低风险", ORANGE),
    "medium": ("中风险", ORANGE),
    "caution": ("谨慎", ORANGE),
    "high": ("高风险", RED),
    "sudo": ("需 sudo", PURPLE),
    "system": ("系统级", PURPLE),
}


def base_font(size=13, weight="normal"):
    return ("SF Pro Text", size, weight)


def setup_style(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(".", background=BG, foreground=TEXT, font=base_font())
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Panel.TLabel", background=PANEL)
    style.configure("Muted.TLabel", foreground=MUTED, background=BG)
    style.configure("PanelMuted.TLabel", foreground=MUTED, background=PANEL)
    style.configure("H1.TLabel", font=base_font(19, "bold"), background=BG)
    style.configure("H2.TLabel", font=base_font(15, "bold"), background=BG)
    style.configure("Card.TLabel", background=PANEL)
    style.configure("CardTitle.TLabel", background=PANEL, foreground=MUTED, font=base_font(12))
    style.configure("CardValue.TLabel", background=PANEL, font=base_font(24, "bold"))
    style.configure("CardSub.TLabel", background=PANEL, foreground=MUTED, font=base_font(11))
    style.configure("TButton", padding=(10, 5))
    style.configure("Accent.TButton", foreground="#ffffff", background=ACCENT)
    style.map("Accent.TButton", background=[("active", "#1d4ed8")])
    style.configure("Danger.TButton", foreground="#ffffff", background=RED)
    style.map("Danger.TButton", background=[("active", "#b91c1c")])
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                    foreground=TEXT, rowheight=26, font=base_font(12))
    style.configure("Treeview.Heading", font=base_font(12, "bold"), background=BG)
    style.configure("TNotebook", background=BG)
    style.configure("TNotebook.Tab", padding=(12, 6))
    style.configure("TLabelframe", background=BG)
    style.configure("TLabelframe.Label", background=BG, font=base_font(13, "bold"))
    style.configure("TCheckbutton", background=BG)
    style.configure("TRadiobutton", background=BG)
    style.configure("Horizontal.TProgressbar", background=ACCENT)
    return style


# ---------------------------------------------------------------------------
class Sparkline(tk.Canvas):
    """迷你历史曲线。push(value) 追加采样点。"""

    def __init__(self, parent, color=ACCENT, width=220, height=48, max_points=60,
                 fmt=None, **kw):
        super().__init__(parent, width=width, height=height, bg=PANEL,
                         highlightthickness=0, **kw)
        self.color = color
        self.w, self.h = width, height
        self.max_points = max_points
        self.values = []
        self.fmt = fmt or (lambda v: "%.1f" % v)

    def push(self, value):
        if value is None:
            return
        self.values.append(float(value))
        if len(self.values) > self.max_points:
            self.values = self.values[-self.max_points:]
        self.redraw()

    def redraw(self):
        self.delete("all")
        vals = self.values
        if not vals:
            return
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-6:
            hi = lo + 1.0
        pad = 4
        n = len(vals)
        pts = []
        for i, v in enumerate(vals):
            x = pad + (self.w - 2 * pad) * (i / max(1, self.max_points - 1))
            y = self.h - pad - (self.h - 2 * pad) * ((v - lo) / (hi - lo))
            pts.append((x, y))
        # 填充
        poly = pts + [(pts[-1][0], self.h - pad), (pts[0][0], self.h - pad)]
        self.create_polygon([c for p in poly for c in p], fill=self.color,
                            stipple="gray25", outline="")
        if len(pts) >= 2:
            self.create_line([c for p in pts for c in p], fill=self.color, width=2, smooth=True)
        else:
            x, y = pts[0]
            self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=self.color, outline="")
        self.create_text(self.w - 6, 10, anchor="ne", text=self.fmt(vals[-1]),
                         fill=self.color, font=base_font(11, "bold"))


class StatCard(ttk.Frame):
    """统计卡片：标题 + 大数值 + 副标题 + 可选曲线。"""

    def __init__(self, parent, title, color=ACCENT, with_chart=True, chart_fmt=None):
        super().__init__(parent, style="Panel.TFrame", padding=12)
        self.configure(borderwidth=1, relief="solid")
        ttk.Label(self, text=title, style="CardTitle.TLabel").pack(anchor="w")
        self.value_var = tk.StringVar(value="--")
        ttk.Label(self, textvariable=self.value_var, style="CardValue.TLabel",
                  foreground=color).pack(anchor="w")
        self.sub_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.sub_var, style="CardSub.TLabel").pack(anchor="w")
        self.chart = None
        if with_chart:
            self.chart = Sparkline(self, color=color, width=216, height=44, fmt=chart_fmt)
            self.chart.pack(anchor="w", pady=(6, 0))

    def set(self, value, sub=None, chart_value=None):
        self.value_var.set(value)
        if sub is not None:
            self.sub_var.set(sub)
        if self.chart is not None and chart_value is not None:
            self.chart.push(chart_value)


# ---------------------------------------------------------------------------
def make_table(parent, columns, widths, anchors=None, height=12):
    """columns: [(id,标题)]；返回 (frame, tree)。"""
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings",
                        height=height, selectmode="extended")
    anchors = anchors or {}
    for (cid, title), w in zip(columns, widths):
        tree.heading(cid, text=title)
        tree.column(cid, width=w, anchor=anchors.get(cid, "w"), stretch=True)
    vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    hsb = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vsb.grid(row=0, column=1, sticky="ns")
    hsb.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return frame, tree


def set_rows(tree, rows, tag_fn=None):
    tree.delete(*tree.get_children())
    for i, row in enumerate(rows):
        tags = tag_fn(row) if tag_fn else ()
        tree.insert("", "end", iid=str(i), values=row, tags=tags)


def sort_by_column(tree, col, reverse_holder):
    """点击表头排序（数值列自动识别）。"""
    items = [(tree.set(k, col), k) for k in tree.get_children("")]
    def conv(v):
        try:
            return (0, float(str(v).replace("%", "").replace(",", "").split()[0]))
        except (ValueError, IndexError):
            return (1, str(v))
    rev = reverse_holder.get(col, False)
    items.sort(key=lambda t: conv(t[0]), reverse=rev)
    for i, (_, k) in enumerate(items):
        tree.move(k, "", i)
    reverse_holder[col] = not rev


# ---------------------------------------------------------------------------
class RiskDialog(tk.Toplevel):
    """高风险确认：红色警示 + 明细 + 必须勾选知晓才能执行。"""

    def __init__(self, parent, title, message, detail="", confirm_text="确认执行"):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=PANEL)
        self.result = False
        self.resizable(False, False)
        banner = tk.Frame(self, bg=RED)
        banner.pack(fill="x")
        tk.Label(banner, text="⚠️ 高风险操作 · 请仔细阅读", bg=RED, fg="#ffffff",
                 font=base_font(14, "bold"), padx=14, pady=10).pack(anchor="w")
        body = ttk.Frame(self, style="Panel.TFrame", padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=message, style="Panel.TLabel", wraplength=520,
                  font=base_font(13, "bold")).pack(anchor="w")
        if detail:
            box = scrolledtext.ScrolledText(body, width=64, height=10,
                                            font=base_font(11), bg="#fafafa",
                                            relief="solid", borderwidth=1)
            box.pack(fill="both", expand=True, pady=(10, 0))
            box.insert("1.0", detail)
            box.configure(state="disabled")
        self.known = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="我已知晓上述风险，仍要执行", variable=self.known,
                        command=self._toggle).pack(anchor="w", pady=(12, 0))
        btns = ttk.Frame(body, style="Panel.TFrame")
        btns.pack(fill="x", pady=(14, 0))
        self.ok_btn = ttk.Button(btns, text=confirm_text, style="Danger.TButton",
                                 command=self._ok, state="disabled")
        self.ok_btn.pack(side="right")
        ttk.Button(btns, text="取消", command=self._cancel).pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.transient(parent)
        self.grab_set()
        self.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 3)
        self.geometry("+%d+%d" % (x, y))

    def _toggle(self):
        self.ok_btn.configure(state="normal" if self.known.get() else "disabled")

    def _ok(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()


def confirm(parent, title, message, risk="low", detail="", confirm_text="确认执行"):
    """统一确认入口。low/medium 用标准对话框；high 用红色勾选对话框。"""
    if risk == "high":
        dlg = RiskDialog(parent, title, message, detail, confirm_text)
        parent.wait_window(dlg)
        return dlg.result
    icon = messagebox.WARNING if risk in ("medium", "caution") else messagebox.QUESTION
    return messagebox.askyesno(title, message, icon=icon, parent=parent)


def show_command(parent, title, command, note=""):
    """展示需用户自行执行的命令（可复制）。"""
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.configure(bg=PANEL)
    dlg.resizable(False, False)
    body = ttk.Frame(dlg, style="Panel.TFrame", padding=16)
    body.pack(fill="both", expand=True)
    if note:
        ttk.Label(body, text=note, style="Panel.TLabel", wraplength=560).pack(anchor="w")
    txt = tk.Text(body, width=72, height=4, font=("SF Mono", 12), bg="#0f172a",
                  fg="#e2e8f0", insertbackground="#e2e8f0", relief="flat", padx=10, pady=8)
    txt.pack(fill="x", pady=(10, 0))
    txt.insert("1.0", command)
    txt.configure(state="disabled")
    btns = ttk.Frame(body, style="Panel.TFrame")
    btns.pack(fill="x", pady=(12, 0))

    def copy():
        dlg.clipboard_clear()
        dlg.clipboard_append(command)
        copy_btn.configure(text="已复制 ✓")

    copy_btn = ttk.Button(btns, text="复制命令", style="Accent.TButton", command=copy)
    copy_btn.pack(side="right")
    ttk.Button(btns, text="关闭", command=dlg.destroy).pack(side="right", padx=8)
    dlg.transient(parent)
    dlg.grab_set()


# ---------------------------------------------------------------------------
def async_run(widget, fn, on_done, busy_btn=None, on_error=None):
    """后台线程执行 fn，结果回投 UI 线程。按钮防重入。"""
    if busy_btn is not None:
        busy_btn.configure(state="disabled")

    def worker():
        try:
            result = fn()
            err = None
        except Exception as e:  # noqa: BLE001
            result, err = None, e

        def finish():
            if busy_btn is not None:
                try:
                    busy_btn.configure(state="normal")
                except tk.TclError:
                    return
            if err is not None:
                if on_error:
                    try:
                        on_error(err)
                    except tk.TclError:
                        pass
                else:
                    messagebox.showerror("执行出错", str(err))
                return
            try:
                on_done(result)
            except tk.TclError:
                pass  # 窗口已销毁

        try:
            widget.after(0, finish)
        except tk.TclError:
            pass

    threading.Thread(target=worker, daemon=True).start()


class Console(ttk.Frame):
    """只读输出控制台。"""

    def __init__(self, parent, height=8):
        super().__init__(parent)
        self.text = scrolledtext.ScrolledText(self, height=height, font=("SF Mono", 11),
                                              bg="#0f172a", fg="#d7e0ea", relief="flat",
                                              insertbackground="#d7e0ea", state="disabled")
        self.text.pack(fill="both", expand=True)

    def append(self, s):
        self.text.configure(state="normal")
        self.text.insert("end", s + "\n")
        self.text.see("end")
        self.text.configure(state="disabled")

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")


class ViewBase(ttk.Frame):
    """视图基类：标题栏 + 内容区 + 生命周期钩子。"""

    title = ""
    subtitle = ""
    badge = "readonly"

    def __init__(self, parent, app):
        super().__init__(parent, style="TFrame", padding=16)
        self.app = app
        self._timers = []
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text=self.title, style="H1.TLabel").pack(side="left")
        label, color = RISK_META.get(self.badge, ("", MUTED))
        if label:
            tk.Label(head, text=" %s " % label, bg=color, fg="#ffffff",
                     font=base_font(11, "bold"), padx=6, pady=2).pack(side="left", padx=10)
        if self.subtitle:
            ttk.Label(head, text=self.subtitle, style="Muted.TLabel").pack(side="left", padx=6)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True, pady=(12, 0))
        self.build()

    def build(self):
        pass

    def on_show(self):
        pass

    def on_hide(self):
        self.cancel_timers()

    def add_timer(self, ms, fn):
        tid = self.after(ms, fn)
        self._timers.append(tid)
        return tid

    def cancel_timers(self):
        for tid in self._timers:
            try:
                self.after_cancel(tid)
            except tk.TclError:
                pass
        self._timers = []

    def destroy(self):
        self.cancel_timers()
        super().destroy()