# -*- coding: utf-8 -*-
"""T-206 原生工具协议测试：native schema 的 required 生成 + 原生模式系统提示只保留一套协议。"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import native_tools as nt
import api_server  # noqa: F401  先导入 api_server，避免 api_chat 循环导入
import api_chat as ac

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    # 1) _parse_sig 区分必填/可选
    check("_parse_sig 必填/可选",
          nt._parse_sig("file_name, start_line?, end_line?") ==
          [("file_name", True), ("start_line", False), ("end_line", False)])
    check("_parse_sig 空签名", nt._parse_sig("") == [])
    check("_parse_sig 单必填", nt._parse_sig("cmd") == [("cmd", True)])

    # 2) build_native_tools 的 required
    tools = nt.build_native_tools(1)
    by_name = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    check("read_file required", by_name["read_file"]["required"] == ["file_name"], by_name["read_file"]["required"])
    check("exec_cmd required", by_name["exec_cmd"]["required"] == ["cmd"], by_name["exec_cmd"]["required"])
    check("mainline_edit required", by_name["mainline_edit"]["required"] == ["path", "action"],
          by_name["mainline_edit"]["required"])
    check("required 是 properties 子集",
          all(set(p["required"]) <= set(p["properties"]) for p in by_name.values()))

    # 3) 原生模式改写固定提示
    models = json.load(open(os.path.join(_ROOT, "models_config.json"), encoding="utf-8"))["models"]
    src = next((m.get("fixed_prompt_1") or "" for m in models if (m.get("fixed_prompt_1") or "").strip()), "")
    check("存在 fixed_prompt_1", bool(src))
    out = ac._adapt_fixed_prompt_for_native(src)
    check("L1 文本协议段已移除", "## L1 调用格式（照抄" not in out)
    check("L1 换成原生协议", "## L1 调用格式（API tools 原生 tool calls" in out)
    check("不再教模型输出文本块", "第二行:工具名称:" not in out and "末行:【工具调用结束】" not in out)
    for rule in ("禁止正文写任何", "禁自行拼接 JSON", "不得在思考内容里写出调用结构本身",
                 "必填参数不全不许发", "一次回复只处理一个功能链"):
        check(f"保留规则 {rule}", rule in out)
    check("旧句「不支持任何原生工具协议」已改写", "不支持任何原生工具协议" not in out)
    check("其它章节保留", all(k in out for k in ("## L2 工具清单", "## L4 场景规则",
                                                "## L5 失败与兜底", "## L6 禁止项",
                                                "## 附录 A", "## 附录 B")))
    check("原始配置文本未被就地改动", "## L1 调用格式（照抄" in src)

    # 4) fallback_text（非原生）路径不调用改写，空/无协议段原样返回
    check("空串安全", ac._adapt_fixed_prompt_for_native("") == "")
    check("无协议段文本原样返回", ac._adapt_fixed_prompt_for_native("abc\ndef") == "abc\ndef")

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
