# -*- coding: utf-8 -*-
"""BroadcastWorker：播报。空历史；[最新]快照+告警明细；focus 定点；只读工具。"""
from .chat import GUARD


class BroadcastWorker:
    name = "broadcast"
    history_window = None       # 铁律2：播报零历史
    tools_allowed = ("read",)
    snapshot = True

    def __init__(self, prompts, sensor_block):
        self.prompts = prompts
        self._sensor_block = sensor_block   # build_sensor_context(s, focus) 纯函数

    def system_prompt(self, ctx):
        return self.prompts.get("broadcast", "")

    def history_slice(self, history):
        return []

    def user_message(self, text, ctx):
        s = ctx.get("sensors") or {}
        seq = s.get("seq", "?") if s else "?"
        return (f"{self._sensor_block(s, focus=text)}\n\n"
                f"[最新] 以上为当前快照（seq={seq}）。\n"
                f"{GUARD}\n用户原话：{text}")
