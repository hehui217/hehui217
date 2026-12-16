# -*- coding: utf-8 -*-
"""ComfortWorker：舒适度建议。零历史；结论与知识库由规则/检索注入。"""
from .chat import GUARD


class ComfortWorker:
    name = "comfort"
    history_window = None       # 铁律2：播报类零历史
    tools_allowed = ("read",)
    snapshot = True

    def __init__(self, prompts, sensor_block):
        self.prompts = prompts
        self._sensor_block = sensor_block   # build_sensor_context(s, focus) 纯函数

    def system_prompt(self, ctx):
        return self.prompts.get("comfort", "")

    def history_slice(self, history):
        return []

    def user_message(self, text, ctx):
        s = ctx.get("sensors") or {}
        seq = s.get("seq", "?") if s else "?"
        return (f"{self._sensor_block(s, focus=text)}\n\n"
                f"{ctx.get('comfort_block', '')}\n"
                f"[最新] 以上为当前快照（seq={seq}），结论以【舒适度结论】为准。\n"
                f"{GUARD}\n用户原话：{text}")
