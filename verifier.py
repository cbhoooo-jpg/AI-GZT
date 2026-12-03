# -*- coding: utf-8 -*-
"""验收器（B3）：把任务单里的「验收」跑成客观结果，取代"模型自己说完成了"。

验收语法（写在任务单 `验收:` 字段里，分号分隔多条）::

    验收:文件|src/a.py; 包含|src/a.py::def main; 命令|python -m pytest -q; 人工|按钮文案

- `文件|路径`        文件存在（路径相对项目根）
- `包含|路径::文本`  文件内容包含指定文本
- `命令|命令`        退出码为 0 视为通过（走白名单，禁 shell 元字符）
- `人工|说明`        代码判不了，留给审查/用户（记为 skipped，不算失败）

设计原则（与"代码不代判闭环"的口径一致）:
- 代码只判**事实**（存在/包含/退出码），不判质量与意图；
- 任何一条断言解析失败都不阻断任务，退化为「人工」；
- 命令执行有白名单 + 超时 + 禁链式，避免把验收器变成新的执行面；
- 全部异常吞掉，验收失败不抛，只把结论交给上层决定是否重试。
"""

import os
import re
import subprocess
from typing import Any, Dict, List, Optional

# 允许作为验收命令的程序（首个 token，大小写不敏感）
_ALLOWED_CMDS = {
    "python", "python.exe", "py", "pytest", "pytest.exe",
    "git", "node", "npm", "npx", "ffprobe", "ffmpeg",
    "dir", "type", "findstr", "where", "echo", "cmd.exe",
}
# 禁止的 shell 元字符（有它就可能链式执行，直接拒绝）
# 说明:括号不放进来 —— `python -c "print(1)"` 是合法验收写法，cmd 下括号本身不构成链式。
_SHELL_META_RE = re.compile(r"[&|<>;\n\r^]")
_CMD_TIMEOUT = 120

_TAG_MAP = {
    "文件": "file", "file": "file",
    "包含": "contains", "contains": "contains",
    "命令": "cmd", "cmd": "cmd",
    "人工": "manual", "manual": "manual",
}
_TAG_RE = re.compile(r"^(文件|包含|命令|人工|file|contains|cmd|manual)\s*[|｜:：]\s*(.*)$", re.I)


def parse_assertions(verify_text: str) -> List[Dict[str, Any]]:
    """把 `验收:` 字段解析成断言列表；无法识别的段落按「人工」处理。"""
    text = str(verify_text or "").strip()
    if not text:
        return []
    items: List[Dict[str, Any]] = []
    for seg in re.split(r"[;；\n]+", text):
        seg = seg.strip().strip("。")
        if not seg:
            continue
        m = _TAG_RE.match(seg)
        if not m:
            items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        kind = _TAG_MAP.get(m.group(1).lower(), "manual")
        arg = m.group(2).strip()
        if kind == "contains":
            if "::" in arg:
                path, needle = arg.split("::", 1)
                items.append({"type": "contains", "path": path.strip(),
                              "needle": needle.strip(), "raw": seg})
            else:
                items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "file":
            items.append({"type": "file", "path": arg, "raw": seg})
        elif kind == "cmd":
            items.append({"type": "cmd", "cmd": arg, "raw": seg})
        else:
            items.append({"type": "manual", "arg": arg or seg, "raw": seg})
    return items


def _resolve(base_dir: str, rel: str) -> Optional[str]:
    """相对项目根解析路径；绝对路径/越界一律返回 None。"""
    try:
        base = os.path.realpath(base_dir)
        raw = str(rel or "").strip().strip("`\"'")
        if not raw:
            return None
        if os.path.isabs(raw) or re.match(r"^[A-Za-z]:[\\/]", raw):
            cand = os.path.realpath(raw)
        else:
            cand = os.path.realpath(os.path.join(base, raw))
        if os.path.commonpath([os.path.normcase(base), os.path.normcase(cand)]) != os.path.normcase(base):
            return None
        return cand
    except Exception:
        return None


