# -*- coding: utf-8 -*-
"""scenes：场景快捷指令编排（代码写死顺序，LLM 不参与编排）。

动作统一走 ToolRegistry 授权；被拒动作跳过并在结果里说明。
"""
SCENES = {
    "sleep": ["LED:OFF", "BUZZER:OFF"],
    "ventilate": ["LED:ON"],
    "emergency": ["LED:ON", "BUZZER:BEEP:3000"],
}
SCENE_WORDS = {"睡觉": "sleep", "晚安": "sleep", "亮堂": "ventilate",
               "开灯": "ventilate", "紧急": "emergency", "危险": "emergency"}


def match_scene(text):
    t = (text or "").strip()
    for w, name in SCENE_WORDS.items():
        if w in t:
            return name
    return None


def run_scene(name, registry, executor, snapshot=None):
    """按序执行场景：返回 [(intent, Grant, result_or_None), ...]。

    executor(intent) 由 service 注入（真正落到设备），授权不通过则跳过。
    """
    out = []
    for intent in SCENES.get(name, []):
        g = registry.authorize(intent, snapshot)
        result = executor(intent) if g.ok else None
        out.append((intent, g, result))
    return out
