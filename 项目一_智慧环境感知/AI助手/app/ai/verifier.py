# -*- coding: utf-8 -*-
"""Verifier：数字安全两档制集中化。

档位：
  纠偏档 |n-s|≤1.0：原位改写为快照真值；
  丢弃档：整句丢弃；
  全部被丢 → 模板兜底，used_fallback=True，且兜底问答不写入历史（铁律2配套）。
"""
import re

_FACT_WORDS = re.compile(r"温度|湿度|空气|光照|正常|舒适|超标|告警|注意|偏冷|偏热|偏干|偏潮|很好|异常")

_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100}


def _cn_int(text):
    """中文整数→int（支持十/百进位：「二十五」=25）。"""
    total, section, num = 0, 0, 0
    for ch in text:
        if ch in _CN_NUM:
            num = _CN_NUM[ch]
        elif ch in _CN_UNIT:
            u = _CN_UNIT[ch]
            if num == 0:
                num = 1
            section += num * u
            num = 0
    return total + section + num


class Verifier:
    """对播报/告警回答做数字校验与纠偏；闲聊不校验数字。"""

    def __init__(self, band=1.0):
        self.band = float(band)

    # ---- 数字抽取 ----
    def _numbers(self, text):
        nums = [float(x) for x in re.findall(r"\d+\.\d+|\d+", text or "")]
        return nums

    def _cn_number(self, text):
        """抽取「二十五点三」这类中文数字，转 float；无则 None。"""
        m = re.search(r"([零一二两三四五六七八九十百]+)点([零一二两三四五六七八九]+)",
                      text or "")
        if not m:
            return None
        frac = "".join(str(_CN_NUM.get(c, 0)) for c in m.group(2))
        return float(f"{_cn_int(m.group(1))}.{frac}")

    # ---- 两档制 ----
    def check(self, answer, snapshot, allow=None):
        """返回 (ok, corrected_or_None, bad_numbers)。

        纠偏档 |n-s|≤1.0：原位改写为快照真值；
        丢弃档：整句丢弃（bad_numbers 记录违例数字）；
        allow：额外白名单（引擎结论 ∪ 当轮检索条目），命中即放行、不纠偏。
        """
        s = snapshot or {}
        targets = []
        for k in ("t", "h", "air", "light"):
            v = s.get(k)
            if isinstance(v, (int, float)):
                targets.append(float(v))
        extra = []
        for a in (allow or []):
            try:
                extra.append(float(a))
            except (TypeError, ValueError):
                pass
        bad, fixed = [], answer
        pool = self._numbers(answer)
        cn = self._cn_number(answer)
        if cn is not None:
            pool.append(cn)
        for n in pool:
            if any(abs(n - e) < 1e-9 for e in extra):
                continue
            hit = None
            for t in targets:
                if abs(n - t) <= self.band:      # 纠偏档：原位改写
                    hit = t
                    if abs(n - t) > 1e-9:
                        fixed = fixed.replace(self._fmt(n), self._fmt(t), 1)
                    break
            if hit is None:
                bad.append(n)
        return (len(bad) == 0), (fixed if len(bad) == 0 else None), bad

    def is_degenerate(self, answer, mode="broadcast"):
        """播报质量门：无数字、无事实词、或谎称没数据都视为退化。

        mode="comfort"：舒适度建议允许不报数字，但仍要求出现事实词。
        """
        a = (answer or "").strip()
        if not a or "没收到设备数据" in a or "数据断" in a:
            return True
        core = re.sub(r"[^\w]", "", a)
        if len(core) < 6:
            return True
        if mode not in ("broadcast", "comfort"):
            return False
        has_num = bool(re.search(r"\d", a))
        has_fact = bool(_FACT_WORDS.search(a))
        if mode == "comfort":
            return not has_fact
        return not (has_num and has_fact)

    def fallback(self, engine, sensors):
        """模板兜底（事实永远可用）；used_fallback=True 表示不写历史。"""
        try:
            return engine.template_answer(sensors or {}, speech=True), True
        except Exception:
            return "暂时读不到环境数据。", True

    @staticmethod
    def _fmt(n):
        f = float(n)
        return f"{f:.1f}".rstrip("0").rstrip(".") if f == int(f) else f"{f:.1f}"
