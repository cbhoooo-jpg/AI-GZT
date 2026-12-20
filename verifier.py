# -*- coding: utf-8 -*-
"""验收器（B3）：把任务单里的「验收」跑成客观结果，取代"模型自己说完成了"。

验收语法（写在任务单 `验收:` 字段里，分号分隔多条）::

    验收:文件|src/a.py; 包含|src/a.py::def main; 命令|python -m pytest -q; 人工|按钮文案

- `文件|路径`            文件存在（路径相对项目根）
- `包含|路径::文本`      文件内容包含指定文本
- `不包含|路径::文本`    文件存在且**不含**该文本（"只改原行不新增"类断言）
- `计数|路径::文本::N`   文本在文件中出现 **N 次**（N=0 即"清零/无命中"）
- `行数|路径::N`         文件行数等于 N（"行数不变/仅 +1"类断言）
- `一致|路径A::路径B`    两文件内容一致（忽略换行符差异；"归档件与源一致"）
- `无文件|目录::通配`    目录下无匹配文件（如 `无文件|.::*.bak`，"无残留"）
- `命令|命令`            退出码为 0 视为通过（走白名单，禁 shell 元字符）
- `人工|说明`            代码判不了，留给审查/用户（记为 skipped，不算失败）

设计原则（与"代码不代判闭环"的口径一致）:
- 代码只判**事实**（存在/包含/退出码），不判质量与意图；
- 任何一条断言解析失败都不阻断任务，退化为「人工」；
- 命令执行有白名单 + 超时 + 禁链式，避免把验收器变成新的执行面；
- 全部异常吞掉，验收失败不抛，只把结论交给上层决定是否重试。
"""

import glob as _glob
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
# 【CFG-NO-CONSOLE-001】Windows 下子进程不创建控制台窗口（非 Windows 传 0）：
# 父进程是无控制台的 GUI 时，shell=True 的 cmd.exe 会弹出黑框
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_TAG_MAP = {
    "文件": "file", "file": "file",
    "目录": "dir", "文件夹": "dir", "dir": "dir",
    "包含": "contains", "contains": "contains",
    "不包含": "not_contains", "not_contains": "not_contains",
    "计数": "count", "count": "count",
    "计数≥": "count_ge", "计数>=": "count_ge", "count_ge": "count_ge",
    "链路": "link", "link": "link",
    "行数≤": "lines_max", "行数<=": "lines_max", "lines_max": "lines_max",
    "行数≥": "lines_min", "行数>=": "lines_min", "lines_min": "lines_min",
    "行数": "lines", "lines": "lines",
    "一致": "same", "same": "same",
    "无文件": "no_files", "no_files": "no_files",
    "命令含": "cmd_contains", "命令输出含": "cmd_contains", "cmd_contains": "cmd_contains",
    "命令不含": "cmd_not_contains", "命令输出不含": "cmd_not_contains", "cmd_not_contains": "cmd_not_contains",
    "命令": "cmd", "cmd": "cmd",
    "人工": "manual", "manual": "manual",
}
_TAG_RE = re.compile(
    r"^(行数≤|行数≥|行数<=|行数>=|命令输出不含|命令输出含|命令不含|命令含|无文件|不包含|计数≥|计数>=|计数|链路|行数|一致|文件|目录|文件夹|包含|命令|人工"
    r"|lines_max|lines_min|cmd_not_contains|cmd_contains|no_files|not_contains|count_ge|count|link|lines|same|file|dir|contains|cmd|manual)"
    r"\s*[|｜:：]\s*(.*)$", re.I)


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
        if kind == "not_contains":
            if "::" in arg:
                path, needle = arg.split("::", 1)
                items.append({"type": "not_contains", "path": path.strip(),
                              "needle": needle.strip(), "raw": seg})
            else:
                items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "link":
            # 链路|文件A::文本A::文件B::文本B —— 证明两端都接上
            parts = arg.split("::")
            if len(parts) >= 4:
                items.append({"type": "link",
                              "left": parts[0].strip(), "left_needle": parts[1].strip(),
                              "right": parts[2].strip(), "right_needle": parts[3].strip(),
                              "raw": seg})
            else:
                items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "count_ge":
            parts = arg.split("::")
            if len(parts) >= 3:
                try:
                    expect = int(parts[-1].strip())
                except (TypeError, ValueError):
                    expect = None
                if expect is not None:
                    items.append({"type": "count_ge", "path": parts[0].strip(),
                                  "needle": "::".join(parts[1:-1]).strip(),
                                  "expect": expect, "raw": seg})
                    continue
            items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "count":
            parts = arg.split("::")
            if len(parts) >= 3:
                try:
                    expect = int(parts[-1].strip())
                except (TypeError, ValueError):
                    expect = None
                if expect is not None:
                    items.append({"type": "count", "path": parts[0].strip(),
                                  "needle": "::".join(parts[1:-1]).strip(),
                                  "expect": expect, "raw": seg})
                    continue
            items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind in ("lines_max", "lines_min"):
            parts = arg.rsplit("::", 1)
            if len(parts) == 2:
                try:
                    expect = int(parts[1].strip())
                except (TypeError, ValueError):
                    expect = None
                if expect is not None:
                    items.append({"type": kind, "path": parts[0].strip(),
                                  "expect": expect, "raw": seg})
                    continue
            items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind in ("cmd_contains", "cmd_not_contains"):
            if "::" in arg:
                cmd, needle = arg.split("::", 1)
                items.append({"type": kind, "cmd": cmd.strip(),
                              "needle": needle.strip(), "raw": seg})
            else:
                items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "lines":
            parts = arg.rsplit("::", 1)
            if len(parts) == 2:
                try:
                    expect = int(parts[1].strip())
                except (TypeError, ValueError):
                    expect = None
                if expect is not None:
                    items.append({"type": "lines", "path": parts[0].strip(),
                                  "expect": expect, "raw": seg})
                    continue
            items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "same":
            if "::" in arg:
                left, right = arg.split("::", 1)
                items.append({"type": "same", "left": left.strip(),
                              "right": right.strip(), "raw": seg})
            else:
                items.append({"type": "manual", "arg": seg, "raw": seg})
            continue
        if kind == "no_files":
            if "::" in arg:
                where, pattern = arg.split("::", 1)
                items.append({"type": "no_files", "dir": where.strip(),
                              "pattern": pattern.strip() or "*", "raw": seg})
            else:
                items.append({"type": "no_files", "dir": arg.strip(),
                              "pattern": "*", "raw": seg})
            continue
        if kind == "dir":
            items.append({"type": "dir", "path": arg, "raw": seg})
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


