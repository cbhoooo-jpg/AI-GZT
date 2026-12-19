# -*- coding: utf-8 -*-
"""流式输出重复/思考循环的轻量检测。

只观察生成文本尾部，避免每收到一个 chunk 都扫描整段历史。
这里检测的是模型输出的退化重复（例如「】】】】……」），不是代码层循环。
"""
from typing import Any, Dict, Optional


def detect_repetition(text: Any, source: str = "content") -> Optional[Dict[str, Any]]:
    """检测文本尾部的明显重复，返回原因；正常文本返回 None。

    阈值刻意留得较高，优先覆盖这次出现的「】】】……」类退化，避免把代码、
    表格、JSON 中正常的连续括号或分隔符误判为循环。
    """
    raw = str(text or "")
    if len(raw) < 120:
        return None
    tail = raw[-2000:]
    if len(tail) < 120:
        return None

    # 1) 单字符长串：思考模型跑偏时最常见（】、*、-、空格等）。
    _last = tail[-1]
    _run = 1
    for _ch in reversed(tail[:-1]):
        if _ch != _last:
            break
        _run += 1
    _char_threshold = 80 if source == "reasoning" else 160
    if _run >= _char_threshold:
        return {
            "source": source,
            "kind": "char_run",
            "char": _last,
            "count": _run,
        }

    # 2) 短模式循环：至少重复 30 次，且覆盖足够长的尾部（避免把测试数据、
    #    正常重复的表格/代码片段误判为退化循环）。
    _min_repeats = 30
    _min_span = 300
    _period_max = 64
    for _period in range(2, _period_max + 1):
        if len(tail) < _period * _min_repeats:
            continue
        _block = tail[-_period:]
        if not _block.strip():
            continue
        _count = 1
        _idx = len(tail) - _period
        while _idx - _period >= 0 and tail[_idx - _period:_idx] == _block:
            _count += 1
            _idx -= _period
        if _count >= _min_repeats and _count * _period >= _min_span:
            return {
                "source": source,
                "kind": "pattern_repeat",
                "pattern": _block,
                "count": _count,
                "period": _period,
            }
    return None
