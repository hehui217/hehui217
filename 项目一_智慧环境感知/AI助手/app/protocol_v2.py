# -*- coding: utf-8 -*-
"""protocol_v2：帧字段与解析（字段定义与固件协议一致，禁止改动字段名）。"""
import json

FIELDS = ("seq", "t", "h", "air", "light", "dark", "level", "alarms", "mute",
          "relay", "ver", "up", "fan", "alarm_detail")


def parse_line(line):
    """一行协议文本 → dict（仅保留白名单字段），失败返回 None。"""
    line = (line or "").strip()
    if not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict) or "seq" not in obj:
        return None
    out = {}
    for k in FIELDS:
        if k in obj:
            out[k] = obj[k]
    return out


def is_valid(frame):
    return isinstance(frame, dict) and frame.get("seq") is not None


def encode(frame):
    return json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
