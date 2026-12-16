# -*- coding: utf-8 -*-
"""asr：语音识别（D9 委派壳——实现暂居引擎 listen/流式识别）。"""


class ASR:
    def __init__(self, engine):
        self.engine = engine

    def listen(self, *a, **k):
        return self.engine.listen(*a, **k)

    @property
    def ready(self):
        try:
            return bool(self.engine.asr_ready)
        except Exception:
            return False
