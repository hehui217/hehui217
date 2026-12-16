# -*- coding: utf-8 -*-
"""
智慧环境感知与安全预警系统 · 上位机监控大屏（含 AI 美少女助手「小毛」）
依赖：Python 3 + pyserial（tkinter 为标准库）
可选：AI 助手根目录下的 AI 模块（缺失时「AI 助手」页只显示提示，不影响监控功能）

用法：
  模式选“串口” → 选 COM 口 → 连接（USB 直连）
  模式选“WiFi TCP” → 填模块地址（默认 192.168.1.1:2001）→ 连接
  注意：WiFi 模式需先把电脑连到模块热点（Makerobo，密码 12345678）

AI 助手页：
  点麦克风 → 说话 → 停顿约 1 秒自动结束 → 识别结果填进输入框 → 可手改 → 发送
  小毛会带着最新传感器数据回答，并用离线中文女声念出来。
"""

import json
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

import serial
import serial.tools.list_ports

# ---------------- 配色 ----------------
# 极简：中性石墨打底，强调色只有一个，且只用在"选中 / 主操作 / 焦点"上。
# 层级靠明度差和留白，不靠装饰件；语义色只出现在状态和告警上。
BG = "#0a0b0d"          # 页面底
CARD = "#121316"        # 卡片底（比页面亮一档 = 抬升感）
CARD2 = "#18191d"       # 内层（输入框 / 日志 / 气泡）
FG = "#ededf0"          # 主文字
DIM = "#9a9ca4"         # 次要文字
MUTE = "#5e6068"        # 三级文字（单位 / 坐标轴 / 标签）
ACCENT = "#5b9dff"      # 唯一强调色
GREEN = "#4ade80"
YELLOW = "#fbbf24"
ORANGE = "#fb923c"
RED = "#f87171"
PINK = "#f472b6"        # 小毛品牌色

# 派生色（美化 token：换主题只改这一段）
BORDER = "#22242a"        # 发丝线描边
BORDER_HI = "#34373f"     # 悬停 / 焦点描边
CHIP = "#16171b"          # 状态芯片底
BUBBLE_AI = "#17181c"     # 小毛气泡底
BUBBLE_USER = "#1b2130"   # 用户气泡底
BANNER_RED1 = "#2a1418"   # 告警横幅脉冲暗相
BANNER_RED2 = "#35181d"   # 告警横幅脉冲亮相
BANNER_WARN = "#2a2413"   # 提醒横幅底
GOOD_BG = "#12261c"       # 恢复提示底
GRID = "#1b1d22"          # 图表网格线
FRAME_BORDER = "#4b4f5a"  # 窗口外框（Windows 11 边框着色）

LEVEL_TEXT = ["正常", "注意", "警告", "危险"]
LEVEL_COLOR = [GREEN, YELLOW, ORANGE, RED]

FONT = "Microsoft YaHei"
FONT_NUM = "Bahnschrift"  # 数字：窄体无衬线，读数刷新时不跳位


def _dim(color, k=0.45):
    """把主题色按比例压暗，用来画描边/光晕（tkinter 没有透明度通道）。"""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (int(r * k), int(g * k), int(b * k))