def _kill_tree(pid: int) -> None:
    """杀掉整个进程树（超时兜底）：Windows 用 taskkill /F /T /PID，其他平台 killpg。"""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=10,
                           creationflags=CREATE_NO_WINDOW)
        else:
            import signal
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception as e:
        print(f"[verifier] 杀进程树失败 pid={pid}: {e}")
def _run_cmd(cmd: str, cwd: str, timeout: int = 0) -> Dict[str, Any]:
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
        p = subprocess.Popen(cmd, shell=True, cwd=cwd,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="ignore",
                             creationflags=CREATE_NO_WINDOW)
        try:
            out, err = p.communicate(timeout=(timeout or _CMD_TIMEOUT))
        except subprocess.TimeoutExpired:
            # 超时必须杀整棵进程树：subprocess.run 只杀直接子进程（.venv 启动器），
            # 真 python 孙进程仍握着管道写端 → communicate() 等 EOF 等不到，超时形同虚设。
            _kill_tree(p.pid)
            try:
                out, err = p.communicate(timeout=5)
            except Exception:
                out, err = "", ""
            return {"ok": None, "detail": f"超时（>{timeout or _CMD_TIMEOUT}s），记待人工"}
        out = ((out or "") + (err or "")).strip()
        tail = out[-600:] if out else ""
        return {"ok": p.returncode == 0, "rc": p.returncode, "out": out[:20000],
                "detail": (f"退出码 {p.returncode}" + (f"：{tail}" if tail else ""))}
    except Exception as e:
        return {"ok": False, "detail": f"执行异常:{str(e)[:200]}"}


