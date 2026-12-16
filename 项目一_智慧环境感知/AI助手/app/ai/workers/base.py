# -*- coding: utf-8 -*-
"""Worker 基类：每类 Worker 声明自己的历史窗与上下文策略（铁律2）。"""


class Worker:
    name = "base"
    history_window = 0          # 0 = 不带任何历史
    tools_allowed = ()
    snapshot = False            # 是否携带传感器快照

    def __init__(self, prompts):
        self.prompts = prompts

    def system_prompt(self, ctx):
        return self.prompts.get(self.name, "")

    def history_slice(self, history):
        """history_window=None 表示 Worker 不持有历史；int 表示取尾部 N 条。"""
        if self.history_window is None or not history:
            return []
        return list(history[-self.history_window:])

    def user_message(self, text, ctx):
        raise NotImplementedError
