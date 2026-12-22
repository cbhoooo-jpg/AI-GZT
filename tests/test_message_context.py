# -*- coding: utf-8 -*-
"""Shared reasoning/tool message transport tests."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import message_context as m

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
    check("默认模式为 fallback", m.normalize_reasoning_mode(None) == m.REASONING_MODE_FALLBACK)
    check("native 模式保留", m.normalize_reasoning_mode("deepseek_native") == m.REASONING_MODE_NATIVE)
    check("未知模式回退", m.normalize_reasoning_mode("bad") == m.REASONING_MODE_FALLBACK)

    native = m.assistant_message("final", "thought", [{"id": "c1"}], m.REASONING_MODE_NATIVE)
    check("native 内部保留 reasoning", native.get("reasoning") == "thought")
    check("native 内部保留 tool_calls", bool(native.get("tool_calls")))
    fallback = m.assistant_message("final", "thought", [{"id": "c1"}], m.REASONING_MODE_FALLBACK)
    check("fallback 不保留 reasoning", "reasoning" not in fallback)

    msgs = [native, m.tool_message("ok", "c1", "read")]
    wire_n = m.to_provider_messages(msgs, m.REASONING_MODE_NATIVE)
    check("native 转 reasoning_content", wire_n[0].get("reasoning_content") == "thought")
    check("native 工具消息保留", wire_n[1].get("role") == "tool")
    wire_f = m.to_provider_messages(msgs, m.REASONING_MODE_FALLBACK)
    check("fallback 剥离 reasoning_content", "reasoning_content" not in wire_f[0])
    check("fallback 剥离 tool_calls", "tool_calls" not in wire_f[0])
    check("fallback 降级 tool 消息", wire_f[1].get("role") == "user")

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
