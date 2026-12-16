# -*- coding: utf-8 -*-
"""tts_pipeline：语音合成管线（D9 委派壳——实现暂居引擎 Speaker/MiMo 链）。"""


class TTSPipeline:
    """对引擎 Speaker 的门面：speak / stop / 可用性。"""

    def __init__(self, engine):
        self.engine = engine

    def speak(self, text, wait_playback=False):
        sp = self.engine.speaker
        return sp.speak(text, wait_playback=wait_playback)

    def stop(self):
        try:
            self.engine.speaker.stop_event.set()
        except Exception:
            pass

    @property
    def available(self):
        return bool(getattr(self.engine, "tts_enabled", True))
