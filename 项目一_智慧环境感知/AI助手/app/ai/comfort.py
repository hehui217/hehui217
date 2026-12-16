# -*- coding: utf-8 -*-
"""comfort：环境舒适度规则引擎 + 本地知识库检索（BM25）。

职责边界（AGENTS.md）：
- 事实与结论由规则计算（温/湿/空气/光照 + 组合），LLM 只负责组织语言；
- KB 条目按 flags 过滤后做 BM25 排序，为建议提供解释性依据；
- 数字白名单 = 快照 ∪ 引擎结论 ∪ 当轮检索条目，由调用方交给 Verifier。
"""
import json
import math
import os
import re

_KB_DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "kb", "env_kb.jsonl")

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def judge_comfort(sensors):
    """规则判定：返回 {items, flags, tips, summary, ok}。"""
    s = sensors or {}
    items, flags, tips = [], [], []

    def add_tip(text, *tags):
        tips.append({"text": text, "tags": list(tags)})

    t = _num(s.get("t"))
    if t is not None:
        if t < 18:
            level, word = "cold", "偏冷"
            add_tip("温度偏冷，先加件外套或关窗保温。", "temp_cold")
        elif t <= 26:
            level, word = "ok", "舒适"
        elif t <= 30:
            level, word = "warm", "偏热"
            add_tip("有点热，开窗通风或用风扇促进空气流动。", "temp_warm")
        else:
            level, word = "hot", "很热"
            add_tip("温度偏高，建议开风扇或空调降温。", "temp_hot")
        flags.append(f"temp_{level}")
        items.append({"key": "temp", "label": "温度", "value": t,
                      "unit": "℃", "level": level, "word": word})

    h = _num(s.get("h"))
    if h is not None:
        if h < 30:
            level, word = "dry", "干燥"
            add_tip("空气干燥，可用加湿器或在室内放一盆水。", "humi_dry")
        elif h < 40:
            level, word = "dry", "偏干"
            add_tip("湿度略低，注意补水和皮肤保湿。", "humi_dry")
        elif h <= 60:
            level, word = "ok", "舒适"
        elif h < 70:
            level, word = "high", "偏潮"
            add_tip("湿度偏高，适时开窗通风或开启除湿。", "humi_high")
        else:
            level, word = "wet", "潮湿"
            add_tip("湿度很高，建议除湿并检查墙角是否发霉。", "humi_wet")
        flags.append(f"humi_{level}")
        items.append({"key": "humi", "label": "湿度", "value": h,
                      "unit": "%", "level": level, "word": word})

    air = _num(s.get("air"))
    if air is not None:
        if air < 500:
            level, word = "good", "很好"
        elif air < 700:
            level, word = "fair", "一般"
            add_tip("空气质量一般，开窗对流十分钟会更好。", "air_fair")
        elif air < 900:
            level, word = "bad", "偏差"
            add_tip("空气质量偏差，开窗通风并减少油烟香薰。", "air_bad")
        else:
            level, word = "worse", "很差"
            add_tip("空气质量很差，关窗并开启净化设备。", "air_worse")
        flags.append(f"air_{level}")
        items.append({"key": "air", "label": "空气质量", "value": air,
                      "unit": "", "level": level, "word": word})

    light = _num(s.get("light"))
    if light is not None:
        if light >= 700:
            level, word = "dark", "太暗"
            add_tip("环境光线太暗，建议开灯。", "light_dark")
        elif light >= 200:
            level, word = "ok", "够亮"
        else:
            level, word = "dim", "偏暗"
            add_tip("光线偏暗，可以开灯保护视力。", "light_dim")
        flags.append(f"light_{level}")
        items.append({"key": "light", "label": "光照", "value": light,
                      "unit": "", "level": level, "word": word})

    fset = set(flags)
    if fset & {"temp_warm", "temp_hot"} and fset & {"humi_high", "humi_wet"}:
        flags.append("combo_muggy")
        add_tip("闷热时先通风再降温，单开风扇可能只是搅动湿热空气。",
                "combo_muggy")
    if fset & {"humi_high", "humi_wet"} and fset & {"air_bad", "air_worse"}:
        flags.append("combo_mold")
        add_tip("潮湿叠加空气差容易霉变，通风和除湿要同时做。",
                "combo_mold")
    if "temp_cold" in fset and fset & {"humi_high", "humi_wet"}:
        flags.append("combo_dampcold")
        add_tip("湿冷比干冷更难受，保暖的同时注意除湿。",
                "combo_dampcold")

    summary = "；".join(
        f"{i['label']}{i['value']:.1f}{i['unit']}[{i['word']}]"
        for i in items)
    return {"items": items, "flags": flags, "tips": tips,
            "summary": summary, "ok": bool(items)}