def _run_cmd(cmd: str, cwd: str) -> Dict[str, Any]:
    """执行一条验收命令（白名单 + 禁链式 + 超时）。

    返回 ok 三态:
      True  = 跑通且退出码 0
      False = 真的跑了但失败（退出码非 0 / 超时 / 异常）→ 计入失败，值得重试
      None  = 因安全策略未执行（空命令/元字符/非白名单）→ 记为待人工，**不触发重试**
    """
    cmd = str(cmd or "").strip().strip("`")
    if not cmd:
        return {"ok": None, "detail": "空命令"}
    if _SHELL_META_RE.search(cmd):
        return {"ok": None, "detail": "含 shell 元字符（& | > < ; 等），验收器未执行，记待人工"}
    first = re.split(r"\s+", cmd, 1)[0].strip('"').lower()
    first = os.path.basename(first)
    if first not in _ALLOWED_CMDS:
        return {"ok": None,
                "detail": f"命令 `{first}` 不在验收白名单内（仅允许 python/pytest/git/node/npm/dir/type/findstr 等），未执行，记待人工"}
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, timeout=_CMD_TIMEOUT,
                           capture_output=True, text=True, encoding="utf-8", errors="ignore")
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        tail = out[-600:] if out else ""
        return {"ok": r.returncode == 0,
                "detail": (f"退出码 {r.returncode}" + (f"：{tail}" if tail else ""))}
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": f"超时（>{_CMD_TIMEOUT}s）"}
    except Exception as e:
        return {"ok": False, "detail": f"执行异常:{str(e)[:200]}"}


def run(assertions: List[Dict[str, Any]], base_dir: str) -> Dict[str, Any]:
    """逐条执行断言，返回 {total, passed, failed, skipped, items}。"""
    result: Dict[str, Any] = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "items": []}
    if not assertions:
        return result
    base = str(base_dir or "")
    for a in assertions:
        kind = a.get("type")
        item = {"type": kind, "raw": a.get("raw", ""), "ok": None, "detail": ""}
        try:
            if kind == "file":
                p = _resolve(base, a.get("path", ""))
                if not p:
                    item["detail"] = "路径非法或越界"
                    item["ok"] = False
                else:
                    item["ok"] = os.path.isfile(p)
                    item["detail"] = p if item["ok"] else f"文件不存在:{p}"
            elif kind == "contains":
                p = _resolve(base, a.get("path", ""))
                needle = str(a.get("needle", ""))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                elif not needle:
                    item["ok"] = None
                    item["detail"] = "未给包含文本"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        item["ok"] = needle in content
                        item["detail"] = "已包含" if item["ok"] else f"未找到文本:{needle[:60]}"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "cmd":
                if not base or not os.path.isdir(base):
                    item["ok"] = False
                    item["detail"] = "项目目录不存在，无法执行命令"
                else:
                    r = _run_cmd(a.get("cmd", ""), base)
                    item["ok"] = r.get("ok")  # 三态：True/False/None(策略未执行)
                    item["detail"] = str(r.get("detail") or "")
            else:
                item["ok"] = None
                item["detail"] = str(a.get("arg") or a.get("raw") or "")
        except Exception as e:
            item["ok"] = False
            item["detail"] = f"验收异常:{str(e)[:150]}"

        result["total"] += 1
        if item["ok"] is True:
            result["passed"] += 1
        elif item["ok"] is False:
            result["failed"] += 1
        else:
            result["skipped"] += 1
        result["items"].append(item)
    return result


def format_result(res: Dict[str, Any]) -> str:
    """把验收结果渲染成回报附注（推给主控 / 写入沉淀）。"""
    if not res or not res.get("total"):
        return ""
    lines = [f"【验收】{res['total']} 项：{res['passed']} 过 {res['failed']} 败"
             + (f" {res['skipped']} 待人工" if res.get("skipped") else "")]
    for it in res.get("items", []):
        if it.get("ok") is True:
            mark = "✅"
        elif it.get("ok") is False:
            mark = "❌"
        else:
            mark = "⏭"
        raw = str(it.get("raw") or "")
        lines.append(f"  {mark} {raw[:120]}")
        if it.get("ok") is not True and it.get("detail"):
            lines.append(f"     └ {str(it['detail'])[:300]}")
    return "\n".join(lines)


def retry_prompt(res: Dict[str, Any], original: str) -> str:
    """构造"带失败证据"的重试提示。"""
    failed = [it for it in (res or {}).get("items", []) if it.get("ok") is False]
    lines = ["【验收未通过·请修正后重新交付】"]
    for it in failed:
        lines.append(f"- {str(it.get('raw'))[:160]}")
        if it.get("detail"):
            lines.append(f"  现状：{str(it['detail'])[:300]}")
    lines.append("")
    lines.append("只修失败项与相关影响面，不要重做已通过的部分；修完按原任务单验收项自查一次再回报。")
    lines.append("")
    lines.append("【原任务单】")
    lines.append(str(original or "")[:1500])
    return "\n".join(lines)
