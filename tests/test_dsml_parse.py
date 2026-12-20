# -*- coding: utf-8 -*-
"""原生 DSML 工具调用兜底解析测试（T-3538 类中断的根因）。"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
os.chdir(_ROOT)
import orchestrator as om

ok = fail = 0

SAMPLE = (
    '先确认配置。\n'
    '<｜｜DSML｜｜tool_calls>\n'
    '<｜｜DSML｜｜invoke name="exec_cmd">\n'
    '<｜｜DSML｜｜parameter name="cmd" string="true">node -e "console.log(1)"</｜｜DSML｜｜parameter>\n'
    '</｜｜DSML｜｜invoke>\n'
    '<｜｜DSML｜｜invoke name="read_file">\n'
    '<｜｜DSML｜｜parameter name="file_name" string="true">engine.js</｜｜DSML｜｜parameter>\n'
    '<｜｜DSML｜｜parameter name="start_line" string="false">1</｜｜DSML｜｜parameter>\n'
    '</｜｜DSML｜｜invoke>\n'
    '</｜｜DSML｜｜tool_calls>\n'
)


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def main():
    blocks = om._tool_parse_blocks(SAMPLE)
    check("解析出 2 个原生调用", len(blocks) == 2, blocks)
    if len(blocks) == 2:
        check("第一个是 exec_cmd", blocks[0]["name"] == "exec_cmd", blocks[0])
        check("cmd 参数正确", "console.log(1)" in str(blocks[0]["params"].get("cmd")), blocks[0])
        check("第二个是 read_file", blocks[1]["name"] == "read_file", blocks[1])
        check("参数名正确", blocks[1]["params"].get("file_name") == "engine.js", blocks[1])

    # 标准文本协议不受影响
    normal = "【工具调用开始】\n工具名称:exec_cmd\n参数列表:\ncmd:echo hi\n【工具调用结束】"
    nb = om._tool_parse_blocks(normal)
    check("标准协议仍可解析", len(nb) == 1 and nb[0]["name"] == "exec_cmd", nb)

    # 无工具文本返回空
    check("普通文本返回空", om._tool_parse_blocks("这是一段总结，没有工具调用。") == [])


    # 真实线上格式：标签内含空格 <｜｜DSML｜｜ invoke ...>（T-3538 原因）
    spaced = ('<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="safe_file_editor">\n'
              '<｜｜DSML｜｜ parameter name="edit_file_path" string="true">D:/a/b.md</｜｜DSML｜｜ parameter>\n'
              '</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>')
    sb = om._tool_parse_blocks(spaced)
    check("带空格的真实格式可解析", len(sb) == 1 and sb[0]["name"] == "safe_file_editor", sb)

    # 当前线上格式：单竖线 <｜DSML｜ invoke ...>
    single = ('<｜DSML｜ calls>\n<｜DSML｜ invoke name="run_checks">\n'
              '<｜DSML｜ parameter name="expr" string="true">true</｜DSML｜ parameter>\n'
              '</｜DSML｜ invoke>\n</｜DSML｜ calls>')
    nb2 = om._tool_parse_blocks(single)
    check("单竖线原生格式可解析", len(nb2) == 1 and nb2[0]["name"] == "run_checks", nb2)
    import tool_protocol_guard as tpg
    check("单竖线原生格式可被协议守卫识别", bool(tpg.detect_native_tool_call(single)))
    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