class EnvKB:
    """环境知识库：jsonl 条目 + flags 过滤 + BM25 排序。"""

    def __init__(self, path=None, log=None):
        self.path = path or _KB_DEFAULT
        self._log = log or (lambda _m: None)
        self.entries = self._load()
        self._tokens = [self._tokenize(self._doc_text(e)) for e in self.entries]
        self._avg_len = (sum(len(t) for t in self._tokens) / len(self._tokens)
                         if self._tokens else 1.0)
        self._df = {}
        for toks in self._tokens:
            for w in set(toks):
                self._df[w] = self._df.get(w, 0) + 1

    def _load(self):
        items = []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(d, dict) and d.get("text"):
                        items.append(d)
        except Exception as e:
            self._log(f"环境知识库不可用：{e}")
        return items

    @staticmethod
    def _doc_text(e):
        return " ".join([str(e.get("title", "")), str(e.get("text", "")),
                         " ".join(e.get("tags") or [])])

    @staticmethod
    def _tokenize(text):
        text = str(text or "")
        try:
            import jieba
            toks = [t.strip() for t in jieba.lcut(text) if t.strip()]
        except Exception:
            toks = re.findall(r"[\u4e00-\u9fff]{2}|[A-Za-z0-9]+", text)
        return [t.lower() for t in toks
                if re.search(r"[\w\u4e00-\u9fff]", t)]

    def retrieve(self, flags, query="", top_k=3, boost_query=""):
        """按 flags 硬过滤（general 常驻），再按 BM25 取前 top_k。

        boost_query=用户原话，额外加权：保证用户直接问的主题（如空调度数）
        能排进前 top_k，不被传感器摘要里的通用词挤掉。
        """
        if not self.entries:
            return []
        fset = set(flags or [])
        q = self._tokenize(query)
        bq = self._tokenize(boost_query)
        scored = []
        for i, e in enumerate(self.entries):
            tags = set(e.get("tags") or [])
            if fset:
                if not (tags & fset) and "general" not in tags:
                    continue
            elif "general" not in tags:
                continue
            score = self._bm25(i, q)
            if bq:
                score += 0.6 * self._bm25(i, bq)
            if tags & fset:
                score += 0.05
            scored.append((score, e))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _s, e in scored[:max(1, int(top_k))]]

    def _bm25(self, idx, q_tokens, k1=1.5, b=0.75):
        doc = self._tokens[idx]
        if not doc:
            return 0.0
        n = len(self.entries)
        dl = len(doc)
        count = {}
        for w in doc:
            count[w] = count.get(w, 0) + 1
        score = 0.0
        for w in set(q_tokens):
            df = self._df.get(w, 0)
            if not df:
                continue
            idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            tf = count.get(w, 0)
            if tf:
                score += idf * tf * (k1 + 1) / (
                    tf + k1 * (1 - b + b * dl / self._avg_len))
        return score


def _numbers_of(text):
    out = []
    for x in _NUM_RE.findall(str(text or "")):
        try:
            out.append(float(x))
        except ValueError:
            pass
    return out


def entry_numbers(entries):
    """检索条目中出现过的数字（Verifier 白名单的一部分）。"""
    out = []
    for e in entries or []:
        out.extend(_numbers_of(e.get("title", "")))
        out.extend(_numbers_of(e.get("text", "")))
    return out


def build_context(sensors, user_text="", kb=None, top_k=3):
    """给 Worker 的舒适度上下文：结论 + 规则建议 + 检索条目 + 数字白名单。"""
    verdict = judge_comfort(sensors)
    entries = []
    if kb is not None:
        query = " ".join([user_text or "", verdict["summary"],
                          " ".join(t["text"] for t in verdict["tips"])])
        try:
            entries = kb.retrieve(verdict["flags"], query, top_k=top_k,
                                  boost_query=user_text)
        except Exception:
            entries = []
    lines = ["【舒适度结论】" + (verdict["summary"] or "暂无数据")]
    if verdict["tips"]:
        lines.append("【规则建议】" + "；".join(t["text"] for t in verdict["tips"]))
    if entries:
        lines.append("【环境知识库·仅作解释，不得编造】")
        for e in entries:
            lines.append(f"- {e.get('title', '')}：{e.get('text', '')}")
    allowed = _numbers_of(verdict["summary"])
    for t in verdict["tips"]:
        allowed.extend(_numbers_of(t["text"]))
    allowed.extend(entry_numbers(entries))
    return {"verdict": verdict, "entries": entries,
            "block": "\n".join(lines), "allowed": allowed}
