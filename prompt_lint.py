# -*- coding: utf-8 -*-
"""提示词冲突检查（2026-12-06）

背景：主控曾同时看到「一次只派一个角色」和「一轮可多张」，自我纠结导致拆卡犹豫。
这类矛盾靠人眼发现太偶然，做成打包前扫描：命中已知冲突短语对就告警。

用法：
  python prompt_lint.py [目录]          # 扫描 .md，打印告警，退出码 0
  python prompt_lint.py [目录] --strict # 有告警时退出码 1
"""
import os
import re
import sys

# (名称, 短语A, 短语B, 说明)
CONFLICT_RULES = [
    ("派发数量", r"只派一个角色|一次只派一个角色|一次只处理一个角色",
     r"一轮可多张|同轮可派多张|可同轮多张|一次派完三卡",
     "「只派一个角色」与「同轮多张」互斥：统一为『一轮可多张、同一角色最多一张、跨角色用依赖串联』"),
    ("并行口径", r"不许并行|禁止并行|不许同时",
     r"同轮可派多张|一轮可多张",
     "「不许并行」与「同轮多张」互斥：同轮多张≠并行，需写明『不同角色用依赖串联，不算并行』"),
    ("确认频次", r"每步都要确认|逐步确认|每轮确认",
     r"不请示|自主执行|确认一次",
     "「每步确认」与「确认一次后自主执行」互斥"),
    ("前端门禁", r"功能卡必须有链路|缺前端证据会拒绝",
     r"功能卡可直接派|不需要前端断言",
     "「功能卡必须带前端证据」与「可直接派」互斥"),
]

_PROMPT_DIR_DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "项目文档", "提示词设计")


def scan_text(text: str, name: str = "") -> list:
    warnings = []
    for rule_name, pat_a, pat_b, msg in CONFLICT_RULES:
        a = re.search(pat_a, text)
        b = re.search(pat_b, text)
        if a and b:
            warnings.append({
                "rule": rule_name,
                "file": name,
                "hit_a": a.group(0),
                "hit_b": b.group(0),
                "message": msg,
            })
    return warnings


def scan_dir(path: str) -> list:
    out = []
    if not os.path.isdir(path):
        return out
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(".md"):
            continue
        fp = os.path.join(path, fn)
        try:
            with open(fp, encoding="utf-8") as f:
                text = f.read()
        except Exception:
            continue
        out.extend(scan_text(text, fn))
    return out


def main(argv):
    path = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else _PROMPT_DIR_DEFAULT
    strict = "--strict" in argv
    if not os.path.isdir(path):
        print(f"[PromptLint] 目录不存在，跳过：{path}")
        return 0
    warnings = scan_dir(path)
    if not warnings:
        print(f"[PromptLint] 未发现冲突短语（{path}）")
        return 0
    print(f"[PromptLint] 发现 {len(warnings)} 处潜在冲突：")
    for w in warnings:
        print(f"  ⚠️ {w['file']} | {w['rule']} | A={w['hit_a']} B={w['hit_b']}")
        print(f"     {w['message']}")
    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
