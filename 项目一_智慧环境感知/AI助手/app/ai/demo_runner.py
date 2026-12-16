# -*- coding: utf-8 -*-
"""DemoRunner：逐句串行——播一句 → 执行动作 → 停半拍 → 下一句。

每步检查 stop_event；动作一律过 ToolRegistry（铁律4）；finally 清理。
告警态下风扇/蜂鸣器被拒、LED 放行——授权真实生效本身成为演示点。
"""


class DemoRunner:
    def __init__(self, registry, say, executor, log=None):
        self.registry = registry      # ToolRegistry
        self.say = say                # callable(text)  播一句
        self.executor = executor      # callable(intent) 执行动作（已授权才调）
        self.log = log or (lambda msg: None)

    def run(self, script, cleanup, snapshot=None, stop_event=None,
            intro_note=None):
        """返回 (transcript, actions, rejected)；transcript 是完整讲稿。"""
        transcript, actions, rejected = [], [], []
        if intro_note:
            self.say(intro_note)
            transcript.append(intro_note)
        try:
            for sentence, intent, pause in script:
                if stop_event is not None and stop_event.is_set():
                    self.log("演示被打断")
                    break
                self.say(sentence)
                transcript.append(sentence)
                if intent:
                    g = self.registry.authorize(intent, snapshot)
                    if g.ok:
                        self.executor(intent)
                        actions.append(intent)
                    else:
                        rejected.append((intent, g.reason))
                        self.log(f"演示动作被拒 {intent}：{g.reason}")
                        if g.reason in ("alarm_active", "pending"):
                            note = ("告警期间演示受限，"
                                    if g.reason == "alarm_active" else
                                    "这个设备还没接入，")
                            tip = (sentence + note + g.advice
                                   if g.advice else sentence)
                            self.say(note + (g.advice or ""))
                            transcript.append(note + (g.advice or ""))
                if pause:
                    if stop_event is not None:
                        stop_event.wait(pause)
                    else:
                        import time
                        time.sleep(pause)
        finally:
            for intent in cleanup:               # 无论是否打断都清理
                g = self.registry.authorize(intent, snapshot)
                if g.ok:
                    try:
                        self.executor(intent)
                        actions.append(intent)
                    except Exception as e:       # 清理失败只记录
                        self.log(f"清理动作失败 {intent}：{e}")
        return transcript, actions, rejected
