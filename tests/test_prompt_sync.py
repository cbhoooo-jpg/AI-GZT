# -*- coding: utf-8 -*-
"""提示词同步单测：只改提示词，API Key 等保持不动。"""
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import prompt_sync as PS

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def slot(n, persona, p1="一", key="sk-xxx"):
    return {"slot": n, "persona_name": persona, "persona_prompt": persona + "人设",
            "fixed_prompt_1": p1, "fixed_prompt_2": "", "fixed_prompt_3": "",
            "api_key": key, "base_url": "https://api.example.com", "model": "m1"}


def main():
    tmp = tempfile.mkdtemp(prefix="gzt_ps_")
    PS.CONFIG = os.path.join(tmp, "models_config.json")
    PS._TPL = os.path.join(tmp, "models_config.example.json")

    user = {"models": [slot(1, "玲珑", "旧规则"), slot(2, "开发", "旧规则")], "theme": "dark"}
    tpl = {"models": [slot(1, "玲珑", "新规则"), slot(2, "开发", "新规则")]}
    json.dump(user, open(PS.CONFIG, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(tpl, open(PS._TPL, "w", encoding="utf-8"), ensure_ascii=False)

    has, ver, changed = PS.check()
    check("检测到更新", has is True and changed == 2, (has, ver, changed))

    ok_apply = PS.apply()
    saved = json.load(open(PS.CONFIG, encoding="utf-8"))
    m1 = saved["models"][0]
    check("写入成功", ok_apply is True)
    check("提示词已更新", m1["fixed_prompt_1"] == "新规则", m1["fixed_prompt_1"])
    check("API Key 保持不变", m1["api_key"] == "sk-xxx", m1["api_key"])
    check("模型名保持不变", m1["model"] == "m1")
    check("其它配置保留", saved.get("theme") == "dark")
    check("版本已记录", saved.get("prompts_version") == PS.fingerprint(tpl))

    has2, _, _ = PS.check()
    check("更新后不再提示", has2 is False, has2)

    # 跳过版本
    tpl2 = {"models": [slot(1, "玲珑", "再新规则"), slot(2, "开发", "再新规则")]}
    json.dump(tpl2, open(PS._TPL, "w", encoding="utf-8"), ensure_ascii=False)
    has3, ver3, _ = PS.check()
    PS.skip(ver3)
    has4, _, _ = PS.check()
    check("跳过后不再提示", has3 is True and has4 is False, (has3, has4))

    # 缺配置不崩
    os.remove(PS.CONFIG)
    check("无配置返回不更新", PS.check()[0] is False)


    # 空模板槽位不得覆盖用户已配置槽位
    user2 = {"models": [slot(1, "玲珑", "旧"), dict(slot(9, "自定义九", "用户规则"))]}
    tpl2 = {"models": [slot(1, "玲珑", "新"), {"slot": 9, "persona_name": "", "persona_prompt": "",
                                                "fixed_prompt_1": "", "fixed_prompt_2": "", "fixed_prompt_3": ""}]}
    json.dump(user2, open(PS.CONFIG, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(tpl2, open(PS._TPL, "w", encoding="utf-8"), ensure_ascii=False)
    PS.apply()
    saved2 = json.load(open(PS.CONFIG, encoding="utf-8"))
    s9 = [m for m in saved2["models"] if int(m.get("slot") or 0) == 9][0]
    check("空槽位不覆盖用户槽位", s9["persona_name"] == "自定义九" and s9["fixed_prompt_1"] == "用户规则", s9)

    # 非安装后首次启动：不检查、不弹窗
    PS.FRESH_FLAG = os.path.join(tmp, "install_fresh.flag")
    if os.path.exists(PS.FRESH_FLAG):
        os.remove(PS.FRESH_FLAG)
    check("非首次安装直接跳过", PS.ask_and_apply() == "not_fresh_install", PS.ask_and_apply())
    open(PS.FRESH_FLAG, "w", encoding="utf-8").write("fresh")
    check("有标记文件才进入检查", PS.ask_and_apply() in ("no_update", "applied", "skipped", "failed"))

    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
