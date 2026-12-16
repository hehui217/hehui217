# -*- coding: utf-8 -*-
"""AlarmWorker：告警应答。空历史；快照+alarms；事实句打头由 service 先播。"""
from .chat import GUARD


class AlarmWorker:
    name = "alarm"
    history_window = None       # 铁律2：告警零历史
    tools_allowed = ("broadcast",)   # 可播报不可关闭告警
    snapshot = True

    def __init__(self, prompts):
        self.prompts = prompts

    def system_prompt(self, ctx):
        return self.prompts.get("alarm", "")

    def history_slice(self, history):
        return []

    def user_message(self, text, ctx):
        s = ctx.get("sensors") or {}
        seq = s.get("seq", "?") if s else "?"
        return (f"{self._sensor_block_text(ctx)}\n\n"
                f"[最新] 以上为当前快照（seq={seq}），告警进行中。\n"
                f"{GUARD}\n用户原话：{text}")

    def _sensor_block_text(self, ctx):
        blk = ctx.get("sensor_block") or "【实时传感器】（缺失）"
        det = ctx.get("alarm_detail")
        if det:
            blk += "\n【告警明细】" + det
        return blk