def run(assertions: List[Dict[str, Any]], base_dir: str,
        cmd_timeout: int = 0) -> Dict[str, Any]:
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
                    # 容错：写成 文件|xxx/ 或指向目录时，按目录存在性判定
                    _is_dir = str(a.get("path") or "").rstrip().endswith(("/", "\\")) or os.path.isdir(p)
                    item["ok"] = os.path.isfile(p) or (_is_dir and os.path.isdir(p))
                    item["detail"] = (p + ("（目录）" if _is_dir and os.path.isdir(p) else "")) if item["ok"] else f"文件不存在:{p}"
            elif kind == "dir":
                p = _resolve(base, a.get("path", ""))
                if not p:
                    item["ok"] = False
                    item["detail"] = "路径非法或越界"
                else:
                    item["ok"] = os.path.isdir(p)
                    item["detail"] = p if item["ok"] else f"目录不存在:{p}"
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
            elif kind == "not_contains":
                p = _resolve(base, a.get("path", ""))
                needle = str(a.get("needle", ""))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                elif not needle:
                    item["ok"] = None
                    item["detail"] = "未给文本"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        item["ok"] = needle not in content
                        item["detail"] = "未出现（通过）" if item["ok"] else f"仍出现:{needle[:60]}"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "link":
                pl = _resolve(base, a.get("left", ""))
                pr = _resolve(base, a.get("right", ""))
                ln = str(a.get("left_needle", ""))
                rn = str(a.get("right_needle", ""))
                if not pl or not pr or not (os.path.isfile(pl) and os.path.isfile(pr)):
                    item["ok"] = False
                    item["detail"] = "链路一端文件不存在或路径非法"
                else:
                    try:
                        with open(pl, "r", encoding="utf-8", errors="ignore") as f:
                            cl = f.read()
                        with open(pr, "r", encoding="utf-8", errors="ignore") as f:
                            cr = f.read()
                        has_l = ln in cl
                        has_r = rn in cr
                        item["ok"] = has_l and has_r
                        if item["ok"]:
                            item["detail"] = "两端均已接上"
                        else:
                            item["detail"] = ("左端缺少「%s」" % ln if not has_l else "") +                                              ("；" if not has_l and not has_r else "") +                                              ("右端缺少「%s」" % rn if not has_r else "")
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "count_ge":
                p = _resolve(base, a.get("path", ""))
                needle = str(a.get("needle", ""))
                expect = int(a.get("expect", 0))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                elif not needle:
                    item["ok"] = None
                    item["detail"] = "未给计数文本"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            actual = f.read().count(needle)
                        item["ok"] = actual >= expect
                        item["detail"] = f"实际出现 {actual} 次（要求 ≥{expect}）"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "count":
                p = _resolve(base, a.get("path", ""))
                needle = str(a.get("needle", ""))
                expect = int(a.get("expect", 0))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                elif not needle:
                    item["ok"] = None
                    item["detail"] = "未给计数文本"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        actual = content.count(needle)
                        item["ok"] = actual == expect
                        item["detail"] = f"实际出现 {actual} 次（期望 {expect}）"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "lines":
                p = _resolve(base, a.get("path", ""))
                expect = int(a.get("expect", 0))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            n = len(f.read().splitlines())
                        item["ok"] = n == expect
                        item["detail"] = f"实际 {n} 行（期望 {expect}）"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "same":
                pl = _resolve(base, a.get("left", ""))
                pr = _resolve(base, a.get("right", ""))
                if not pl or not pr or not (os.path.isfile(pl) and os.path.isfile(pr)):
                    item["ok"] = False
                    item["detail"] = "一方文件不存在或路径非法"
                else:
                    try:
                        def _read_norm(fp):
                            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                                return f.read().replace("\r\n", "\n").replace("\r", "\n").strip()
                        item["ok"] = _read_norm(pl) == _read_norm(pr)
                        item["detail"] = "一致" if item["ok"] else "内容存在差异"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind == "no_files":
                d = _resolve(base, a.get("dir", "") or ".")
                pattern = str(a.get("pattern") or "*")
                if not d or not os.path.isdir(d):
                    item["ok"] = False
                    item["detail"] = "目录不存在或路径非法"
                else:
                    try:
                        hits = [m for m in _glob.glob(os.path.join(d, pattern), recursive=True)
                                if os.path.isfile(m)]
                        item["ok"] = not hits
                        item["detail"] = ("无匹配文件（通过）" if not hits
                                          else f"命中 {len(hits)} 个:" + ", ".join(
                                              os.path.basename(x) for x in hits[:5]))
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"扫描失败:{str(e)[:120]}"
            elif kind in ("lines_max", "lines_min"):
                p = _resolve(base, a.get("path", ""))
                expect = int(a.get("expect", 0))
                if not p or not os.path.isfile(p):
                    item["ok"] = False
                    item["detail"] = "文件不存在或路径非法"
                else:
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            n = len(f.read().splitlines())
                        item["ok"] = (n <= expect) if kind == "lines_max" else (n >= expect)
                        op = "≤" if kind == "lines_max" else "≥"
                        item["detail"] = f"实际 {n} 行（要求 {op}{expect}）"
                    except Exception as e:
                        item["ok"] = False
                        item["detail"] = f"读取失败:{str(e)[:120]}"
            elif kind in ("cmd_contains", "cmd_not_contains"):
                if not base or not os.path.isdir(base):
                    item["ok"] = None
                    item["detail"] = "项目目录不存在，无法执行命令"
                else:
                    r = _run_cmd(a.get("cmd", ""), base, timeout=cmd_timeout)
                    if r.get("ok") is None:
                        item["ok"] = None
                        item["detail"] = str(r.get("detail") or "")
                    else:
                        needle = str(a.get("needle", ""))
                        out = str(r.get("out") or "")
                        hit = bool(needle) and needle in out
                        item["ok"] = hit if kind == "cmd_contains" else (not hit)
                        item["detail"] = (f"退出码 {r.get('rc')}；"
                                          f"{'输出含' if hit else '输出不含'}「{needle[:40]}」")
            elif kind == "cmd":
                if not base or not os.path.isdir(base):
                    item["ok"] = False
                    item["detail"] = "项目目录不存在，无法执行命令"
                else:
                    r = _run_cmd(a.get("cmd", ""), base, timeout=cmd_timeout)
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
