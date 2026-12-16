# -*- coding: utf-8 -*-
"""让 pytest 直接 import src 下的工程模块（归档版路径自适配）。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "AI助手")
VENDOR = os.environ.get("XIAOMAO_VENDOR", os.path.join(SRC, "vendor"))

for p in (SRC, VENDOR):
    if p and os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

# 无窗口/默认音频驱动缺失时，固定 SDL 后端避免测试卡住
os.environ.setdefault("SDL_AUDIODRIVER", "directsound")
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