def _asset(name):
    """资源路径：源码态取脚本同级 assets/，打包态取 PyInstaller 解包目录。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def _rgb(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return r | (g << 8) | (b << 16)          # COLORREF


def _apply_chrome(win):
    """窗口图标 + 外框/标题栏着色；系统不支持时静默退回默认外观。"""
    path = _asset("xiaomao.ico")
    if os.path.exists(path):
        try:
            win.iconbitmap(path)
        except tk.TclError:
            pass
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetAncestor.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        # winfo_id() 是客户区窗口，标题栏和外框画在它的根窗口上
        hwnd = ctypes.c_void_p(u.GetAncestor(wintypes.HWND(win.winfo_id()), 2))  # GA_ROOT
        for code, color in ((20, 1), (35, _rgb(CARD)), (34, _rgb(FRAME_BORDER))):
            v = ctypes.c_uint32(color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, ctypes.c_uint32(code), ctypes.byref(v), ctypes.c_uint32(4))
    except Exception:
        pass

# AI 助手模块所在目录（ASCII 路径，Piper/whisper 需要）
AI_HOME = os.environ.get("AI_ASSISTANT_HOME", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# app 包所在目录（Agent 化 AI 内核：Router/Workers/Verifier/ToolRegistry/DemoRunner）
APP_HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_ai_module():
    """尽力加载 AI 助手；失败时返回 (None, 原因)。"""
    try:
        if AI_HOME not in sys.path:
            sys.path.insert(0, AI_HOME)
        if APP_HOME not in sys.path:
            sys.path.append(APP_HOME)
        import ai_assistant  # noqa: F401
        return ai_assistant, ""
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


class Dashboard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("智慧环境感知与安全预警系统 · 监控大屏")
        self.geometry("1180x760")
        self.configure(bg=BG)
        self.minsize(1040, 690)
        _apply_chrome(self)

        self.ser = None
        self.sock = None
        self.thread = None
        self.running = False
        self.q = queue.Queue()
        self.temp_hist = []
        self.humi_hist = []
        self.last_rx = 0.0
        self.last_data = {}

        # ---- AI 助手状态 ----
        self.ai = None
        self._ai_error = ""
        self._ai_busy = False
        self.ai_sm = "IDLE"          # 状态机：IDLE/LISTENING/THINKING/SPEAKING/DEGRADED
        self._sm_prev = "IDLE"
        self._mic_busy = False
        self._ai_status_t = 0.0
        self._init_ai()

        self._build_ui()
        self.after(100, self._tick)

    # ---------------- AI 助手初始化 ----------------
    def _init_ai(self):
        mod, err = _load_ai_module()
        if not mod:
            self._ai_error = err
            return
        try:
            self.ai = mod.AIAssistant(log=self._ai_file_log)
            # 阶段4.6：由上位机规则判断后下发串口命令，模型不直接裸发
            try:
                self.ai.set_actuator(self._ai_actuator, probe=self._ai_actuator_ready)
            except Exception:
                pass
            # 主动告警文本上屏：AI 在数据线程回调，这里只负责转投主线程
            try:
                self.ai.alarm_notifier = self._on_alarm_text
            except Exception:
                pass
            # 语音唤醒事件（状态/唤醒/识别/回答/错误）：回调只转投主线程
            try:
                self.ai.wake_notifier = self._on_wake_event
            except Exception:
                pass
            self.ai.warmup()
            # Agent 化内核：文本问答走 Router→Worker→Verifier→ToolRegistry
            try:
                from app.ai.service import AIService
                self.ai_service = AIService(self.ai)
                self.ai.router_hook = self.ai_service.route_mode  # 语音分流统一走 Router
            except Exception as _e:
                self.ai_service = None
                self._ai_file_log(f"AIService 装配失败，回退旧 ask：{_e}")
        except Exception as e:
            self._ai_error = f"{type(e).__name__}: {e}"
            self.ai = None

    def _ai_file_log(self, msg):
        """把 AI 模块的日志也写进事件日志（限流由模块自己控制）。"""
        # 由 tick 统一刷新，这里只记录最近一条，避免刷屏
        self._ai_last_log = msg

    def _ai_actuator(self, cmd):
        """把规则判定后的命令写到 Arduino（仅在串口已连接时）。"""
        if not self.ser or not getattr(self.ser, "is_open", False):
            return False
        try:
            self.ser.write((cmd + "\n").encode("ascii", "ignore"))
            self._log(f"下发命令 {cmd}")
            return True
        except Exception as e:
            self._log(f"下发命令失败 {cmd}: {e}")
            return False

    def _ai_actuator_ready(self):
        return bool(self.ser and getattr(self.ser, "is_open", False))

    # ---------------- UI ----------------
    def _build_ui(self):
        self._arrows = {}       # 卡片趋势箭头（_card 注册，_handle_line 更新）
        self._prev_vals = {}    # 上一帧数值，用于算箭头方向
        self._cards_stale = False
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=18, pady=(14, 6))

        tk.Label(top, text="智慧环境感知与安全预警系统", bg=BG, fg=FG,
                 font=(FONT, 18, "bold")).pack(side="left")
        tk.Label(top, text="Multi-Sensor Monitor", bg=BG, fg=MUTE,
                 font=(FONT, 11)).pack(side="left", padx=(12, 0), pady=(5, 0))
        tk.Label(top, text="AI灵魂版 v7", bg=BG, fg=MUTE,
                 font=(FONT, 10)).pack(side="right")

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Dark.TNotebook", background=BG, borderwidth=0,
                        bordercolor=BG, lightcolor=BG, darkcolor=BG,
                        tabmargins=(0, 6, 0, 0))
        style.configure("Dark.TNotebook.Tab", background=BG, foreground=MUTE,
                        padding=(14, 6), font=(FONT, 11), borderwidth=0,
                        bordercolor=BG, lightcolor=BG, darkcolor=BG)
        style.map("Dark.TNotebook.Tab",
                  background=[("selected", BG), ("active", BG)],
                  foreground=[("selected", FG), ("active", DIM)],
                  bordercolor=[("selected", BG), ("active", BG)],
                  lightcolor=[("selected", BG), ("active", BG)],
                  darkcolor=[("selected", BG), ("active", BG)])
        style.configure("Dark.TCombobox", fieldbackground=CARD2, background=CARD2,
                        foreground=FG, arrowcolor=ACCENT, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, padding=(6, 3))
        style.map("Dark.TCombobox", fieldbackground=[("readonly", CARD2)],
                  foreground=[("readonly", FG)], arrowcolor=[("readonly", ACCENT)],
                  selectbackground=[("readonly", CARD2)],
                  selectforeground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", CARD2)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#0b1220")

        self.nb = ttk.Notebook(self, style="Dark.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        self.tab_monitor = tk.Frame(self.nb, bg=BG)
        self.tab_ai = tk.Frame(self.nb, bg=BG)
        self.nb.add(self.tab_monitor, text="  监控大屏  ")
        self.nb.add(self.tab_ai, text="  AI 助手 小毛  ")

        self._build_monitor_tab(self.tab_monitor)
        self._build_ai_tab(self.tab_ai)

    # ---------- 监控页（原有功能） ----------
    def _build_monitor_tab(self, parent):
        bar = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                       highlightthickness=1)
        bar.pack(fill="x", pady=(8, 6))

        tk.Label(bar, text="模式", bg=CARD, fg=DIM, font=(FONT, 11)).pack(side="left", padx=(12, 6), pady=8)
        self.mode_var = tk.StringVar(value="串口")
        self.mode_box = ttk.Combobox(bar, textvariable=self.mode_var, width=9,
                                     state="readonly", values=["串口", "WiFi TCP"],
                                     style="Dark.TCombobox")
        self.mode_box.pack(side="left")
        self.mode_box.bind("<<ComboboxSelected>>", lambda e: self._on_mode())

        tk.Label(bar, text="串口", bg=CARD, fg=DIM, font=(FONT, 11)).pack(side="left", padx=(12, 6), pady=8)
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(bar, textvariable=self.port_var, width=10,
                                     state="readonly", style="Dark.TCombobox")
        self.port_box.pack(side="left")
        self._refresh_ports()

        tk.Label(bar, text="WiFi", bg=CARD, fg=DIM, font=(FONT, 11)).pack(side="left", padx=(12, 6), pady=8)
        self.host_var = tk.StringVar(value="192.168.1.1:2001")
        self.host_entry = tk.Entry(bar, textvariable=self.host_var, width=19,
                                   bg=CARD2, fg=FG, insertbackground=ACCENT, relief="flat",
                                   disabledbackground=CARD2, disabledforeground=DIM,
                                   highlightbackground=BORDER, highlightthickness=1,
                                   highlightcolor=ACCENT)
        self.host_entry.pack(side="left")
        self.host_entry.config(state="disabled")

        self.btn_conn = tk.Button(bar, text="连接", command=self.toggle_conn,
                                  bg=FG, fg=BG, font=(FONT, 11),
                                  relief="flat", padx=18, pady=3, cursor="hand2",
                                  activebackground="#ffffff")
        self.btn_conn.pack(side="left", padx=10)

        self.lbl_conn = tk.Label(bar, text="未连接", bg=CARD, fg=DIM, font=(FONT, 11))
        self.lbl_conn.pack(side="left", padx=6)

        self.lbl_level = tk.Label(bar, text="等级：--", bg=CARD, fg=FG,
                                  font=(FONT, 13, "bold"))
        self.lbl_level.pack(side="right", padx=16)

        body = tk.Frame(parent, bg=BG)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=4)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)

        # 左：数据卡片
        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        for c in range(3):
            left.grid_columnconfigure(c, weight=1, uniform="card")
        for r in range(2):
            left.grid_rowconfigure(r, weight=0, uniform="card")

        self.card_temp = self._card(left, 0, 0, "温度", "℃")
        self.card_humi = self._card(left, 0, 1, "湿度", "%")
        self.card_light = self._card(left, 0, 2, "光照", "ADC")
        self.card_air = self._card(left, 1, 0, "空气质量", "ADC")
        self.card_up = self._card(left, 1, 1, "运行时间", "s")
        self.card_relay = self._card(left, 1, 2, "继电器", "")

        self.chart = tk.Canvas(left, bg=CARD, highlightthickness=1, height=220,
                               highlightbackground=BORDER)
        self.chart.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
        left.grid_rowconfigure(2, weight=1)      # 趋势图吃掉剩余高度，当视觉主角

        # 右：事件日志 + 状态
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        status = tk.Frame(right, bg=CARD, highlightbackground=BORDER,
                          highlightthickness=1)
        status.grid(row=0, column=0, sticky="ew")
        self.lbl_mute = tk.Label(status, text="静音：--", bg=CARD, fg=FG, font=(FONT, 12))
        self.lbl_mute.pack(side="left", padx=12, pady=10)

        logf = tk.Frame(right, bg=CARD, highlightbackground=BORDER,
                        highlightthickness=1)
        logf.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        tk.Label(logf, text="事件日志", bg=CARD, fg=DIM, font=(FONT, 11)).pack(anchor="w", padx=10, pady=(6, 0))
        self.log = tk.Text(logf, bg=CARD, fg=DIM, font=(FONT, 10), relief="flat",
                           state="disabled", wrap="word", height=10, width=40)
        self.log.pack(fill="both", expand=True, padx=10, pady=8)
        self._log("等待设备连接……")

    # ---------- AI 助手页 ----------
    def _build_ai_tab(self, parent):
        # 告警横幅（活跃告警红底常驻，恢复后自动隐藏）
        self.alarm_banner = tk.Label(parent, text="", bg=BG, fg=DIM,
                                     font=(FONT, 12, "bold"), anchor="w",
                                     padx=14, pady=6)
        self.alarm_banner.pack(fill="x", pady=(8, 0))

        # 顶部状态条
        top = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                       highlightthickness=1)
        top.pack(fill="x", pady=(8, 6))

        tk.Label(top, text="小毛 · AI 环境助手", bg=CARD, fg=FG,
                 font=(FONT, 13)).pack(side="left", padx=(14, 12), pady=8)

        self.lbl_ai_llm = tk.Label(top, text="● 大模型：…", bg=CHIP, fg=DIM,
                                   font=(FONT, 10))
        self.lbl_ai_llm.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_mood = tk.Label(top, text="● 心情：--", bg=CHIP, fg=DIM,
                                    font=(FONT, 10))
        self.lbl_ai_mood.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_asr = tk.Label(top, text="● 语音识别：…", bg=CHIP, fg=DIM,
                                   font=(FONT, 10))
        self.lbl_ai_asr.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_tts = tk.Label(top, text="● 语音合成：…", bg=CHIP, fg=DIM,
                                   font=(FONT, 10))
        self.lbl_ai_tts.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_state = tk.Label(top, text="● IDLE", bg=CHIP, fg=DIM,
                                     font=(FONT, 10, "bold"))
        self.lbl_ai_state.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_wake = tk.Label(top, text="● 唤醒：关", bg=CHIP, fg=DIM,
                                    font=(FONT, 10))
        self.lbl_ai_wake.pack(side="left", padx=4, ipadx=8, ipady=3)
        self.lbl_ai_sensor = tk.Label(top, text="传感器：未连接", bg=CARD, fg=DIM, font=(FONT, 10))
        self.lbl_ai_sensor.pack(side="right", padx=14)

        # 对话区（左聊天 + 右虚拟形象）
        mid = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                       highlightthickness=1)
        mid.pack(fill="both", expand=True)
        chatf = tk.Frame(mid, bg=CARD)
        chatf.pack(side="left", fill="both", expand=True)
        self.ai_chat = tk.Text(chatf, bg=CARD, fg=FG, font=(FONT, 11), relief="flat",
                               wrap="word", state="disabled", padx=14, pady=12,
                               spacing1=2, spacing3=6, height=8)
        sb = tk.Scrollbar(chatf, command=self.ai_chat.yview, bg=CARD, troughcolor=CARD,
                          relief="flat", width=10)
        self.ai_chat.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.ai_chat.pack(fill="both", expand=True, padx=(10, 0), pady=10)
        self.ai_chat.tag_config("name_ai", foreground=MUTE, font=(FONT, 10),
                                background=BUBBLE_AI, lmargin1=10, lmargin2=10,
                                rmargin=40)
        self.ai_chat.tag_config("name_user", foreground=MUTE, font=(FONT, 10),
                                background=BUBBLE_USER, lmargin1=60, rmargin=10)
        self.ai_chat.tag_config("user", foreground=FG, font=(FONT, 11),
                                background=BUBBLE_USER, lmargin1=60, rmargin=10,
                                spacing1=4)
        self.ai_chat.tag_config("ai", foreground=FG, font=(FONT, 11),
                                background=BUBBLE_AI, lmargin1=10, lmargin2=10,
                                rmargin=40, spacing1=4)
        self.ai_chat.tag_config("sys", foreground=MUTE, font=(FONT, 10, "italic"))
        self.ai_chat.tag_config("err", foreground=RED, font=(FONT, 10))
        self.ai_chat.tag_config("alarm", foreground=RED, font=(FONT, 11))
        self.ai_chat.tag_config("warn", foreground=ORANGE, font=(FONT, 11))

        # 快捷提问 + 设备快捷控制
        chips = tk.Frame(parent, bg=BG)
        chips.pack(fill="x", pady=(8, 0))
        for text in ("现在环境怎么样？", "有什么要提醒我的吗？", "空气质量还好吗？"):
            tk.Button(chips, text=text, command=lambda t=text: self._ai_quick(t),
                      bg=CARD, fg=DIM, font=(FONT, 9), relief="flat", padx=12, pady=4,
                      highlightbackground=BORDER, highlightthickness=1,
                      cursor="hand2", activebackground=CARD2, activeforeground=FG
                      ).pack(side="left", padx=(0, 6))
        tk.Label(chips, text="设备：", bg=BG, fg=DIM,
                 font=(FONT, 9)).pack(side="left", padx=(12, 4))
        for text, cmd, idle in (("LED 开", "LED:1", False), ("LED 关", "LED:0", False),
                                ("蜂鸣一声", "BUZZER_BEEP:300", True)):
            tk.Button(chips, text=text,
                      command=lambda c=cmd, n=idle: self._dev_cmd(c, n),
                      bg=CARD, fg=DIM, font=(FONT, 9), relief="flat", padx=12, pady=4,
                      highlightbackground=BORDER, highlightthickness=1,
                      cursor="hand2", activebackground=CARD2, activeforeground=FG
                      ).pack(side="left", padx=(0, 6))
        tk.Button(chips, text="唱首歌", command=self._ai_song,
                  bg=CARD, fg=DIM, font=(FONT, 9), relief="flat", padx=12, pady=4,
                  highlightbackground=BORDER, highlightthickness=1,
                  cursor="hand2", activebackground=CARD2, activeforeground=FG
                  ).pack(side="left", padx=(0, 6))

        # 输入区
        bottom = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                          highlightthickness=1)
        bottom.pack(fill="x", pady=(8, 4))

        self.ai_var = tk.StringVar()
        self.ai_entry = tk.Entry(bottom, textvariable=self.ai_var, bg=CARD2, fg=FG,
                                 insertbackground=ACCENT, relief="flat", font=(FONT, 11),
                                 highlightbackground=BORDER, highlightthickness=1,
                                 highlightcolor=ACCENT)
        self.ai_entry.pack(side="left", fill="x", expand=True, padx=(12, 8), pady=10, ipady=6)
        self.ai_entry.bind("<Return>", self._ai_send)

        # PTT 对讲机式交互：按住录音、松开结束（主操作：唯一实心按钮）
        self.btn_mic = tk.Button(bottom, text="🎤 按住说话",
                                 bg=FG, fg=BG, font=(FONT, 11),
                                 relief="flat", padx=16, pady=6, cursor="hand2",
                                 activebackground="#ffffff")
        self.btn_mic.bind("<ButtonPress-1>", self._ptt_press)
        self.btn_mic.bind("<ButtonRelease-1>", self._ptt_release)
        self.btn_mic.pack(side="left", padx=4)

        self.btn_send = tk.Button(bottom, text="发送", command=self._ai_send,
                                  bg=CARD2, fg=FG, font=(FONT, 11),
                                  relief="flat", padx=18, pady=6, cursor="hand2",
                                  highlightbackground=BORDER_HI, highlightthickness=1,
                                  activebackground=BORDER, activeforeground=FG)
        self.btn_send.pack(side="left", padx=4)

        self.var_tts = tk.BooleanVar(value=bool(self.ai.tts_enabled) if self.ai else True)
        tk.Checkbutton(bottom, text="语音播报", variable=self.var_tts, command=self._ai_toggle_tts,
                       bg=CARD, fg=DIM, font=(FONT, 10), selectcolor=CHIP,
                       indicatoron=0, relief="flat", padx=10, pady=4,
                       activebackground=CARD2, activeforeground=FG
                       ).pack(side="left", padx=8)

        self.var_wake = tk.BooleanVar(
            value=bool(self.ai and self.ai.wakeword_state() != "OFF"))
        tk.Checkbutton(bottom, text="语音唤醒", variable=self.var_wake,
                       command=self._ai_toggle_wake,
                       bg=CARD, fg=DIM, font=(FONT, 10), selectcolor=CHIP,
                       indicatoron=0, relief="flat", padx=10, pady=4,
                       activebackground=CARD2, activeforeground=FG
                       ).pack(side="left", padx=4)

        tk.Button(bottom, text="⏹ 停止说话", command=self._ai_stop_speak,
                  bg=CARD2, fg=RED, font=(FONT, 10),
                  relief="flat", padx=12, pady=6, cursor="hand2",
                  highlightbackground=BORDER, highlightthickness=1,
                  activebackground=BORDER, activeforeground=RED).pack(side="left", padx=4)

        tk.Button(bottom, text="清空", command=self._ai_clear, bg=CARD2, fg=DIM,
                  font=(FONT, 10), relief="flat", padx=12, pady=6, cursor="hand2",
                  highlightbackground=BORDER, highlightthickness=1,
                  activebackground=BORDER, activeforeground=FG).pack(side="left", padx=4)

        # 麦克风电平条 + 设备选择
        mrow = tk.Frame(parent, bg=BG)
        mrow.pack(fill="x", pady=(4, 0))

        self.lbl_micdev = tk.Label(mrow, text="麦克风：--", bg=BG, fg=DIM, font=(FONT, 9))
        self.lbl_micdev.pack(side="left", padx=(2, 8))

        self.meter = tk.Canvas(mrow, bg=CARD2, height=10, highlightthickness=0)
        self.meter.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=2)
        self._meter_rect = self.meter.create_rectangle(0, 0, 0, 10, fill=GREEN, width=0)
        self._meter_pk = 0.0
        self._meter_pk_rect = self.meter.create_rectangle(0, 0, 0, 10,
                                                          fill=FG, width=0)

        tk.Button(mrow, text="测麦克风", command=self._ai_test_mic, bg=CARD, fg=DIM,
                  font=(FONT, 9), relief="flat", padx=10, pady=2, cursor="hand2",
                  highlightbackground=BORDER, highlightthickness=1,
                  activebackground=CARD2, activeforeground=FG).pack(side="left", padx=4)
        tk.Button(mrow, text="选设备…", command=self._ai_choose_device, bg=CARD, fg=DIM,
                  font=(FONT, 9), relief="flat", padx=10, pady=2, cursor="hand2",
                  highlightbackground=BORDER, highlightthickness=1,
                  activebackground=CARD2, activeforeground=FG).pack(side="left", padx=4)

        # 提示行
        self.lbl_ai_hint = tk.Label(parent, text="", bg=BG, fg=DIM, font=(FONT, 10))
        self.lbl_ai_hint.pack(fill="x", pady=(2, 6))

        # 初始文案
        if self.ai:
            self._ai_append("小毛", "你好呀～我是小毛，负责陪你看这套环境监测系统。"
                                    "按住左边的 🎤 说话，说完松开，或者直接打字问我，比如「现在温度怎么样」。", "ai")
            self._ai_hint("提示：像对讲机一样——按住「🎤 按住说话」开始讲，讲完松开；识别结果会填进输入框，可手改后发送。")
        else:
            self._ai_append("系统", "AI 助手模块没有加载成功，监控功能不受影响。", "err")
            self._ai_append("系统", f"原因：{self._ai_error}", "err")
            self._ai_append("系统", f"请确认 {AI_HOME} 目录存在（可设环境变量 AI_ASSISTANT_HOME 指向别处）。", "sys")
            for w in (self.ai_entry, self.btn_mic, self.btn_send):
                w.config(state="disabled")
            self._ai_hint("AI 助手不可用。")

    def _card(self, parent, row, col, title, unit):
        """数据卡：标签 / 大数字 / 单位三层，不加任何装饰件。"""
        f = tk.Frame(parent, bg=CARD, bd=0,
                     highlightbackground=BORDER, highlightthickness=1)
        f.grid(row=row, column=col, sticky="nsew", padx=5, pady=5)
        t_lbl = tk.Label(f, text=title, bg=CARD, fg=DIM, font=(FONT, 10))
        t_lbl.pack(anchor="w", padx=18, pady=(16, 2))
        val = tk.Label(f, text="--", bg=CARD, fg=FG, font=(FONT_NUM, 30))
        val.pack(anchor="w", padx=18)
        rowf = tk.Frame(f, bg=CARD)
        rowf.pack(anchor="w", padx=18, pady=(0, 16))
        u_lbl = tk.Label(rowf, text=unit, bg=CARD, fg=MUTE, font=(FONT, 10))
        u_lbl.pack(side="left")
        arrow = tk.Label(rowf, text="", bg=CARD, fg=MUTE, font=(FONT_NUM, 11))
        arrow.pack(side="left", padx=(8, 0))
        self._arrows[title] = arrow
        # 悬停只提亮描边：暗示"这是一块面板"，不做颜色变化
        for w in (f, t_lbl, val, rowf, u_lbl, arrow):
            w.bind("<Enter>", lambda e, fr=f: fr.config(highlightbackground=BORDER_HI))
            w.bind("<Leave>", lambda e, fr=f: fr.config(highlightbackground=BORDER))
        return val

    def _refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_box["values"] = ports
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])

    def _on_mode(self):
        tcp = self.mode_var.get() == "WiFi TCP"
        self.host_entry.config(state="normal" if tcp else "disabled")
        self.port_box.config(state="disabled" if tcp else "readonly")

    # ---------------- AI 交互 ----------------
    def _ai_append(self, who, text, tag):
        t = self.ai_chat
        t.config(state="normal")
        t.insert("end", f"{who}  ",
                 {"user": "name_user", "ai": "name_ai"}.get(tag, tag))
        t.insert("end", f"{text}\n\n", tag)
        t.see("end")
        t.config(state="disabled")

    def _ai_hint(self, text):
        self.lbl_ai_hint.config(text=text)

    def _ai_toggle_tts(self):
        if self.ai:
            self.ai.tts_enabled = bool(self.var_tts.get())

    def _ai_toggle_wake(self):
        """开关语音唤醒；启停放到后台线程，避免模型加载冻住主界面。"""
        if not self.ai:
            self.var_wake.set(False)
            return
        want = bool(self.var_wake.get())
        self._ai_hint("正在开启语音唤醒…" if want else "正在关闭语音唤醒…")

        def worker():
            if want:
                ok, msg = self.ai.wakeword_start()
                if not ok:
                    self.q.put(("wake_fail", msg))
            else:
                self.ai.wakeword_stop()

        threading.Thread(target=worker, daemon=True).start()

    def _on_wake_event(self, kind, data):
        """AI 线程回调：只转投主线程，Tk 控件一律在 _tick 里改。"""
        self.q.put(("wake", (kind, data)))

    def _ai_clear(self):
        self.ai_chat.config(state="normal")
        self.ai_chat.delete("1.0", "end")
        self.ai_chat.config(state="disabled")
        if self.ai:
            self.ai.llm.history = []
        self._ai_append("小毛", "好啦，之前聊的我都忘掉啦，我们重新开始～", "ai")

    def _ai_quick(self, text):
        self.ai_var.set(text)
        self._ai_send()

    def _ai_song(self):
        """唱歌快捷键：生成/播放期间拒绝重复触发（蜂鸣器同理见 _dev_cmd）。"""
        if getattr(self.ai, "_pipeline_busy", False):
            self._ai_hint("小毛正在说话，稍等几秒再点")
            return
        self._ai_quick("唱首歌")

    def _dev_cmd(self, cmd, need_idle=False):
        """设备快捷命令；need_idle=True 时播放/生成期间拒绝（蜂鸣器）。"""
        if need_idle and getattr(self.ai, "_pipeline_busy", False):
            self._ai_hint("小毛正在说话，稍等几秒再试")
            return
        if not self._ai_actuator(cmd):
            self._ai_hint("串口未连接，命令没发出去")

    def _ai_stop_speak(self):
        if self.ai and hasattr(self.ai, "stop_speaking"):
            try:
                self.ai.stop_speaking()
                self._ai_hint("已请求停止播报")
            except Exception as e:
                self._ai_hint(f"停止失败：{e}")

    def _update_mood(self):
        """心情标签：随环境等级变化（与 AI 灵魂的情绪注入同源）。"""
        lvl = 0
        try:
            lvl = int((self.ai.sensors or {}).get("level", 0) or 0)
        except Exception:
            pass
        txt, clr = (("开心", GREEN), ("留意", YELLOW),
                    ("着急", ORANGE), ("紧张", RED))[max(0, min(3, lvl))]
        if hasattr(self, "lbl_ai_mood"):
            self.lbl_ai_mood.config(text=f"● 心情：{txt}", fg=clr)
        self._level = lvl

    def _show_banner(self, text, lv):
        if not hasattr(self, "alarm_banner"):
            return
        if lv >= 2:
            self.alarm_banner.config(text="⚠ " + text, bg=BANNER_RED1, fg=RED)
        else:
            self.alarm_banner.config(text="⚠ " + text, bg=BANNER_WARN, fg=YELLOW)

    def _clear_banner(self):
        if hasattr(self, "alarm_banner"):
            b = self.alarm_banner
            if b.cget("text"):
                # 恢复：绿底确认 1.2s 后淡出
                b.config(text="✓ 环境已恢复正常", bg=GOOD_BG, fg=GREEN)

                def _fade():
                    if b.cget("text") == "✓ 环境已恢复正常":
                        b.config(text="", bg=BG, fg=DIM)
                self.after(1200, _fade)

    # ---- 麦克风电平 ----
    def _mic_level(self, level):
        """录音线程回调：把实时峰值画进电平条（线程安全地转投主线程）。"""
        self.q.put(("level", level))

    def _on_alarm_text(self, text, level):
        """主动告警/恢复文本：从数据线程转投主线程，写进对话区。"""
        self.q.put(("alarm_text", (str(text), int(level))))

    def _draw_meter(self, level):
        c = self.meter
        w = c.winfo_width()
        if w < 4:
            return
        v = max(0.0, min(1.0, level * 4.0))  # 麦克风普遍偏小，放大 4 倍显示
        c.coords(self._meter_rect, 0, 0, int(w * v), 10)
        color = GREEN if v > 0.28 else (YELLOW if v > 0.12 else BORDER_HI)
        c.itemconfig(self._meter_rect, fill=color)
        # 峰值保持：竖线缓慢回落，一眼看到刚才喊到多响
        pk = max(v, getattr(self, "_meter_pk", 0.0) - 0.01)
        self._meter_pk = pk
        xpk = max(0, min(w - 2, int(w * pk)))
        c.coords(self._meter_pk_rect, xpk, 0, xpk + 2, 10)
        c.itemconfig(self._meter_pk_rect, fill=RED if pk > 0.85 else FG)

    def _ai_test_mic(self):
        """录 3 秒并显示峰值，用来判断麦克风到底能不能收到声音。"""
        if not self.ai:
            return
        self._ai_hint("正在测试麦克风，请说一句话……（3 秒）")
        self.btn_mic.config(state="disabled")

        def worker():
            try:
                peak = self.ai.listener.recorder.calibrate(3.0)
                dev = self.ai.listener.recorder.current_device
                self.q.put(("mic_test", (peak, dev)))
            except Exception as e:
                self.q.put(("mic_test", (-1.0, f"出错 {e}")))

        threading.Thread(target=worker, daemon=True).start()

    def _ai_choose_device(self):
        """弹窗选择麦克风（测活过的不一定是你想用的那个）。"""
        if not self.ai:
            return
        mod = sys.modules.get("ai_assistant")
        if not mod:
            return
        try:
            devs = mod.list_audio_devices()
        except Exception as e:
            self._ai_append("系统", f"枚举设备失败：{e}", "err")
            return
        inputs = [d for d in devs if d[2]]
        if not inputs:
            self._ai_append("系统", "没有找到录音设备。", "err")
            return

        win = tk.Toplevel(self)
        win.title("选择麦克风")
        win.configure(bg=BG)
        win.geometry("560x420")
        win.transient(self)
        _apply_chrome(win)
        tk.Label(win, text="点一行选中；标 ⚠ 的是虚拟声卡（对应软件没开时收不到声音）",
                 bg=BG, fg=DIM, font=(FONT, 10)).pack(anchor="w", padx=12, pady=(10, 6))
        lb = tk.Listbox(win, bg=CARD2, fg=FG, font=(FONT, 10), relief="flat",
                        selectbackground=ACCENT, selectforeground="#04263a",
                        highlightthickness=0, activestyle="none")
        lb.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        for idx, name, _in, virtual in inputs:
            lb.insert("end", f"#{idx:<3} {'⚠ ' if virtual else '  '}{name}")
        cur = self.ai.cfg["audio"].get("input_device")
        if isinstance(cur, int):
            for row, (idx, *_rest) in enumerate(inputs):
                if idx == cur:
                    lb.selection_set(row)
                    lb.see(row)

        def apply():
            sel = lb.curselection()
            if not sel:
                win.destroy()
                return
            idx = inputs[sel[0]][0]
            self.ai.cfg["audio"]["input_device"] = idx
            self._save_audio_cfg("input_device", idx)
            self.lbl_micdev.config(text=f"麦克风：#{idx} {inputs[sel[0]][1][:28]}")
            self._ai_hint(f"录音设备已切换为 #{idx}。可点「测麦克风」验证。")
            win.destroy()

        bf = tk.Frame(win, bg=BG)
        bf.pack(fill="x", padx=12, pady=(0, 12))
        tk.Button(bf, text="使用这个", command=apply, bg=ACCENT, fg="#04263a",
                  font=(FONT, 10, "bold"), relief="flat", padx=16, pady=4,
                  cursor="hand2").pack(side="right", padx=4)
        tk.Button(bf, text="自动选择", command=lambda: self._auto_device(win),
                  bg=CARD, fg=FG, font=(FONT, 10), relief="flat", padx=16, pady=4,
                  cursor="hand2").pack(side="right", padx=4)

    def _auto_device(self, win=None):
        self._save_audio_cfg("input_device", None)
        self.ai.cfg["audio"]["input_device"] = None
        self.ai.listener.recorder.reset_device_cache()
        self.lbl_micdev.config(text="麦克风：自动选择")
        self._ai_hint("已恢复自动选择设备。")
        if win:
            win.destroy()

    def _save_audio_cfg(self, key, value):
        """把设备选择写回 config.json，下次启动依然生效。"""
        import json as _json
        path = os.path.join(AI_HOME, "config", "config.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = _json.load(f)
            cfg.setdefault("audio", {})[key] = value
            with open(path, "w", encoding="utf-8") as f:
                _json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self._log(f"保存设备配置失败：{e}")

    def _ptt_press(self, event=None):
        """按住：立即开录（不静音断句），消除静音幻觉。"""
        if not self.ai or self._mic_busy or self._ai_busy:
            return
        ok, detail = self.ai.listener.available()
        if not ok:
            self._ai_append("系统", f"语音识别不可用：{detail}", "err")
            self._ai_hint("点「选设备…」换一个麦克风，或点「测麦克风」看有没有电平。")
            return
        self._mic_busy = True
        self._ptt_stop = threading.Event()
        self._ptt_t0 = time.time()
        self._ai_set_state("LISTENING")
        self.btn_mic.config(text="🔴 松开发送")
        self._ai_hint("🎤 录音中…… 说完松开按钮结束（最长 12 秒）")

        def worker():
            try:
                text, err = self.ai.listen(
                    on_level=self._mic_level,
                    should_stop=self._ptt_stop.is_set,
                    ptt=True,
                    on_partial=lambda t: self.q.put(("mic_partial", t)))
            except Exception as e:
                text, err = "", f"{type(e).__name__}: {e}"
            if text:
                self.q.put(("mic_ok", text))
            else:
                self.q.put(("mic_err", err))

        threading.Thread(target=worker, daemon=True).start()

    def _ptt_release(self, event=None):
        """松开：结束录音，进入识别。"""
        if not self._mic_busy or not getattr(self, "_ptt_stop", None):
            return
        held = time.time() - self._ptt_t0
        self._ptt_stop.set()
        if held < 0.3:
            self._ai_hint("按住的时间太短，再按久一点说话。")
        else:
            self._ai_hint("识别中……")

    def _ai_send(self, event=None):
        if not self.ai or self._ai_busy:
            return
        text = self.ai_var.get().strip()
        if not text:
            self._ai_hint("先输入一句话，或者点 🎤 说话。")
            return
        self.ai_var.set("")
        self._ai_append("你", text, "user")
        self._ai_busy = True
        self._ai_set_state("THINKING")
        self.btn_send.config(state="disabled", text="思考中…")
        self._ai_hint("小毛正在想…… （首次提问需要加载模型，约 4 秒）")

        def worker():
            t0 = time.time()
            self.ai.wakeword_hold()   # 生成/播报期间停唤醒，防自触发
            try:
                svc = getattr(self, "ai_service", None)
                if svc is not None:
                    def _speak(s):
                        try:
                            self.ai.speak_async(s)   # 逐句送 TTS：首句早出声
                        except Exception:
                            pass
                    ans = svc.ask_stream(text, on_sentence=_speak)
                else:
                    ans = self.ai.ask_and_speak(text)   # 旧路径兜底
            except Exception as e:
                try:
                    ans = self.ai.ask_and_speak(text)   # 服务异常回退旧 ask
                except Exception as e2:
                    ans = f"（出错了：{type(e2).__name__}: {e2}）"
            finally:
                self.ai.wakeword_release()
            self.q.put(("ai_ans", (ans, time.time() - t0)))

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_ai_status(self):
        if not self.ai:
            return
        try:
            st = self.ai.status()
        except Exception:
            return
        llm = st["llm"]
        if llm["ready"]:
            self.lbl_ai_llm.config(text=f"● 大模型：{llm['backend']} ✓", fg=GREEN)
        else:
            self.lbl_ai_llm.config(text="● 大模型：加载中…", fg=YELLOW)
        asr = st["asr"]
        self.lbl_ai_asr.config(text=f"● 语音识别 {'✓' if asr['ready'] else '✗'}",
                               fg=GREEN if asr["ready"] else RED)
        tts = st["tts"]
        eng = st.get("tts_engine") or ""
        label = {"mimo": "mimo", "edge": "edge", "piper": "piper",
                 "sapi": "SAPI"}.get(eng, "")
        self.lbl_ai_tts.config(
            text=f"● 语音合成 {label or '…'} {'✓' if tts['ready'] else '✗'}",
            fg=GREEN if tts["ready"] else RED)
        # 显示当前录音设备
        try:
            dev = self.ai.listener.recorder.current_device
            if dev is not None:
                import sounddevice as _sd
                name = _sd.query_devices(dev)["name"]
                self.lbl_micdev.config(text=f"麦克风：#{dev} {name[:26]}")
            else:
                self.lbl_micdev.config(text="麦克风：自动选择")
        except Exception:
            pass
        if st["sensors"]:
            t = self.last_data.get("t")
            ts = "--" if not isinstance(t, (int, float)) else f"{t:.1f}"
            self.lbl_ai_sensor.config(
                text=f"传感器：已连接  温度 {ts}℃", fg=GREEN)
        else:
            self.lbl_ai_sensor.config(text="传感器：未连接", fg=DIM)

    # ---------------- 连接 ----------------
    def toggle_conn(self):
        if self.running:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        if self.mode_var.get() == "WiFi TCP":
            self._connect_tcp()
        else:
            self._connect_serial()

    def _connect_tcp(self):
        addr = self.host_var.get().strip()
        try:
            host, port = addr.split(":")
            port = int(port)
        except Exception:
            self._log("地址格式错误，应为 IP:端口，例如 192.168.1.1:2001")
            return
        try:
            self.sock = socket.create_connection((host, port), timeout=5.0)
            self.sock.settimeout(0.5)
        except Exception as e:
            self._log(f"连接 {addr} 失败：{e}")
            return
        self.running = True
        self.btn_conn.config(text="断开", bg=RED, fg="white")
        self.lbl_conn.config(text=f"已连接 TCP {addr}", fg=GREEN)
        self._log(f"已连接 {addr}，等待数据...")
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _connect_serial(self):
        port = self.port_var.get()
        if not port:
            self._log("未找到串口，请先插入 Arduino")
            return
        try:
            self.ser = serial.Serial(port, 115200, timeout=0.3)
        except Exception as e:
            self._log(f"打开 {port} 失败：{e}")
            return
        self.running = True
        self.btn_conn.config(text="断开", bg=RED, fg="white")
        self.lbl_conn.config(text=f"已连接 {port}", fg=GREEN)
        self._log(f"已连接 {port}，等待数据...")
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def disconnect(self):
        self.running = False
        time.sleep(0.05)
        for obj in (self.sock, self.ser):
            if obj:
                try:
                    obj.close()
                except Exception:
                    pass
        self.ser = None
        self.sock = None
        self.btn_conn.config(text="连接", bg=ACCENT, fg="#04263a")
        self.lbl_conn.config(text="未连接", fg=DIM)
        self._log("已断开")

    def _reader(self):
        buf = b""
        while self.running:
            try:
                if self.sock:
                    try:
                        chunk = self.sock.recv(1024)
                    except socket.timeout:
                        continue
                    if not chunk:
                        self.q.put(("err", "连接已被对端关闭"))
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        text = line.decode("utf-8", "ignore").strip()
                        if text:
                            self.q.put(("line", text))
                    continue
                if not self.ser:
                    break
                line = self.ser.readline()
                text = line.decode("utf-8", "ignore").strip()
            except socket.timeout:
                continue
            except Exception as e:
                self.q.put(("err", str(e)))
                break
            if text:
                self.q.put(("line", text))

    # ---------------- 数据刷新 ----------------
    _SM_TEXT = {"IDLE": ("IDLE 待命", DIM),
                "LISTENING": ("LISTENING 聆听中", PINK),
                "THINKING": ("THINKING 思考中", YELLOW),
                "SPEAKING": ("SPEAKING 播报中", GREEN),
                "DEGRADED": ("DEGRADED 降级（串口/模型异常）", RED)}

    def _ai_set_state(self, s):
        """AI 状态机迁移并上屏（答辩演示：拔串口 → DEGRADED 可见）。"""
        if s != "DEGRADED" and self.ai_sm != "DEGRADED":
            self._sm_prev = s
        self.ai_sm = s
        try:
            text, color = self._SM_TEXT.get(s, (s, DIM))
            self.lbl_ai_state.config(text=f"● {text}", fg=color)
        except Exception:
            pass

    _WAKE_TEXT = {"OFF": ("关", DIM), "ARMED": ("待命", GREEN),
                  "WAKED": ("已唤醒", YELLOW), "LISTENING": ("聆听中", PINK),
                  "THINKING": ("思考中", YELLOW), "SPEAKING": ("播报中", GREEN),
                  "COOLDOWN": ("冷却", MUTE)}

    def _handle_wake_event(self, kind, data):
        """唤醒事件上屏（主线程）：状态芯片 + 对话气泡 + 提示条。"""
        if kind == "state":
            text, color = self._WAKE_TEXT.get(data, (str(data), DIM))
            try:
                self.lbl_ai_wake.config(text=f"● 唤醒：{text}", fg=color)
            except Exception:
                pass
            if data == "OFF":
                self.var_wake.set(False)
            elif data == "ARMED":
                self.var_wake.set(True)
            elif data == "WAKED":
                try:
                    self.bell()
                except Exception:
                    pass
                self._ai_hint("叮～我在，请说，说完自动结束。")
            elif data == "LISTENING":
                self._ai_hint("🎤 聆听中…… 说完不用按按钮。")
        elif kind == "wake":
            self._ai_hint("在呢，请说。")
        elif kind == "user_text":
            self._ai_append("你", data, "user")
            self._ai_set_state("THINKING")
            self._ai_hint("小毛正在想……")
        elif kind == "answer":
            self._ai_append("小毛", data, "ai")
            self._ai_set_state("SPEAKING")
            self.after(3000, lambda: self._ai_set_state("IDLE"))
        elif kind == "error":
            self._ai_hint(f"唤醒：{data}")

    def _tick(self):
        # ---- DEGRADED 检测：串口断开或数据断流 6 秒 ----
        try:
            degraded = (self.ser is None) or (
                getattr(self, "last_rx", 0)
                and (time.time() - self.last_rx > 6))
            if degraded:
                if self.ai_sm != "DEGRADED":
                    self._ai_set_state("DEGRADED")
            elif self.ai_sm == "DEGRADED":
                self._ai_set_state("IDLE")   # 恢复：回待命
        except Exception:
            pass
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "err":
                    self._log(f"串口错误：{data}")
                    self.disconnect()
                elif kind == "line":
                    self._handle_line(data)
                elif kind == "mic_partial":
                    # PTT 流式部分识别：按住期间实时出字
                    self._ai_hint(f"🎤 识别中：{data}")
                elif kind == "mic_ok":
                    self._mic_busy = False
                    self.btn_mic.config(state="normal", text="🎤 按住说话")
                    self.ai_var.set(data)
                    self.ai_hint_after_mic()
                elif kind == "mic_err":
                    self._mic_busy = False
                    self.btn_mic.config(state="normal", text="🎤 按住说话")
                    self._ai_hint(f"没听清：{data}")
                    self._ai_set_state("IDLE")
                elif kind == "ai_ans":
                    ans, dt = data
                    self._ai_busy = False
                    self.btn_send.config(state="normal", text="发送")
                    self._ai_append("小毛", ans, "ai")
                    self._ai_hint(f"回答用时 {dt:.1f}s" +
                                  ("（已在播放语音）" if self.var_tts.get() else ""))
                    self._ai_set_state("SPEAKING")
                    self.after(3000, lambda: self._ai_set_state("IDLE"))
                elif kind == "wake":
                    self._handle_wake_event(data[0], data[1])
                elif kind == "wake_fail":
                    self.var_wake.set(False)
                    self._ai_hint(f"唤醒开启失败：{data}")
                elif kind == "alarm_text":
                    text, lv = data
                    self._ai_append("小毛（告警）", text,
                                    "alarm" if lv >= 2 else "warn")
                    self._show_banner(text, lv)
                    self._ai_hint(f"⚠ {text}")
                elif kind == "level":
                    self._draw_meter(data)
                elif kind == "mic_test":
                    peak, dev = data
                    self.btn_mic.config(state="normal")
                    if peak < 0:
                        self._ai_hint(f"测试失败：{dev}")
                    elif peak < 0.005:
                        self._ai_hint(f"设备 {dev} 峰值 {peak:.4f}，几乎无声——"
                                      "请调高系统麦克风音量，或点「选设备…」换一个")
                    else:
                        self._ai_hint(f"设备 {dev} 峰值 {peak:.4f}，麦克风工作正常 ✓")
        except queue.Empty:
            pass

        # 超时提示
        if self.running and self.last_rx and time.time() - self.last_rx > 3:
            self.lbl_conn.config(text="数据中断", fg=ORANGE)

        # 数据断流：传感器卡片灰化（恢复后自动回主题色），消除"卡片有数字却说没数据"的矛盾
        stale = bool(self.running and self.last_rx
                     and time.time() - self.last_rx > 3)
        if stale != getattr(self, "_cards_stale", False):
            self._cards_stale = stale
            for card in (self.card_temp, self.card_humi, self.card_light,
                         self.card_air, self.card_up):
                card.config(fg=MUTE if stale else FG)

        # AI 状态每 2 秒刷新一次
        if time.time() - self._ai_status_t > 2:
            self._ai_status_t = time.time()
            self._refresh_ai_status()

        # 告警横幅脉冲（0.4s 两档红交替，吸引注意但不刺眼）
        if hasattr(self, "alarm_banner") and self.alarm_banner.cget("text"):
            if time.time() - getattr(self, "_banner_t", 0) > 0.4:
                self._banner_t = time.time()
                self._banner_phase = not getattr(self, "_banner_phase", False)
                self.alarm_banner.config(bg=BANNER_RED1 if self._banner_phase
                                         else BANNER_RED2)

        self._draw_chart()
        self.after(100, self._tick)

    def ai_hint_after_mic(self):
        self._ai_hint("识别完成，可以直接发送；如果文字有误可以在输入框里改。")

    def _handle_line(self, line):
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except Exception:
                return
            self.last_data = d
            if self.ai:
                self.ai.update_sensors(d)
            self.last_rx = time.time()
            self.lbl_conn.config(text="数据正常", fg=GREEN)

            t = d.get("t")
            h = d.get("h")
            self.card_temp.config(text="--" if t is None else f"{t:.1f}")
            self.card_humi.config(text="--" if h is None else f"{h:.1f}")
            self.card_light.config(text=str(d.get("light", "--")))
            self.card_air.config(text=str(d.get("air", "--")))
            self.card_up.config(text=str(d.get("up", 0)))
            relay = d.get("relay", 0)
            self.card_relay.config(text="开" if relay else "关",
                                   fg=FG if relay else MUTE)

            # 趋势箭头：与上一帧比，↑绿↓红按指标好坏着色
            prev = getattr(self, "_prev_vals", {})
            cur = {"温度": t, "湿度": h,
                   "空气质量": d.get("air"), "光照": d.get("light")}
            for key, v in cur.items():
                a = self._arrows.get(key)
                if not a:
                    continue
                p = prev.get(key)
                if p is None or v is None or v == p:
                    a.config(text="→" if (p is not None and v == p) else "", fg=DIM)
                else:
                    up = v > p
                    good = (not up) if key in ("温度", "空气质量") else up
                    a.config(text="↑" if up else "↓", fg=GREEN if good else RED)
            self._prev_vals = cur

            lv = int(d.get("level", 0))
            lv = max(0, min(3, lv))
            self._level = lv
            self.lbl_level.config(text=f"等级：{LEVEL_TEXT[lv]}", fg=LEVEL_COLOR[lv])
            self._update_mood()
            if lv == 0 and hasattr(self, "alarm_banner") and \
                    self.alarm_banner.cget("text"):
                self._clear_banner()

            mute = d.get("mute", 0)
            self.lbl_mute.config(text=f"静音：{'开' if mute else '关'}",
                                 fg=YELLOW if mute else DIM)

            if t is not None:
                self.temp_hist.append(float(t))
                self.humi_hist.append(float(h) if h is not None else 0.0)
                self.temp_hist = self.temp_hist[-120:]
                self.humi_hist = self.humi_hist[-120:]
        elif line.startswith("EVENT"):
            self._log(line)

    # ---------------- 趋势图 ----------------
    @staticmethod
    def _span(vals, min_span, pad=0.12):
        """按数据自适应量程：太平的序列也至少撑开 min_span，避免噪声被放大成锯齿。"""
        lo, hi = min(vals), max(vals)
        if hi - lo < min_span:
            mid = (lo + hi) / 2
            lo, hi = mid - min_span / 2, mid + min_span / 2
        d = (hi - lo) * pad
        return lo - d, hi + d

    def _draw_chart(self):
        c = self.chart
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 50:
            return
        c.delete("all")
        n = len(self.temp_hist)
        x0, y0, x1, y1 = 44, 36, w - 44, h - 22
        if n >= 2:
            t_lo, t_hi = self._span(self.temp_hist, 1.0)
            h_lo, h_hi = self._span(self.humi_hist, 4.0)
        else:
            t_lo, t_hi, h_lo, h_hi = 0.0, 50.0, 0.0, 100.0

        c.create_text(8, 16, text="温度 / 湿度趋势 · 最近 120 秒", fill=MUTE,
                      font=(FONT, 9), anchor="w")
        lx = x1
        for label, col in (("湿度", ACCENT), ("温度", ORANGE)):
            c.create_text(lx, 16, text=label, fill=DIM, font=(FONT, 9), anchor="e")
            c.create_oval(lx - 32, 13, lx - 26, 19, fill=col, outline="")
            lx -= 58

        for i in range(5):
            y = y0 + (y1 - y0) * i / 4
            c.create_line(x0, y, x1, y, fill=GRID)
            c.create_text(x0 - 8, y, text=f"{t_hi - (t_hi - t_lo) * i / 4:.0f}",
                          fill=MUTE, font=(FONT_NUM, 8), anchor="e")
            c.create_text(x1 + 8, y, text=f"{h_hi - (h_hi - h_lo) * i / 4:.0f}",
                          fill=MUTE, font=(FONT_NUM, 8), anchor="w")
        if n < 2:
            return

        def poly(vals, lo, hi, color, label_dy):
            pts = []
            for i, v in enumerate(vals):
                x = x0 + (x1 - x0) * i / max(1, n - 1)
                k = max(0.0, min(1.0, (v - lo) / (hi - lo)))
                pts.extend([x, y1 - (y1 - y0) * k])
            if len(pts) >= 4:
                c.create_line(*pts, fill=color, width=2)
                ex, ey = pts[-2], pts[-1]
                c.create_oval(ex - 3, ey - 3, ex + 3, ey + 3,
                              fill=color, outline=CARD)
                ly = min(max(ey + label_dy, y0 + 6), y1 - 6)
                c.create_text(ex - 8, ly, text=f"{vals[-1]:.1f}", anchor="e",
                              fill=color, font=(FONT_NUM, 9))

        poly(self.temp_hist, t_lo, t_hi, ORANGE, -12)
        poly(self.humi_hist, h_lo, h_hi, ACCENT, 14)

    # ---------------- 日志 ----------------
    def _log(self, text):
        ts = time.strftime("%H:%M:%S")
        self.log.config(state="normal")
        self.log.insert("end", f"[{ts}] {text}\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def destroy(self):
        self.running = False
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        if self.ai:
            try:
                self.ai.stop()
            except Exception:
                pass
        super().destroy()


def _exe_selftest():
    """打包后的自检入口（窗口版程序没有控制台，结果写日志）。

    用法： 上位机大屏.exe --selftest
    """
    import traceback

    lines = []

    def say(s):
        lines.append(str(s))

    try:
        say(f"frozen        : {getattr(sys, 'frozen', False)}")
        say(f"executable    : {sys.executable}")
        say(f"python        : {sys.version.split()[0]}")
        say(f"AI_HOME       : {AI_HOME}")
        say(f"cwd           : {os.getcwd()}")
        try:
            import serial
            say(f"pyserial      : {serial.__version__}")
        except Exception as e:
            say(f"pyserial      : FAIL {e}")
        try:
            import tkinter
            say(f"tkinter       : ok ({tkinter.TkVersion})")
        except Exception as e:
            say(f"tkinter       : FAIL {e}")

        mod, err = _load_ai_module()
        if not mod:
            say(f"ai_assistant  : FAIL {err}")
            return lines
        say("ai_assistant  : import ok")

        ai = mod.AIAssistant()
        try:
            from app.ai.service import AIService
            svc = AIService(ai)
            say(f"ai_service    : ok kb={len(svc.comfort_kb.entries)} "
                f"comfort_prompt={'comfort' in svc.prompts}")
        except Exception as e:
            say(f"ai_service    : FAIL {type(e).__name__}: {e}")
        try:
            from app.ai.wakeword import WakeWordEngine, load_wakeword_config
            import numpy as np
            params = load_wakeword_config(ai.cfg)
            model_dir = params.pop("model_dir", "")
            keywords_file = params.pop("keywords_file", None)
            we = WakeWordEngine(model_dir, keywords_file=keywords_file,
                                **params)
            ok_w, msg_w = we.load()
            we.feed(np.zeros((1600, 1), dtype=np.int16))   # 模拟麦克风二维块
            say(f"wakeword      : {ok_w} {msg_w}; feed ok")
            we.stop()
        except Exception as e:
            say(f"wakeword      : FAIL {type(e).__name__}: {e}")
        say(f"ability       : {ai.ask('你能干什么')}")
        st = ai.status()
        say("status        : llm={} tts={} asr={}".format(
            st["llm"]["backend"], st["tts"]["detail"], st["asr"]["detail"]))

        ok, info = ai.llm.ensure_ready()
        say(f"ensure_ready  : {ok} {info}")
        if ok:
            ai.update_sensors({"t": 25.3, "h": 50, "light": 420, "air": 620,
                               "relay": 0, "level": 1, "up": 128, "mute": 0})
            t0 = time.time()
            ans = ai.ask("现在房间环境怎么样？")
            say(f"ask ({time.time()-t0:.1f}s)    : {ans}")
            if st["tts"]["ready"]:
                t0 = time.time()
                spoke = ai.speaker.speak(ans)
                say(f"speak ({time.time()-t0:.1f}s)  : {spoke}")
        # 打包环境关键依赖探针：sqlite3 / pygame / 点歌 / 身份
        try:
            import sqlite3  # noqa: F401
            say("sqlite3       : ok")
        except Exception as e:
            say(f"sqlite3       : FAIL {e}")
        try:
            import pygame  # noqa: F401
            say(f"pygame        : ok {pygame.version.ver}")
        except Exception as e:
            say(f"pygame        : FAIL {e}")
        say(f"song_path     : {getattr(ai.song, 'path', '')} exists={os.path.exists(getattr(ai.song, 'path', ''))}")
        ai.update_sensors({"t": 25.3, "h": 50, "light": 420, "air": 620,
                           "relay": 0, "level": 1, "up": 128, "mute": 0,
                           "alarms": 128, "seq": 1})
        say(f"whoami        : {ai.ask('我是谁')}")
        ai.tts_enabled = False          # 动作在播报后执行，自检不依赖网络 TTS
        reply = ai.ask_and_speak("唱首歌")
        say(f"song play     : {reply} | playing={ai.song.playing}")
        try:
            ai.song.stop()
        except Exception:
            pass
        ai.stop()
        return lines
    except Exception:
        say("EXCEPTION:\n" + traceback.format_exc())
        return lines
    finally:
        try:
            os.makedirs(os.path.join(AI_HOME, "logs"), exist_ok=True)
            log = os.path.join(AI_HOME, "logs", "exe_selftest.log")
            with open(log, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass


def _acquire_single_instance():
    """单实例互斥锁：双开会导致串口分家（一个有数据一个空快照，回答自相矛盾）。

    返回 True=拿到锁可启动；False=已有实例在跑，弹窗提示后退出。
    弹窗 5 秒无人理会即自动退出，不留僵尸进程。
    """
    import ctypes
    import threading
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW(None, False, "DSH_Dashboard_Single")
    if ctypes.get_last_error() == 183:   # ERROR_ALREADY_EXISTS
        box = {"closed": False}

        def _popup():
            ctypes.windll.user32.MessageBoxW(
                0, "上位机大屏已经在运行了，请使用已打开的窗口。\n"
                   "（本提示 5 秒后自动关闭）",
                "重复启动", 0x40030)   # MB_ICONWARNING | MB_TOPMOST
            box["closed"] = True

        threading.Thread(target=_popup, daemon=True).start()
        for _ in range(50):              # 最多等 5 秒
            time.sleep(0.1)
            if box["closed"]:
                break
        return False
    return True


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _exe_selftest()
        sys.exit(0)
    if not _acquire_single_instance():
        sys.exit(0)
    app = Dashboard()
    app.mainloop()
