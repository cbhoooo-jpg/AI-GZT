# -*- coding: utf-8 -*-
"""T-272 测试：次级工具轮次耗尽不得静默。

覆盖:
  A) 倒数第二轮提示：文本协议与原生 tool calls 两条路径都要注入「剩余 N 轮」提示
     （本次没体现的原因：原生分支 continue 跳过了文本分支的收尾提示 → 已在原生分支补齐）
  B) 轮次耗尽：exhaust_info 回传 exhausted/rounds/last_output，interrupt_out 写入未完成说明
  C) 「是否已提交/闭环」判定：_exhaust_closure_note 的三种口径
  D) 验收 0 败不得覆盖轮次耗尽标记（源码断言：_verified_ok 分支必须带 not _exhausted_hit）
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

import orchestrator as O  # noqa: E402
import message_context as MC  # noqa: E402

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


_TOOL_TEXT = (
    "【工具调用开始】\n"
    "工具名称:exec_cmd\n"
    "参数列表:\n"
    "cmd:echo hi\n"
    "【工具调用结束】\n"
)


def _run_case(mode_native: bool, max_rounds: int = 3):
    """用假模型跑 _call_model_with_tools，返回 (conv 内的 user 提示列表, interrupt_out, exhaust_info)。"""
    orig_stream = O._call_model_stream
    orig_exec = O._execute_tool_sync
    orig_mode = MC.get_reasoning_mode

    calls = {"n": 0}

    def fake_stream(slot, msgs, **kw):
        calls["n"] += 1
        if mode_native:
            tc = kw.get("tool_calls_out")
            if tc is not None:
                tc.append({"id": f"c{calls['n']}", "type": "function",
                           "function": {"name": "exec_cmd", "arguments": '{"cmd": "echo hi"}'}})
            return ("", "")
        return (_TOOL_TEXT, "")

    try:
        O._call_model_stream = fake_stream
        O._execute_tool_sync = lambda name, params, sid: "ok"
        if mode_native:
            MC.get_reasoning_mode = lambda slot: MC.REASONING_MODE_NATIVE
        else:
            MC.get_reasoning_mode = lambda slot: MC.REASONING_MODE_FALLBACK
        interrupts = []
        exhaust = {}
        O._call_model_with_tools(1, [{"role": "user", "content": "hi"}], "default",
                                 max_rounds=max_rounds, task_id="", kind="dev",
                                 interrupt_out=interrupts, exhaust_info=exhaust)
        return interrupts, exhaust
    finally:
        O._call_model_stream = orig_stream
        O._execute_tool_sync = orig_exec
        MC.get_reasoning_mode = orig_mode


def main():
    # A/B) 文本协议路径：轮次耗尽 + 倒数第二轮提示
    ints_t, ex_t = _run_case(False, max_rounds=3)
    check("文本路径: exhaust_info 标记耗尽", ex_t.get("exhausted") is True, ex_t)
    check("文本路径: 记录上限轮数", ex_t.get("rounds") == 3, ex_t)
    check("文本路径: interrupt_out 写入未完成说明",
          bool(ints_t) and "未完成" in ints_t[0], ints_t[:1])

    # A/B) 原生路径：轮次耗尽 + 倒数第二轮提示
    ints_n, ex_n = _run_case(True, max_rounds=3)
    check("原生路径: exhaust_info 标记耗尽", ex_n.get("exhausted") is True, ex_n)
    check("原生路径: interrupt_out 写入未完成说明",
          bool(ints_n) and "未完成" in ints_n[0], ints_n[:1])

    # A) 提示文案本身:明确写出剩余轮次
    hint = O._rounds_left_hint(3, 2)
    check("提示含『剩余 1 轮』", "剩余 1 轮" in hint, hint)
    check("提示含上限/当前轮次", "上限 3 轮" in hint and "第 2 轮" in hint, hint)

    # A) 原生分支必须补过提示（源码断言:原生 tool_message 之后紧跟 _rounds_left_hint）
    src = open(os.path.join(_ROOT, "orchestrator.py"), encoding="utf-8").read()
    i_nat = src.index("tool_message(str(_nres or \"\"), str(_ncall.get(\"id\") or \"\"), _nname))")
    tail_nat = src[i_nat:i_nat + 400]
    check("原生分支补了倒数第二轮提示", "_rounds_left_hint(total, round_no)" in tail_nat, tail_nat[:160])

    # C) 是否已提交/闭环 判定
    n_none = O._exhaust_closure_note("", "")
    check("未提交口径", "未提交/未闭环" in n_none, n_none)
    n_mention = O._exhaust_closure_note("", "已提交 @主控 请查收")
    check("含@主控 → 已提交", "已提交" in n_mention, n_mention)

    # D) 验收 0 败不得覆盖轮次耗尽标记
    check("_verified_ok 分支带 not _exhausted_hit",
          "if _interrupted and _verified_ok and not _exhausted_hit:" in src)

    # D) 通知文案：轮次耗尽专属 + 是否已提交/闭环 + 提醒重新派发
    check("耗尽通知含专属标题", "【任务未完成·工具轮次耗尽】" in src)
    check("耗尽通知含『是否已提交/闭环』", "是否已提交/闭环:" in src)
    check("耗尽通知提醒重新派发", "请主控重新派发" in src)
    check("耗尽终态 note 区分", "工具轮次耗尽(未完成)" in src)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
