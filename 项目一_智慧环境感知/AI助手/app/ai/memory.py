# -*- coding: utf-8 -*-
"""memory：用户画像记忆（D9 委派壳——实现暂居引擎 Memory/sqlite）。"""


class MemoryStore:
    def __init__(self, engine):
        self._mem = engine.memory

    def user_name(self):
        return self._mem.get("_user_name")

    def prefer(self):
        return self._mem.get("_prefer")

    def recent(self):
        return self._mem.get("_recent")

    def remember_topic(self, text):
        return self._mem.remember_topic(text)
