# -*- coding: utf-8 -*-
"""ControlWorker：控制。空历史；只传设备状态；LLM 只输出意图标记（铁律3），
标记交 ToolRegistry 授权后由 service 执行。"""
from .chat import GUARD
import re

_INTENT_RE = re.compile(
    r"(LED:(?:ON|OFF)|BUZZER:(?:BEEP:\d+|OFF)|FAN:(?:ON|OFF|SPEED:\d+)|"
    r"SONG|SONG:STOP|AUTO|NONE)")


class ControlWorker:
    name = "control"
    history_window = None       # 铁律2：控制零历史
    tools_allowed = ("LED", "BUZZER", "FAN", "SONG", "AUTO")
    snapshot = False            # 只传设备状态，不传环境数值

    def __init__(self, prompts):
        self.prompts = prompts

    def system_prompt(self, ctx):
        return self.prompts.get("control", "")

    def history_slice(self, history):
        return []

    def user_message(self, text, ctx):
        dev = ctx.get("device_state") or "LED=自动;BUZZER=自动;FAN=未接入"
        return f"【设备状态】{dev}\n{GUARD}\n用户原话：{text}"

    def parse_intents(self, llm_output):
        """从 LLM 输出里抽取意图标记（一行一个；NONE 表示无意图）。"""
        out = []
        for m in _INTENT_RE.finditer(llm_output or ""):
            tok = m.group(1)
            if tok == "NONE":
                return []
            out.append(tok)
        return out
