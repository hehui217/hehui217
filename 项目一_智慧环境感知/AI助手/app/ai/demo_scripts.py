# -*- coding: utf-8 -*-
"""demo_scripts：脚本写在代码里，LLM 不参与编排（铁律4）。

条目 = (句子, 动作意图或 None, 停半拍秒数)；动作一律过 ToolRegistry 授权。
"""

# 功能1：能力自述 + 现场演示（两连动作；风扇硬件移除后不再提及）
INTRO_SCRIPT = [
    ("我叫小毛，你的专属环境看护助手。", None, 0.4),
    ("我能控制灯光。", "LED:ON", 0.4),
    ("能让你听到报警。", "BUZZER:BEEP:1000", 0.6),
    ("想知道环境怎么样，随时问我。", None, 0.0),
]
INTRO_CLEANUP = ["LED:OFF", "BUZZER:OFF"]

# 功能2：一键系统自检（串口/温湿度/空气/TTS/本地模型/灯光动作测试）
SELFCHECK_SCRIPT = [
    ("先检查串口。", None, 0.2),
    ("再看看温湿度。", None, 0.2),
    ("空气质量也看一眼。", None, 0.2),
    ("试试语音合成。", None, 0.2),
    ("本地模型也热个身。", None, 0.2),
    ("最后动一下灯。", "LED:ON", 0.4),
]
SELFCHECK_CLEANUP = ["LED:OFF"]
