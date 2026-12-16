# -*- coding: utf-8 -*-
"""alarm_state：告警状态机（与引擎 decide_alarm_event 同语义，app 侧实现）。

规则：
  新告警 → active + TTS 首报；
  同级/降级 → 静默保持（同级指数退避由上层节拍控制）；
  升级 → 强制 TTS；
  恢复 → 需连续两拍干净（clean_streak≥2），宣布时播报一次；
  恢复后再告警 → 视为新告警重新首报。
"""
from collections import namedtuple

AlarmDecision = namedtuple("AlarmDecision",
                           ["event", "level", "tts", "escalated"])


class AlarmStateTracker:
    def __init__(self):
        self.prev_event = "steady"
        self.prev_level = 0
        self.clean_streak = 0
        self.repeat_n = 0
        self.last_key = None

    def step(self, new_event, new_level):
        new_level = int(new_level or 0)
        ev = "steady" if (new_event in (None, "steady", "none")
                          or new_level == 0) else "active"
        self.clean_streak = self.clean_streak + 1 if ev == "steady" else 0
        prev_active = self.prev_event in ("active", "recovering")

        if not prev_active:
            if ev == "steady":
                dec = AlarmDecision("steady", 0, False, False)
            else:
                dec = AlarmDecision("active", new_level, True, False)  # 新告警首报
        elif ev == "steady":
            if self.clean_streak >= 2:
                dec = AlarmDecision("steady", 0, True, False)          # 恢复播报
            else:
                dec = AlarmDecision("active", self.prev_level, False, False)
        elif new_level > self.prev_level:
            dec = AlarmDecision("active", new_level, True, True)       # 升级强报
        else:
            dec = AlarmDecision("active", new_level, False, False)     # 同级/降级

        # 同级退避计数：60→120→240 封顶 300（节拍由上层取用）
        if dec.event == "active" and not dec.escalated:
            if self.last_key == (ev, new_level):
                self.repeat_n += 1
            else:
                self.repeat_n = 0
            self.last_key = (ev, new_level)
        else:
            self.repeat_n = 0
        self.prev_event, self.prev_level = dec.event, dec.level
        return dec

    @property
    def alarm_active(self):
        return self.prev_event in ("active", "recovering")
