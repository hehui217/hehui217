# -*- coding: utf-8 -*-
"""ToolRegistry：证据授权表。LLM 只输出意图标记，这里检查证据后放行（铁律3）。

授权规则（先检查先拒绝）：
  FAN/LED/BUZZER:OFF  level≥2          → 拒绝 alarm_active（告警优先，给替代建议）
  FAN:OFF             sensor_error     → 拒绝
  FAN:SPEED:n         n∉0~255          → 拒绝 out_of_range
  LASER:*             任意             → 拒绝 laser_disabled
  FAN:*               硬件未接入        → pending=True（L9110 预留，到货改开关即生效）
  其余                                 → 通过
"""
from collections import namedtuple

Grant = namedtuple("Grant", ["ok", "reason", "pending", "advice"])

FAN_HARDWARE_READY = False        # 风扇硬件已移除（2026-12-06 复核）：保持"未接入"语义，语音不再提及
SENSOR_ERROR_BIT = "sensor_error"


class ToolRegistry:
    def __init__(self, fan_ready=None):
        self.fan_ready = FAN_HARDWARE_READY if fan_ready is None else fan_ready

    # ---- 单意图授权 ----
    def authorize(self, intent, snapshot=None):
        s = snapshot or {}
        level = int(s.get("level", 0) or 0)
        has_err = bool(s.get("alarms")) and \
            (int(s.get("alarms", 0) or 0) & 0x400)   # bit10 = sensor_error（固件 AL_SENSOR）
        intent = (intent or "").strip().upper()

        if intent.startswith("LASER"):
            return Grant(False, "laser_disabled", False, "激光不在我的能力范围。")

        if intent.startswith("FAN"):
            if level >= 2:
                return Grant(False, "alarm_active", False,
                             "现在有告警，散热不能停；我把它调低一档行不行？")
            if has_err:
                return Grant(False, "sensor_error", False,
                             "传感器在读错误，风扇先别动。")
            m = intent.split(":")
            if intent.startswith("FAN:SPEED"):
                try:
                    n = int(m[-1])
                    if not 0 <= n <= 255:
                        raise ValueError
                except (ValueError, IndexError):
                    return Grant(False, "out_of_range", False,
                                 "转速要给 0 到 255 的数。")
            if not self.fan_ready:               # 硬件开关放最后：逻辑先审
                return Grant(False, "pending", True,
                             "风扇驱动板还没到货，先给我记着。")
            return Grant(True, "ok", False, None)

        if intent in ("LED:OFF", "BUZZER:OFF") and level >= 2:
            return Grant(False, "alarm_active", False,
                         "告警期间这路是自动的，手动关不掉。")

        return Grant(True, "ok", False, None)

    # ---- 多意图顺序授权（场景编排用）----
    def authorize_all(self, intents, snapshot=None):
        return [self.authorize(i, snapshot) for i in intents]
