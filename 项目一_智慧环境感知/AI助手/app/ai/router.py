# -*- coding: utf-8 -*-
"""Router：只分类，不执行，不碰历史（铁律1）。

输出 RouteResult(mode, subtype, confidence, mood_alert, reason)。
规则优先级（先命中先赢）：
  1 你是谁/能干什么/介绍一下      → demo/intro
  2 自检/检查系统/系统状态        → demo/selfcheck
  3 告警态 + 数据关键词           → alarm
  4 控制动词（开/关/唱/睡觉/通风）→ control
  5 数据关键词（温度/空气/哪里/提醒）→ broadcast
  6 闲聊特征（讲笑话/在吗/猜猜）  → chat
  7 纯语气词/无实义               → chat + low（降级"没太听明白"）
  8 其余未命中                    → chat（按普通闲聊，不再一律拒答）
"""
import re
from collections import namedtuple

RouteResult = namedtuple("RouteResult",
                         ["mode", "subtype", "confidence", "mood_alert", "reason"])

_DEMO_INTRO = re.compile(r"你是谁|你叫什么|介绍一下|能干什[么嘛]|会什么|能做什么|有什么功能|你是什么|你哪位")
_DEMO_SELFCHECK = re.compile(r"自检|体检|自我检查|检查.{0,3}系统|系统.{0,3}(状态|情况|怎么样)")
_ALARM_HINTS = ("温度", "湿度", "空气", "光照", "超标", "告警", "报警", "危险", "数值")
_CONTROL_WORDS = re.compile(
    r"开灯|关灯|打开|关闭|关掉|开一下|关一下|点亮|熄灯|唱|来一首|点歌|放歌|听歌|睡觉|通.{0,2}风|闪一闪|响一下|测试蜂鸣|安静")
_BROADCAST_WORDS = re.compile(
    r"温度|湿度|空气|光照|环境|传感器|多少度|超标|告警|报警|危险|哪里|提醒|注意|正常吗"
    r"|(现在|当前|实时|房间|屋里).{0,6}(怎么样|如何|情况)")
_CHAT_WORDS = re.compile(r"笑话|在吗|猜猜|你觉得|喜欢|无聊|聊天|爱我|帅|美女|唱歌给你听|讲个|说说你自己")
_FILLER_CH = re.compile(r"[嗯呃啊哦噢额唔哈嘿咦嗬\s，。！？、,.!?~…·]")
_FILLER_WORD = re.compile(r"这个|那个|就是|然后|反正|其实|怎么说|什么|啥")


def _is_gibberish(t):
    """纯语气词/无实义输入判为听不懂；正常短句不判。"""
    core = _FILLER_WORD.sub("", _FILLER_CH.sub("", t or ""))
    return len(core) < 2
_STOP_WORDS = re.compile(r"^(停|停止|别唱了|别说了|安静|闭嘴)[吧呀啊呢嘛]?$")


class Router:
    """纯函数式路由：route(text, alarm_active) -> RouteResult。"""

    def route(self, text, alarm_active=False):
        t = (text or "").strip()
        if not t:
            return RouteResult("chat", "low", 0.2, False, "空输入降级为闲聊")

        # 优先级 1/2：演示与自检（能力自述、一键自检）
        if _DEMO_INTRO.search(t):
            return RouteResult("demo", "intro", 0.95, False, "命中能力自述")
        if _DEMO_SELFCHECK.search(t):
            return RouteResult("demo", "selfcheck", 0.95, False, "命中系统自检")

        # 优先级 3：告警态 + 数据关键词 → 告警应答
        if alarm_active and any(w in t for w in _ALARM_HINTS):
            return RouteResult("alarm", None, 0.9, True, "告警态+数据关键词")

        # 优先级 4：控制动词
        if _CONTROL_WORDS.search(t) and not _CHAT_WORDS.search(t):
            return RouteResult("control", None, 0.85, False, "命中控制动词")

        # 优先级 5：数据关键词 → 播报
        if _BROADCAST_WORDS.search(t):
            return RouteResult("broadcast", None, 0.8, alarm_active,
                               "命中数据关键词")

        # 优先级 6：闲聊特征
        if _CHAT_WORDS.search(t):
            return RouteResult("chat", None, 0.75, alarm_active, "命中闲聊特征")

        # 优先级 7：真听不懂（纯语气词/无实义）→ 低置信度，降级话术
        if _is_gibberish(t):
            return RouteResult("chat", "low", 0.35, alarm_active,
                               "无实义输入，降级闲聊")

        # 优先级 8：其余未命中 → 按普通闲聊（真人说话很少落在固定词表里）
        return RouteResult("chat", None, 0.6, alarm_active, "未命中词表，按普通闲聊")
