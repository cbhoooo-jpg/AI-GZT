# -*- coding: utf-8 -*-
"""消息账本单测（方案 B）。"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import msg_ledger as ML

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
    tmp = tempfile.mkdtemp(prefix="gzt_ledger_")
    ML._LEDGER_DIR = tmp
    proj, sid = "测试项目", "default"

    msgs = [
        {"role": "user", "content": "第一问"},
        {"role": "assistant", "content": "第一答"},
        {"role": "user", "content": "第二问"},
        {"role": "assistant", "content": "第二答"},
    ]
    n = ML.save(proj, sid, msgs)
    check("保存条数", n == 4, n)
    loaded = ML.load(proj, sid)
    check("读回一致", loaded == msgs, loaded)

    # 超预算裁剪:保留第一条 system（若存在），从最老丢
    big = [{"role": "system", "content": "RULES"},
           {"role": "user", "content": "x" * 100},
           {"role": "assistant", "content": "y" * 100},
           {"role": "user", "content": "z" * 100}]
    ML.save(proj, sid, big, max_chars=250)
    got = ML.load(proj, sid)
    check("裁剪后仍保留 system", got and got[0].get("role") == "system", got)
    check("裁剪后总长受控", sum(len(m["content"]) for m in got) <= 250, got)

    # 非法角色被过滤
    ML.save(proj, sid, [{"role": "invalid", "content": "x"}, {"role": "user", "content": "ok"}])
    check("非法角色被丢弃", [m["role"] for m in ML.load(proj, sid)] == ["user"], ML.load(proj, sid))

    # clear
    check("clear 成功", ML.clear(proj, sid) is True)
    check("clear 后为空", ML.load(proj, sid) == [])

    # 路径安全:项目名含特殊字符
    p = ML.ledger_path("a/b:c*d", "s?1")
    _name = os.path.basename(p)
    check("路径不含非法字符", ("/" not in _name) and ("?" not in _name) and (":" not in _name), p)


    # 摘要消息不进账本（2026-12-08）
    ML.save(proj, sid, [
        {"role": "system", "content": "【会话摘要·本会话权威背景】\n摘要内容"},
        {"role": "user", "content": "真实问题"},
        {"role": "assistant", "content": "真实回答"},
    ])
    got = ML.load(proj, sid)
    check("摘要不落账本", [m["role"] for m in got] == ["user", "assistant"], got)

    # 图片 base64 不进账本（2026-12-19 对齐上下文存储）
    ML.save(proj, sid, [
        {"role": "user", "content": [
            {"type": "text", "text": "看一下这张截图"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 10000}},
        ]},
        {"role": "assistant", "content": "已查看"},
    ], max_chars=10 ** 9)
    got = ML.load(proj, sid)
    blob = str(got)
    check("图片 base64 不进账本", "data:image/png" not in blob and "image_url" not in blob, got)

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
