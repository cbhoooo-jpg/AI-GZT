# -*- coding: utf-8 -*-
"""原生工具协议检测测试。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import tool_protocol_guard as G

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
    cases = {
        "dsml": '<｜｜DSML｜｜ invoke name="read_file">x</｜｜DSML｜｜ invoke>',
        "openai_tool_calls": '{"tool_calls":[{"function":{"name":"read_file"}}]}',
        "qwen_tool_call": '<tool_call>{"name":"exec_cmd","arguments":{}}</tool_call>',
        "claude_function_calls": '<function_calls><invoke name="read_file">',
        "llama_tool_calls": '[TOOL_CALLS] [{"name":"read_file"}]',
        "gemini_function_call": '{"functionCall":{"name":"read_file"}}',
        "generic_xml": '<function_call name="read_file">',
    }
    for fmt, txt in cases.items():
        r = G.detect_native_tool_call(txt)
        check(f"识别 {fmt}", bool(r), r)

    check("平台格式优先", G.detect_native_tool_call(
        "【工具调用开始】\n工具名称:read_file\n参数列表:\nfile_name:a\n【工具调用结束】") is None)
    check("代码块不误判", G.detect_native_tool_call(
        "示例代码：\n```js\n<tool_call>{}</tool_call>\n```\n这里只是说明") is None)
    check("正文提到 DSML 不误判", G.detect_native_tool_call("模型有时会输出 DSML 格式，这是问题。") is None)
    check("宽泛 JSON 兜底", bool(G.detect_native_tool_call('{"name":"read_file","arguments":{"file_name":"a"}}')))
    check("纠正消息含平台格式", "工具调用开始" in G.correction_message("dsml"))

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
