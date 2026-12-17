# -*- coding: utf-8 -*-
"""基础工具集单测：verify_edit / repo_probe / grep_callers / run_checks / digest_append。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import base_tools as B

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
    tmp = tempfile.mkdtemp(prefix="gzt_bt_")
    B._repo_root = lambda: tmp
    B._SNAPS = os.path.join(tmp, "snaps")
    import backup_service as _BS_T
    _BS_T.repo_root = lambda: tmp
    B._TOOL_LOGS = os.path.join(tmp, "tool_logs")

    # verify_edit
    f = os.path.join(tmp, "a.py")
    open(f, "w", encoding="utf-8").write("def a():\n    return 1\n")
    B.snapshot_before(f)
    open(f, "w", encoding="utf-8").write("def a():\n    return 2\n\ndef b():\n    return 3\n")
    r = json.loads(B.verify_edit(f))
    check("verify_edit 检出变更", r.get("changed") is True, r)
    check("verify_edit 统计增删", r.get("stats", {}).get("removed", 0) >= 1,
          r.get("stats"))
    check("verify_edit 语法检查", r.get("syntax") == "ok", r.get("syntax"))

    # 无基线
    f2 = os.path.join(tmp, "b.py")
    open(f2, "w", encoding="utf-8").write("x=1\n")
    r2 = json.loads(B.verify_edit(f2))
    # 【FIX-VERIFY-NOBASE-001】「无基线」不再是 ok:False（会被误读成校验未通过）:
    # 现返回 ok:True + baseline:False + reason:"no_baseline"，断言按新语义走。
    check("无基线返回提示",
          r2.get("ok") is True and r2.get("baseline") is False
          and r2.get("reason") == "no_baseline"
          and "基线" in str(r2.get("summary")), r2)

    # repo_probe
    os.makedirs(os.path.join(tmp, "src"), exist_ok=True)
    open(os.path.join(tmp, "src", "c.js"), "w", encoding="utf-8").write("function renderVideo(){}\n")
    rp = json.loads(B.repo_probe(tmp, "2", "renderVideo"))
    check("repo_probe 统计文件", rp.get("total", 0) >= 3, rp.get("total"))
    check("repo_probe 命中关键词", any("c.js" in m for m in rp.get("matches") or []), rp.get("matches"))

    # grep_callers
    gc = json.loads(B.grep_callers("renderVideo", tmp, ".js"))
    check("grep_callers 命中", any("c.js" in m for m in gc.get("matches") or []), gc)

    # run_checks
    rc = json.loads(B.run_checks("包含|a.py::def a", tmp))
    check("run_checks 通过", rc.get("ok") is True and rc.get("summary", "").startswith("验收 1/1"), rc)
    rc2 = json.loads(B.run_checks("包含|a.py::不存在的词", tmp))
    check("run_checks 失败可见", rc2.get("ok") is False, rc2)

    # digest_append
    d = os.path.join(tmp, "要点集.md")
    a = json.loads(B.digest_append(d, "第一条要点"))
    check("digest_append 首条", "第 1 条" in a.get("summary", ""), a)
    b = json.loads(B.digest_append(d, "第一条要点"))
    check("digest_append 去重", "重复" in b.get("summary", ""), b)
    c = json.loads(B.digest_append(d, "第二条要点"))
    check("digest_append 编号递增", "第 2 条" in c.get("summary", ""), c)

    # 写类工具返回 None 并保存快照
    open(f, "w", encoding="utf-8").write("def a():\n    return 4\n")
    out = B.dispatch("edit_file", {"file_name": f, "content": "x"})
    check("写类工具返回 None（走原链路）", out is None, out)
    _ent = _BS_T.latest_entry(f)
    check("写类工具已存快照（统一备份）", bool(_ent), _ent)


    # 模板管理器已注册（否则主控侧工具调用会被判“工具名称不合法”）
    import tool_template_manager as T
    for _n, _p in (("verify_edit", {"path": "a.js"}), ("run_tests", {"root": "."}),
                   ("repo_probe", {"pattern": "x"}), ("grep_callers", {"symbol": "f"}),
                   ("run_checks", {"expr": "文件|a.md"}),
                   ("mainline_edit", {"path": "m.md", "action": "add", "text": "x"}),
                   ("digest_append", {"path": "d.md", "text": "y"})):
        _js = T.ToolTemplateManager.generate_command(_n, _p)
        check(f"模板可生成:{_n}", bool(_js), _js)


    # 打包环境不得用 sys.executable（那是 AI_GZT.exe）
    import sys as _sys
    _old_frozen = getattr(_sys, "frozen", False)
    try:
        _sys.frozen = True
        _py = B._py_exe(tmp)
        check("打包环境不返回 exe 自身", _py != _sys.executable and (not _py or "AI_GZT.exe" not in str(_py)), _py)
    finally:
        if _old_frozen is False:
            try: del _sys.frozen
            except Exception: pass

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
