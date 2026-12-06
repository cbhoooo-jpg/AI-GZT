# -*- coding: utf-8 -*-
"""验收器扩展断言单测（2026-12-04 验收质量专项）"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import verifier as V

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
    d = tempfile.mkdtemp(prefix="gzt_vf_")
    main_md = os.path.join(d, "主线.md")
    arc_md = os.path.join(d, "归档.md")
    with open(main_md, "w", encoding="utf-8") as f:
        f.write("一、目标\nT-1 完成任务\nT-2 待办\n")
    with open(arc_md, "wb") as f:   # 二进制写入真正的 CRLF，避免文本模式二次转换
        f.write("一、目标\r\nT-1 完成任务\r\nT-2 待办\r\n".encode("utf-8"))
    os.makedirs(os.path.join(d, "sub"), exist_ok=True)
    with open(os.path.join(d, "sub", "x.bak_1"), "w", encoding="utf-8") as f:
        f.write("bak")

    def one(expr):
        return V.run(V.parse_assertions(expr), d)

    r = one("文件|主线.md")
    check("file 通过", r["passed"] == 1)

    r = one("不包含|主线.md::T-9")
    check("not_contains 通过", r["passed"] == 1, r)

    r = one("不包含|主线.md::T-1")
    check("not_contains 失败", r["failed"] == 1, r)

    r = one("计数|主线.md::T-::2")
    check("count 通过(2次)", r["passed"] == 1, r)

    r = one("计数|主线.md::T-::0")
    check("count 失败(期望0实际2)", r["failed"] == 1, r)

    r = one("行数|主线.md::3")
    check("lines 通过", r["passed"] == 1, r)

    r = one("行数|主线.md::9")
    check("lines 失败", r["failed"] == 1, r)

    r = one("一致|主线.md::归档.md")
    check("same 忽略换行差异", r["passed"] == 1, r)

    r = one("无文件|.::**/*.bak_*")
    check("no_files 命中应失败", r["failed"] == 1, r)

    r = one("无文件|.::*.none")
    check("no_files 无命中应通过", r["passed"] == 1, r)

    r = one("无文件|不存在目录::*")
    check("no_files 目录不存在算失败", r["failed"] == 1, r)

    r = one("文件|../../etc/passwd")
    check("越界路径被拒", r["failed"] == 1, r)

    r = one("计数|主线.md::没有这个::1")
    check("count 未出现按 0 计", r["failed"] == 1, r)

    # 解析回退：缺参数应退化为人工而不是误判失败
    r = one("计数|主线.md::T-")
    check("count 缺 N 退化为人工", r["skipped"] == 1, r)
    r = one("一致|only-one")
    check("same 缺右值退化为人工", r["skipped"] == 1, r)

    # ---- 第二阶段:比较型行数 + 命令输出 ----
    r = one("行数≤|主线.md::3")
    check("lines_max 通过", r["passed"] == 1, r)
    r = one("行数≤|主线.md::2")
    check("lines_max 失败", r["failed"] == 1, r)
    r = one("行数≥|主线.md::3")
    check("lines_min 通过", r["passed"] == 1, r)
    r = one("行数≥|主线.md::4")
    check("lines_min 失败", r["failed"] == 1, r)

    r = one("命令含|echo hello::hello")
    check("cmd_contains 通过", r["passed"] == 1, r)
    r = one("命令含|echo hello::world")
    check("cmd_contains 失败", r["failed"] == 1, r)
    r = one("命令不含|echo hello::world")
    check("cmd_not_contains 通过", r["passed"] == 1, r)
    r = one("命令不含|echo hello::hello")
    check("cmd_not_contains 失败", r["failed"] == 1, r)
    r = one("命令含|del x::y")
    check("非白名单命令退化为人工", r["skipped"] == 1, r)

    # ---- 目录断言 ----
    r = one("目录|sub")
    check("dir 通过", r["passed"] == 1, r)
    r = one("目录|不存在目录")
    check("dir 失败", r["failed"] == 1, r)


    # ---- 链路 / 计数≥ ----
    r = one("链路|主线.md::T-1::归档.md::T-2")
    check("link 两端接上", r["passed"] == 1, r)
    r = one("链路|主线.md::不存在的词::归档.md::T-2")
    check("link 左端缺失判失败", r["failed"] == 1, r)
    r = one("链路|主线.md::T-1")
    check("link 参数不足退化为人工", r["skipped"] == 1, r)
    r = one("计数≥|主线.md::T-::2")
    check("count_ge 通过", r["passed"] == 1, r)
    r = one("计数≥|主线.md::T-::3")
    check("count_ge 不足判失败", r["failed"] == 1, r)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
