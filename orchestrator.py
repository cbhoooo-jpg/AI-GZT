# -*- coding: utf-8 -*-
"""任务编排器（阶段4）—— 任务状态记录 + 自适应角色池 + 会话隔离。

设计口径（来自《前端重构与多模型交互改造方案》§4.4 / §9）:
  1. 3 态:0 待派发 → 1 开发中 → 5 已闭环/已驳回（6 态已瘦身，仅保留数值兼容）;
  2. 任务流转由主控大模型判断:代码只在异常（中断/截断/超时）时兜底标「已中止」，不替模型判业务完成;
  3. 会话隔离:主会话 sessions/main.json 永久保留;一任务一次级会话 tasks/T-XXX/dev.json + review.json;
  4. 标记头:派发 [主控派发|目标:X|任务 #T-XXX|轮次 N/M];回报 [模型回报|来自:X|任务 #T-XXX|第 N 轮];
  5. 三档压缩:L1 最近 3 条原文 / L2 第 4~10 条压单行 / L3 更早不注入;用户插话永不压缩;（已按口径弃用，见 L1336；参数保留兼容）
  6. 落盘文件永不截断:裁剪只作用于「注入视图」,不改落盘文件。

打包安全:顶层零重依赖导入（openai / httpx 由 model_registry 内部延迟导入）;
调用入口统一走 llm_client.chat_with（自带信号量 + 重试 + 超时）。
"""
import os
import re
import sys
import json
import time
import threading
from typing import Dict, Any, Optional, List, Callable

# 【B0/B1】编排度量 + 任务单协议（同目录根模块，PyInstaller 随 import 自动收集）
try:
    import orch_metrics
except Exception:  # 打包/裁剪环境缺失时降级为空实现，绝不阻断编排
    orch_metrics = None
try:
    import task_card
except Exception:
    task_card = None
try:
    import verifier
except Exception:
    verifier = None

if getattr(sys, "frozen", False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SESSIONS_DIR = os.path.join(_BASE_DIR, "sessions")
TASKS_DIR = os.path.join(SESSIONS_DIR, "tasks")
MAIN_SESSION_NAME = "main.json"

# ---------------- 状态定义 ----------------
# 【2026-10-13 瘦身】6 态精简为 3 态（保留数值不动，兼容历史 meta）
STATE_DISPATCH_PENDING = 0
STATE_DEV_RUNNING = 1
STATE_CLOSED = 5  # 数值沿用 5，历史 meta 里的 state=5 仍可正确识别为"已闭环"

STATE_NAMES = {
    STATE_DISPATCH_PENDING: "待派发",
    STATE_DEV_RUNNING: "开发中",
    STATE_CLOSED: "已闭环",
}
TERMINAL_STATES = ("已闭环", "已驳回", "已中止", "超时中止")

# 硬终止默认参数（可由 models_config.json 顶层 runtime 节覆盖,不硬编码）
_DEFAULT_LIMITS = {"max_rework": 2, "task_timeout_sec": 1800, "sub_session_rounds": 6}

# 每次派发给次级模型的固定回报要求（系统侧追加，不占提示词字数预算）
_REPORT_FOOTER = ("\n\n【系统回报要求】回报正文的最后必须单独一行写 @主控（或 @玲珑），"
                  "否则系统会判定为「任务中断」并按中止处理。")

# ---------------- 标记头模板（P0:主模型区分"用户说的"与"模型说的"的唯一依据） ----------------
DISPATCH_HEADER_TPL = "[主控派发|目标:{target}|任务 #{task_id}|轮次 {round_no}/{round_total}]"
REPORT_HEADER_TPL = "[模型回报|来自:{sender}|任务 #{task_id}|第 {round_no} 轮]"
USER_HEADER_TPL = "[用户消息|会话:{session}|任务 #{task_id}]"

# ---------------- 三档压缩参数 ----------------
L1_RAW_COUNT = 3
L2_SINGLE_COUNT = 10

# ---------------- 模块级状态 ----------------
_IO_LOCK = threading.RLock()
_TASK_LOCK = threading.RLock()
# 【2026-12-04】正在执行的任务集合:用于"沉淀箱提醒"等旁路通知的抑制，
#   避免在某角色任务执行中插一条提醒、诱发主控再派一个角色造成互相干扰。
_RUNNING_TASKS: set = set()
_RUNNING_LOCK = threading.Lock()

# ---------------- 槽位队列（2026-12-04 A 方案） ----------------
# 同一槽位同一时刻只跑一个任务；不同槽位可并行，但总并发不超过 runtime.max_concurrency。
# 排队中的任务 meta 标 queued=True、状态名"排队中"，计时从真正开始时起算。
_SLOT_RUNNING: Dict[int, str] = {}          # slot -> task_id
_SLOT_QUEUES: Dict[int, List[str]] = {}     # slot -> [task_id, ...]
_SLOT_LOCK = threading.RLock()
_MAX_SLOT_QUEUE = 3                          # 单槽位排队上限（超出拒绝）

# ---------------- B4-lite:依赖等待 + 同文件冲突（2026-12-05） ----------------
# 任务单写「依赖:T-3220」时，前置未闭环 → 进入「等待依赖」，**不占槽位**；
# 周期守护（start_timeout_guard）每轮调用 tick_dependencies() 检查并自动放行。
_WAIT_DEPS: Dict[str, Dict[str, Any]] = {}
_DEP_ID_RE = re.compile(r"T-\d+", re.I)
_PATH_TOKEN_RE = re.compile(r"[A-Za-z]:[\\/][^\s，。；、`'\")\]}>;；|]+")


def extract_dep_ids(text: str) -> List[str]:
    """从「依赖」字段里提取任务号（去重、保序、统一大写）。"""
    out: List[str] = []
    for m in _DEP_ID_RE.finditer(str(text or "")):
        tid = m.group(0).upper()
        if tid not in out:
            out.append(tid)
    return out


def _task_paths(card: Optional[Dict[str, Any]]) -> List[str]:
    """取出任务单里出现的路径（范围/产出/验收/目标），用于冲突检测。"""
    if not isinstance(card, dict):
        return []
    raw = " ".join(str(card.get(k) or "") for k in ("scope", "output", "verify", "goal"))
    out: List[str] = []
    for m in _PATH_TOKEN_RE.finditer(raw):
        p = m.group(0).rstrip("，。；、").split("::")[0].strip()
        if p not in out:
            out.append(p)
    return out


def _paths_overlap(a: str, b: str) -> bool:
    """路径是否相同或互为父子目录（忽略大小写与尾斜杠）。"""
    x = a.replace("\\", "/").rstrip("/").lower()
    y = b.replace("\\", "/").rstrip("/").lower()
    if not x or not y:
        return False
    return x == y or x.startswith(y + "/") or y.startswith(x + "/")


def find_file_conflicts(task_id: str, card: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """检查本任务与当前运行中任务是否存在路径交集（只提示，不阻塞）。"""
    mine = _task_paths(card)
    if not mine:
        return []
    out: List[Dict[str, str]] = []
    try:
        with _RUNNING_LOCK:
            ids = list(_RUNNING_TASKS)
    except Exception:
        return out
    for tid in ids:
        if str(tid) == str(task_id):
            continue
        try:
            other_card = (get_task(tid) or {}).get("card") or {}
        except Exception:
            continue
        for a in mine:
            hit = next((b for b in _task_paths(other_card) if _paths_overlap(a, b)), "")
            if hit:
                out.append({"other_task": str(tid), "my_path": a, "other_path": hit})
                break
    return out


def tick_dependencies() -> int:
    """检查等待依赖的任务:前置全部闭环 → 自动占槽/排队启动；返回本轮放行数。"""
    try:
        with _SLOT_LOCK:
            waiters = dict(_WAIT_DEPS)
    except Exception:
        return 0
    launched = 0
    for tid, info in waiters.items():
        try:
            meta = get_task(tid) or {}
            if str(meta.get("state_name") or "") in TERMINAL_STATES:
                with _SLOT_LOCK:
                    _WAIT_DEPS.pop(tid, None)
                continue
            deps = [d for d in (info.get("deps") or []) if isinstance(d, str)]
            pending = []
            for d in deps:
                dm = get_task(d)
                if dm and str(dm.get("state_name") or "") not in TERMINAL_STATES:
                    pending.append(d)
            if pending:
                # 长时间等不到依赖 → 中止，避免永久挂起（4 倍任务超时）
                if time.time() - float(info.get("since") or 0) > _limits()["task_timeout_sec"] * 4:
                    finalize(tid, "已中止", f"依赖等待超时:{','.join(pending)}")
                    with _SLOT_LOCK:
                        _WAIT_DEPS.pop(tid, None)
                continue
            slot = int(info.get("slot") or 0)
            acq = _acquire_slot(tid, slot)
            if acq == "full":
                continue  # 槽位排队满，下一轮再试
            with _SLOT_LOCK:
                _WAIT_DEPS.pop(tid, None)
            if acq == "started":
                _start_waiting_task(tid, slot)
            else:
                pos = _queue_position(slot, tid)
                advance(tid, STATE_DISPATCH_PENDING,
                        f"排队中（槽位 {slot}·第 {pos} 位）", state_name="排队中", queued=True)
            launched += 1
        except Exception as e:
            print(f"[Orchestrator] 依赖放行异常({tid}): {e}")
    return launched


def _start_waiting_task(task_id: str, slot: int) -> None:
    """依赖满足后真正启动:刷新计时 → 推派单事件 → 起线程。"""
    try:
        meta = get_task(task_id) or {}
        now = time.time()
        _set_task_fields(task_id,
                         deadline_at=now + _limits()["task_timeout_sec"],
                         metrics_started_at=now, queued=False, dev_slot=int(slot))
        advance(task_id, STATE_DISPATCH_PENDING, f"依赖已满足，开始执行（槽位 {slot}）")
        push_secondary_event(meta.get("session_id", "default"), "dispatch",
                             str(meta.get("requirement") or ""),
                             slot=int(slot), project=str(meta.get("project_name") or "default"),
                             gen=str(task_id))
        threading.Thread(target=_run_task,
                         args=(task_id, int(slot), str(meta.get("project_name") or "")),
                         daemon=True, name=f"orch-{task_id}").start()
        print(f"[Orchestrator] 依赖已满足，启动:{task_id} slot={slot}", flush=True)
    except Exception as e:
        print(f"[Orchestrator] 依赖放行启动失败({task_id}): {e}")


def _max_concurrency() -> int:
    try:
        from model_registry import get_runtime
        return max(1, int(get_runtime().get("max_concurrency", 3) or 3))
    except Exception:
        return 3


def _acquire_slot(task_id: str, slot: int) -> str:
    """占槽位:返回 started（已占）/ queued（已排队）/ full（排队满被拒）。"""
    slot = int(slot)
    with _SLOT_LOCK:
        busy = _SLOT_RUNNING.get(slot) is not None
        global_full = len(_SLOT_RUNNING) >= _max_concurrency()
        if not busy and not global_full:
            _SLOT_RUNNING[slot] = str(task_id)
            return "started"
        q = _SLOT_QUEUES.setdefault(slot, [])
        if len(q) >= _MAX_SLOT_QUEUE:
            return "full"
        q.append(str(task_id))
        return "queued"


def _queue_position(slot: int, task_id: str) -> int:
    with _SLOT_LOCK:
        q = _SLOT_QUEUES.get(int(slot)) or []
        try:
            return q.index(str(task_id)) + 1
        except ValueError:
            return 0


def _release_slot(slot: Optional[int], task_id: str) -> List[Any]:
    """释放槽位并返回可以启动的 [(task_id, slot), ...]（可能有多个槽位同时腾出）。"""
    launches: List[Any] = []
    with _SLOT_LOCK:
        if slot is not None:
            try:
                s = int(slot)
                if _SLOT_RUNNING.get(s) == str(task_id):
                    _SLOT_RUNNING.pop(s, None)
            except Exception:
                pass
        cap = _max_concurrency()
        for s in list(_SLOT_QUEUES.keys()):
            if len(_SLOT_RUNNING) >= cap:
                break
            if _SLOT_RUNNING.get(s) is not None:
                continue
            q = _SLOT_QUEUES.get(s) or []
            if not q:
                continue
            nxt = q.pop(0)
            _SLOT_RUNNING[s] = nxt
            launches.append((nxt, s))
            if not q:
                _SLOT_QUEUES.pop(s, None)
    return launches


def _launch_queued(task_id: str, slot: int) -> None:
    """把排队任务真正拉起:刷新计时 → 推派单事件 → 起线程。"""
    try:
        meta = get_task(task_id) or {}
        now = time.time()
        _set_task_fields(task_id,
                         deadline_at=now + _limits()["task_timeout_sec"],
                         metrics_started_at=now,
                         queued=False,
                         dev_slot=int(slot))
        advance(task_id, STATE_DISPATCH_PENDING, f"队列出队，开始执行（槽位 {slot}）")
        push_secondary_event(meta.get("session_id", "default"), "dispatch",
                             str(meta.get("requirement") or ""),
                             slot=int(slot), project=str(meta.get("project_name") or "default"),
                             gen=str(task_id))
        threading.Thread(target=_run_task,
                         args=(task_id, int(slot), str(meta.get("project_name") or "")),
                         daemon=True, name=f"orch-{task_id}").start()
        print(f"[Orchestrator] 队列出队启动:task={task_id} slot={slot}")
    except Exception as e:
        print(f"[Orchestrator] 队列出队启动失败: {e}")
_SSE_PUSHER: Optional[Callable[[str, dict], None]] = None
_SSE_LOCK = threading.Lock()
_PROBE_CACHE: Dict[int, Dict[str, Any]] = {}
_PROBE_TTL = 300  # 探针结果缓存秒数

# ============================ 会话层（原子写 + 单写锁） ============================

def _ensure_dirs() -> None:
    """确保 sessions/ 与 sessions/tasks/ 存在"""
    try:
        os.makedirs(TASKS_DIR, exist_ok=True)
    except Exception as e:
        print(f"[Orchestrator] 创建会话目录失败: {e}")

def _safe_name(name: Any) -> str:
    """防路径穿越:仅保留字母/数字/下划线/短横线"""
    keep = [ch for ch in str(name or "") if ch.isalnum() or ch in ("_", "-")]
    return "".join(keep) or "default"


# ---------------- 任务目录布局（T-273：任务号按项目独立编号，新老并存） ----------------
# 新任务: sessions/tasks/<项目>/T-001（项目内连续）
# 老任务: sessions/tasks/T-111（根目录，原样保留，不迁移）
_TASK_DIR_TLS = threading.local()


def _current_project_name() -> str:
    """当前项目名（仅用于旧调用缺 project 时定位任务目录；取不到返回空串）"""
    try:
        import api_server as _api
        cp = getattr(_api, "CURRENT_PROJECT", None) or {}
        return str(cp.get("project_name") or "").strip()
    except Exception:
        return ""


def _project_tasks_dir(project_name: str = "") -> str:
    """项目任务目录: sessions/tasks/<项目>（净化后；空 → default）"""
    return os.path.join(TASKS_DIR, _safe_name(project_name or "default"))


def _task_dir_in_project(project_name: str, task_id: str) -> str:
    """新布局任务目录: sessions/tasks/<项目>/<任务号>"""
    return os.path.join(_project_tasks_dir(project_name), _safe_name(task_id))


def _resolve_task_dir(task_id: str, project_name: str = "") -> str:
    """定位任务目录（新老并存）:
      ① 任务线程上下文（_run_task 已锁定目录）→ 直接用
      ② 显式 project_name → 该项目子目录（存在即用）→ 根目录老任务
      ③ 未指定 → 当前项目子目录 → 根目录（老任务）→ 其它项目子目录（首个匹配）
      都不存在 → 根目录旧路径（保持 get_task 返回 None 的旧语义）
    """
    tid = _safe_name(task_id)
    _ov = getattr(_TASK_DIR_TLS, "dir", "") or ""
    if _ov:
        return _ov
    if project_name:
        p = _task_dir_in_project(project_name, tid)
        if os.path.isdir(p):
            return p
        root = os.path.join(TASKS_DIR, tid)
        return root if os.path.isdir(root) else p
    _cur = _current_project_name()
    if _cur:
        p = _task_dir_in_project(_cur, tid)
        if os.path.isdir(p):
            return p
    root = os.path.join(TASKS_DIR, tid)
    if os.path.isdir(root):
        return root
    try:
        for name in sorted(os.listdir(TASKS_DIR)):
            p = os.path.join(TASKS_DIR, name, tid)
            if os.path.isdir(p):
                return p
    except Exception:
        pass
    return root


def _iter_task_dirs() -> List[Any]:
    """枚举全部任务目录（新老并存）: 根下老任务 + 各项目子目录下的新任务。返回 [(name, dir_path)]"""
    out: List[Any] = []
    if not os.path.isdir(TASKS_DIR):
        return out
    try:
        names = sorted(os.listdir(TASKS_DIR))
    except Exception:
        return out
    for name in names:
        p = os.path.join(TASKS_DIR, name)
        if not os.path.isdir(p):
            continue
        if os.path.isfile(os.path.join(p, "meta.json")):
            out.append((name, p))
            continue
        try:
            subs = sorted(os.listdir(p))
        except Exception:
            continue
        for sub in subs:
            sp = os.path.join(p, sub)
            if os.path.isdir(sp) and os.path.isfile(os.path.join(sp, "meta.json")):
                out.append((sub, sp))
    return out


# ---------------- 任务字段直写（B3：验收结果落 meta，不产生 history 噪音） ----------------
def _set_task_fields(task_id: str, **fields: Any) -> None:
    """只更新 meta 字段，不追加 history、不推送状态（用于验收结果这类附注）。"""
    try:
        with _TASK_LOCK:
            meta = get_task(task_id)
            if not isinstance(meta, dict):
                return
            meta.update(fields)
            meta["updated_at"] = time.time()
            SessionWriter.write(_task_meta_path(task_id), meta)
    except Exception as e:
        print(f"[Orchestrator] 写任务字段失败（不影响主流程）: {e}")


def _verify_base_dir(meta: Dict[str, Any]) -> str:
    """验收断言的相对路径基准 = 任务所属项目根；全局任务用仓库根。"""
    try:
        import api_server as _api
        repo = str(getattr(_api, "REPOSITORY_PATH", "") or "")
    except Exception:
        repo = ""
    proj = str(meta.get("project_name") or "")
    if repo and proj and proj.lower() not in ("default", "global", "全局", "（全局）"):
        d = os.path.join(repo, proj)
        if os.path.isdir(d):
            return d
    return repo


def _run_verify_for_task(meta: Dict[str, Any], task_id: str) -> Dict[str, Any]:
    """执行任务单里的验收断言；无断言或模块缺失时返回 {}。结果写进 meta 供度量读取。"""
    if verifier is None:
        return {}
    try:
        card = meta.get("card") or {}
        text = str((card or {}).get("verify") or "") if isinstance(card, dict) else ""
        assertions = verifier.parse_assertions(text)
        if not assertions:
            return {}
        res = verifier.run(assertions, _verify_base_dir(meta))
        _set_task_fields(
            task_id,
            verify_total=res.get("total", 0),
            verify_passed=res.get("passed", 0),
            verify_failed=res.get("failed", 0),
            verify_skipped=res.get("skipped", 0),
            verify_items=[{k: it.get(k) for k in ("type", "raw", "ok", "detail")}
                          for it in res.get("items", [])],
        )
        print(f"[Orchestrator] 任务 #{task_id} 验收:{res.get('passed',0)}/{res.get('total',0)} 过，"
              f"{res.get('failed',0)} 败，{res.get('skipped',0)} 待人工")
        return res
    except Exception as e:
        print(f"[Orchestrator] 验收执行异常（不影响收尾）: {e}")
        return {}


# ---------------- 沉淀箱（B1：快车道三行沉淀，由文档岗批量消费） ----------------
DIGEST_FILE = os.path.join(_BASE_DIR, "pending_digest.jsonl")
_DIGEST_LOCK = threading.Lock()


_DIGEST_KEY_ALIASES = {
    "结论": "conclusion", "结论要点": "conclusion", "核心结论": "conclusion",
    "要点": "points", "关键要点": "points", "可入要点": "points",
    "档案": "archive", "档案路径": "archive", "档案位置": "archive",
    "产出": "archive", "产出路径": "archive",
}
# 列表前缀:模型常写「- 结论:…」「1. 结论:…」「• 结论:…」
_DIGEST_LIST_MARK_RE = re.compile(r"^\s*(?:[-*•·]|\d+[.、)])\s*")


def _clean_digest_value(value: str) -> str:
    """去掉 markdown 粗体与包裹反引号，保留值本身的其余内容。"""
    v = str(value or "").strip().replace("**", "")
    if v.startswith("`"):
        end = v.find("`", 1)
        if end > 0:
            return v[1:end].strip()
        return v[1:].strip()
    return v


def _extract_digest(report: str) -> Dict[str, str]:
    """从回报的【沉淀】段解析三行:结论 / 要点 / 档案。

    兼容三种写法（2026-12-04 修正）:
      ① 顶格「结论:…」；② 列表「- 结论:…」「1. 结论:…」；③ markdown 粗体「**结论**：…」
    键名兼容「档案 / 档案路径 / 产出路径」等别名。缺失字段留空串。
    """
    body = str(report or "")
    out = {"conclusion": "", "points": "", "archive": ""}
    if "【沉淀】" not in body:
        return out
    seg = body.split("【沉淀】", 1)[1]
    for line in seg.splitlines()[:14]:
        text = _DIGEST_LIST_MARK_RE.sub("", line).strip()
        if not text:
            continue
        text = text.replace("**", "")
        m = re.match(r"^([^:：]{1,10})[:：]\s*(.*)$", text)
        if not m:
            continue
        field = _DIGEST_KEY_ALIASES.get(m.group(1).strip())
        if not field:
            continue
        out[field] = _clean_digest_value(m.group(2))
    return out


def append_digest(task_id: str, report: str, project: str = "",
                  session_id: str = "") -> None:
    """追加一条沉淀:应用侧真源 + 仓库侧副本（供文档岗批量消费）。

    仓库侧条数达到 5 的整数倍时，向主控推一条提示（不自动唤醒），
    提醒"可按批派文档入库"，避免每个任务都派一次文档岗。
    """
    try:
        d = _extract_digest(report)
        row = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "task_id": str(task_id),
               "project": str(project or "")}
        row.update(d)
        # 可观测性:标记本条是否真带了三行沉淀（缺沉淀时字段全空，便于统计"沉淀合格率"）
        row["has_digest"] = bool(d.get("conclusion") or d.get("points") or d.get("archive"))
        with _DIGEST_LOCK:
            with open(DIGEST_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

        # ---- 仓库侧副本（B2）----
        try:
            import api_server as _api_repo
            _repo = str(getattr(_api_repo, "REPOSITORY_PATH", "") or "")
        except Exception:
            _repo = ""
        _n = -1
        # 只有真解析出沉淀内容才写仓库侧工作副本；空沉淀只留应用侧审计，
        # 否则文档岗会消费到一条只有 task_id 的空行。
        if _repo and row.get("has_digest"):
            try:
                import digest_box
                # 按项目分流:项目内任务写项目根，全局任务写仓库根（多项目并行不混装）
                _n = digest_box.append(_repo, project, row)
            except Exception as _de:
                print(f"[Orchestrator] 仓库侧沉淀写入失败（不影响收尾）: {_de}")
        # ---- 单个项目攒够 5 条提醒一次批量入库 ----
        # 【2026-12-04】仅在"没有其它任务在跑"时才提醒:
        #   否则提醒会插进正在执行的任务中间，诱发主控立刻再派一个角色，
        #   造成两个角色并行、派单窗口互相顶替（实测 10:00 那次）。
        _others_running = 0
        try:
            with _RUNNING_LOCK:
                _others_running = len([t for t in _RUNNING_TASKS if t != str(task_id)])
        except Exception:
            _others_running = 0
        if _n > 0 and _n % 5 == 0 and session_id and _others_running == 0:
            try:
                import digest_box as _db
                _msg = (f"「{project or '全局'}」沉淀箱已积压 {_n} 条"
                        f"（{_db.target_path(_repo, project)}），可派文档岗按批入库一次，不必逐任务派。")
                # 【2026-12-08】改为通知队列:不与任务报告抢主控上下文，下一轮合并注入
                try:
                    import system_notice as _sn
                    _sn.push(project or "default", _msg, key=f"digest_backlog:{project}")
                except Exception as _ne:
                    print(f"[Orchestrator] 通知入队失败（忽略）: {_ne}")
            except Exception as _pe:
                print(f"[Orchestrator] 沉淀批量提醒推送失败（不影响收尾）: {_pe}")
        elif _n > 0 and _n % 5 == 0 and _others_running:
            print(f"[Orchestrator] 沉淀箱已积压 {_n} 条，但有 {_others_running} 个任务在执行，暂不提醒")
    except Exception as e:
        print(f"[Orchestrator] 沉淀写入失败（不影响收尾）: {e}")

def _atomic_write_json(path: str, data: Any) -> None:
    """原子写:先写 .tmp 再 os.replace,避免写入中断导致文件截断"""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

class SessionWriter:
    """会话文件读写:单例写锁（RLock）+ 原子写;读也加锁"""

    _lock = _IO_LOCK

    @classmethod
    def read(cls, path: str, default: Any = None) -> Any:
        with cls._lock:
            if not os.path.exists(path):
                return default
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"[Orchestrator] 会话读取失败 {path}: {e}")
                return default

    @classmethod
    def write(cls, path: str, data: Any) -> None:
        with cls._lock:
            _atomic_write_json(path, data)

    @classmethod
    def append(cls, path: str, msg: dict) -> dict:
        """追加一条消息（读-改-写在同一把锁内,覆盖"追加 + 触发唤醒",落盘文件永不截断）"""
        with cls._lock:
            data = cls.read(path, default=None)
            if not isinstance(data, dict):
                data = {"messages": []}
            if not isinstance(data.get("messages"), list):
                data["messages"] = []
            item = dict(msg or {})
            item.setdefault("ts", time.time())
            data["messages"].append(item)
            data["updated_at"] = item["ts"]
            _atomic_write_json(path, data)
            return data

def main_session_path() -> str:
    """主会话文件（永久保留,禁止清空/截断）"""
    return os.path.join(SESSIONS_DIR, MAIN_SESSION_NAME)

def task_dir(task_id: str, project_name: str = "") -> str:
    """单个任务目录（T-273 新老并存）:
      显式 project_name → sessions/tasks/<项目>/<任务号>（新布局，创建时用）；
      不传 → 自动定位（任务线程上下文 → 当前项目 → 根老任务 → 其它项目）"""
    if project_name:
        return _task_dir_in_project(project_name, task_id)
    return _resolve_task_dir(task_id)

def task_file(task_id: str, kind: str, project_name: str = "") -> str:
    """次级会话文件（dev / review / meta）"""
    return os.path.join(task_dir(task_id, project_name), f"{_safe_name(kind)}.json")
# ---------------- 次级记忆持久化（对齐主模型 latest_chat_history_{项目}.json） ----------------

def _clean_name(name: Any) -> str:
    """文件名净化:与 api_server.get_project_history_file 同源同正则"""
    keep = re.sub(r'[^a-zA-Z0-9\u4e00-\u9fa5_-]', "_", str(name or ""))
    return keep or "default"


def secondary_history_path(slot: int, project_name: str = "") -> str:
    """次级记忆持久化文件:{BASE}/latest_secondary_history_{项目}_{角色}.json

    - 命名对齐主模型 latest_chat_history_{项目}.json;含角色维度,避免角色串台;
    - 项目名净化与 api_server.get_project_history_file 同源;
    - 角色名取该槽位 persona_name,缺失回退 slot{N}。
    """
    proj = _clean_name(project_name or "default")
    role = ""
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
        role = str(cfg.get("persona_name", "") or "").strip()
    except Exception:
        role = ""
    if not role:
        role = f"slot{int(slot)}"
    return os.path.join(_BASE_DIR, f"latest_secondary_history_{proj}_{_clean_name(role)}.json")


# ---------------- 次级账本（与主控 msg_ledger 同一底层） ----------------
_SEC_DIGEST_PREFIX = "【次级历史摘要】"


def _secondary_ledger_session(slot: int) -> str:
    return f"sec_slot{int(slot)}"


def _normalize_secondary_messages(messages: List[dict]) -> List[dict]:
    """把次级账本统一成与主控相同的 user/assistant 消息。

    旧版一条记录形如 {"role":"assistant","content":"用户问:...\\n回答:..."}；
    这里拆成 user + assistant 两条，后续压缩器、历史注入和前端读取都走同一格式。
    """
    out: List[dict] = []
    for m in (messages or []):
        if not isinstance(m, dict):
            continue
        if str(m.get("msg_type") or "") in ("think", "ai", "tool"):
            continue
        c = str(m.get("content") or "")
        ts = m.get("timestamp") or m.get("ts")
        if str(m.get("role") or "") != "user" and c.startswith("用户问:") and "\n回答:" in c:
            ask_raw, ans_raw = c.split("\n回答:", 1)
            ask = ask_raw[len("用户问:"):]
            ans = ans_raw[len("回答:"):] if ans_raw.startswith("回答:") else ans_raw
            out.append({"role": "user", "content": ask, "timestamp": ts})
            out.append({"role": "assistant", "content": ans, "timestamp": ts})
            continue
        role = str(m.get("role") or "assistant")
        # Native mode stores tool results as role=tool. Older secondary
        # normalization turned them into assistant; repair that legacy shape.
        if role == "assistant" and m.get("tool_call_id") and not m.get("tool_calls"):
            role = "tool"
        if role not in ("user", "assistant", "system", "tool"):
            role = "assistant"
        item = dict(m)
        item["role"] = role
        if ts is not None:
            item["timestamp"] = ts
        out.append(item)
    return out


def _save_secondary_state(slot: int, project_name: str, messages: List[dict],
                          digest: str = "") -> None:
    """把次级消息写入账本，摘要与主控一样保存到 sessions/digest。"""
    try:
        import msg_ledger as _ml
        proj = str(project_name or "default")
        if digest:
            try:
                import context_compactor as _cc
                _cc.save_digest(proj, _secondary_ledger_session(slot), str(digest))
            except Exception as _de:
                print(f"[Orchestrator] 次级摘要保存失败: {_de}")
        out = _normalize_secondary_messages(messages)
        _ml.save(proj, _secondary_ledger_session(slot), out, max_chars=10 ** 9)
    except Exception as e:
        try:
            print(f"[Orchestrator] 次级账本保存失败: {e}")
        except Exception:
            pass


def _legacy_secondary_state(slot: int, project_name: str = ""):
    path = secondary_history_path(slot, project_name)
    data = SessionWriter.read(path, default=None)
    if isinstance(data, list):
        return [m for m in data if isinstance(m, dict)], ""
    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        return [m for m in data["messages"] if isinstance(m, dict)], str(data.get("digest") or "")
    return [], ""


# T-1572 加固:已知标记前缀白名单（工具执行结果 / 🔹 指令N执行结果），全/半角冒号由后续判据处理
_TAG_PFX_RE = re.compile(r'^\s*(?:🔹\s*)?(?:工具执行结果|指令\d+执行结果)')

def _strip_naked_tool_json(text: str) -> str:
    """【M1·根因修复·对齐主模型】剥离"无标记包裹的裸工具调用对象"文本块。

    背景:工具/插件模板会以「双下划线模板版本字段 + name + parameters」这种
    无中文标记的裸对象形态出现在模型输出里;现有净化只认「工具调用开始…结束」
    中文标记块 → 裸对象两头都抓不到,会被原样落盘、原样派发给次级对话。
    实现（2026-10-14 对齐主链路加固版，FIX-INTERRUPT-001-EXEC1）:
      ① 定位模板版本字段 → 向前取最近左花括号作为候选对象起点；
      ② 候选起点必须与字段同行且距离 ≤200 字符，跨行/过远一律视为正文引用 → 跳过不删；
      ③ 向后逐字符做括号配对（感知引号与反斜杠转义）；
      ④ 配对失败 → 跳过不删（旧实现此处从起点截到末尾，是"首轮之后内容全丢"的根因）；
      ⑤ 待删区间若跨轮次/工具结果边界（含「第N轮交互」或「工具执行结果」）→ 跳过不删；
      ⑥ 用 search_from 游标单调推进，跳过时不回头，避免死循环。
    最后收敛多余空行，避免历史里出现大片空白。
    本函数与 api_server.py 同名函数行为对齐（两文件互不 import 耦合）。
    """
    if not text:
        return text
    key = '"__template_version"'
    out = str(text)
    search_from = 0   # 搜索游标:跳过时不回头，避免死循环
    guard = 0
    while guard < 500:
        guard += 1
        pos = out.find(key, search_from)
        if pos < 0:
            break
        start = out.rfind("{", 0, pos)
        # 约束1:候选起点必须存在、与字段同行、且距离 ≤200 字符，否则视为正文引用 → 跳过不删
        # 约束1b（T-1572）:候选起点同行之前若是「参数名:值」形态（冒号前不含中文），说明该对象是
        #   参数行内的 JSON 值而非裸工具调用对象 → 跳过不删（防 T-1569 补全后参数值含模板版本字段被误剥）；
        #   已知标记前缀（如「工具执行结果:」「🔹 指令N执行结果:」）不属参数行，仍照常剥离。
        _pfx = out[out.rfind("\n", 0, start if start >= 0 else 0) + 1:start] if start >= 0 else ""
        _is_param_line = (":" in _pfx or "\uFF1A" in _pfx) and not _TAG_PFX_RE.match(_pfx)
        if start < 0 or "\n" in out[start:pos] or (pos - start) > 200 or _is_param_line:
            search_from = pos + len(key)
            continue
        depth = 0
        in_str = False
        esc = False
        end = -1
        for i in range(start, len(out)):
            ch = out[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        # 约束2:配对失败 → 跳过不删（宁可留残留，绝不截断后续内容）
        if end < 0:
            search_from = pos + len(key)
            continue
        segment = out[start:end]
        # 约束3:待删区间跨轮次/工具结果边界 → 说明锚定到了正文，跳过不删
        if ("【第" in segment and "轮交互】" in segment) or "工具执行结果" in segment:
            search_from = pos + len(key)
            continue
        out = out[:start] + out[end:]
        search_from = start   # 删除成功后从删除点继续搜索后续残留
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    return out.strip()
def _load_secondary_history(slot: int, project_name: str = "") -> List[dict]:
    """读次级历史：优先账本；旧 latest_secondary_history 文件仅作一次性迁移来源。"""
    proj = str(project_name or "default")
    try:
        import msg_ledger as _ml
        raw = _ml.load(proj, _secondary_ledger_session(slot))
        msgs = [m for m in raw
                if not str(m.get("content") or "").startswith(_SEC_DIGEST_PREFIX)]
        if msgs:
            return _normalize_secondary_messages(msgs)
        if raw:
            return []
    except Exception:
        pass
    # 旧文件迁移：读一次 → 写入账本 → 原文件改名，避免重复迁移
    legacy, digest = _legacy_secondary_state(slot, proj)
    if legacy:
        _save_secondary_state(slot, proj, legacy, digest)
        try:
            _old_path = secondary_history_path(slot, proj)
            if os.path.exists(_old_path):
                os.replace(_old_path, _old_path + ".migrated")
        except Exception:
            pass
        return _normalize_secondary_messages(legacy)
    return []


def _ctx_config() -> dict:
    """轻量读 config.json（避免依赖 api_server 的全局态）。"""
    try:
        import json as _j, os as _o, sys as _s
        base = _o.path.dirname(_s.executable) if getattr(_s, "frozen", False) else _o.path.dirname(_o.path.abspath(__file__))
        p = _o.path.join(base, "config.json")
        if _o.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return _j.load(f)
    except Exception:
        pass
    return {}


def _load_secondary_digest(slot: int, project_name: str = "") -> str:
    """读次级摘要（账本特殊 system 条目；兼容旧文件）。"""
    proj = str(project_name or "default")
    try:
        import context_compactor as _cc
        _dig = _cc.load_digest(proj, _secondary_ledger_session(slot))
        if _dig:
            return _dig
    except Exception:
        pass
    try:
        import msg_ledger as _ml
        raw = _ml.load(proj, _secondary_ledger_session(slot))
        for m in raw:
            c = str(m.get("content") or "")
            if c.startswith(_SEC_DIGEST_PREFIX):
                return c[len(_SEC_DIGEST_PREFIX):].lstrip("\n")
        if raw:
            return ""
    except Exception:
        pass
    try:
        legacy, digest = _legacy_secondary_state(slot, proj)
        return digest or ""
    except Exception:
        return ""


def _purify_secondary_text(text: str) -> str:
    """次级记忆落盘前净化（完全对齐主模型 api_server.py L2955-2996 的 9 条正则）

    - 触发时机:只在 _run_task 收尾拼装「用户问:…\n回答:…」落盘 content 前调用;
    - 当轮不剥离保证:当轮流式（ai_output_stream / ai_reasoning）完全不经过本函数,
      前端实时显示原样不受影响;只有落盘进记忆文件时才做净化;
    - 与主模型逐字同构:①轮次标记 ②工具调用原文块 ③空行收敛 ④裸工具JSON
      ⑤read_file 成功 ⑥read_file 失败 ⑦编辑/写入/创建/删除/重命名 ⑧RAG 检索 ⑨命令输出;
    - 目的:防止大文件、长命令、编辑内容撑爆模型上下文窗口（与主模型口径完全一致）。
    """
    if not text:
        return text
    import re
    out = str(text)
    # ① 去掉「第N轮交互 / AI输出:」轮次标记（只留正文,多轮之间自然换行）
    out = re.sub(r'【第\d+轮交互】\s*\n?AI输出[::]\s*', '', out)
    # ② 工具调用原文块 → 压成一行结构摘要
    #   T-1538【对齐主控 T-1526 关键决策2】压缩不是清空:工具名与成败必须留痕，不允许整块删除；
    #   工具名取块内「工具名称:」；成败取「本块在本轮中的序号 = 指令N」对应的 ✅/❌；
    #   对不齐落「未确认」，不借首条结果兜底（防把他块成败安到本块头上）。
    #   轮界定位:条① 已抹掉轮次标记，无法复用主控的标记定界法，改为「块后第一个结果段 = 本轮结果段」。
    _tk_o = chr(0x3010) + "工具调用" + "开始"
    def _tk_summary(_m):
        _blk = _m.group(0)
        _nm = re.search(r'工具名称[:\uFF1A]\s*([^\n\r]+)', _blk)
        _name = _nm.group(1).strip() if _nm else "未知工具"
        _s = _m.string
        _head = "工具执行结果"
        _prev = _s.rfind(_head, 0, _m.start())
        _s0 = _prev + len(_head) if _prev != -1 else 0
        _seq = len(re.findall(re.escape(_tk_o), _s[_s0:_m.start()])) + 1
        _state = "未确认"
        _rs = _s.find(_head, _m.end())
        if _rs != -1:
            _rs2 = _s.find(_head, _rs + len(_head))
            _seg = _s[_rs:(_rs2 if _rs2 != -1 else len(_s))]
            _hit = re.search(r'🔹 指令' + str(_seq) + r'执行结果[:\uFF1A]\s*([✅❌])', _seg)
            if _hit:
                _state = "失败" if _hit.group(1) == "❌" else "成功"
        # T-1569【用户拍板 B·标记后补全】与主控 api_server.py 的 _tk_summary 同口径，由单行摘要改
        #   「标准调用格式骨架」落盘:目的——历史里给出可模仿的正确调用形状。
        #   硬前置是 _build_secondary_history_text 外层「【历史记录·仅作格式参考·勿重复执行】」包裹标记
        #   （T-1569 已先落，无该标记不得单独合入本段）。
        #   仍守关键决策2「压缩不是清空」:工具名、参数、成败三样全留痕，缺一不可。
        #   参数只留骨架:逐行截断 + 行数封顶，防大文件内容/长命令把上下文重新撑爆
        #   （否则等于逆转 T-1526 摘要化的立意）。
        #   标记沿用本文件 chr(0x3010) 拼接约定:源码不出现连续完整标记（对齐本函数上方 _tk_o 写法）。
        _PARAM_MAX_LINES = 10      # 参数行数上限；如需改走配置中心须另派（本轮限定只动落盘链路）
        _PARAM_MAX_CHARS = 120     # 单参数行字符上限；同上
        _tk_c = chr(0x3010) + "工具调用" + "结束" + chr(0x3011)
        _plines = []
        _pm = re.search(r'参数列表[:\uFF1A][ \t]*\n?([\s\S]*)', _blk)
        if _pm:
            _pbody = _pm.group(1)
            _pci = _pbody.rfind(_tk_c)
            if _pci != -1:
                _pbody = _pbody[:_pci]
            for _ln in _pbody.splitlines():
                _ln = _ln.strip()
                if not _ln:
                    continue
                if len(_ln) > _PARAM_MAX_CHARS:
                    _ln = _ln[:_PARAM_MAX_CHARS] + "…（已截断）"
                _plines.append(_ln)
                if len(_plines) >= _PARAM_MAX_LINES:
                    _plines.append("……（其余参数已省略）")
                    break
        _out = [_tk_o + chr(0x3011), "工具名称:" + _name, "参数列表:"]
        _out.extend(_plines if _plines else ["（无参数）"])
        _out.append(_tk_c)
        _out.append("🔧 执行结果:" + _state)
        return "\n".join(_out) + "\n"
    out = re.sub(r'【工具调用[^\n]*】[\s\S]*?【工具调用[^\n]*】\s*', _tk_summary, out)
    # ③ 收敛连续空行,避免历史里出现大片空白
    out = re.sub(r'\n{3,}', '\n\n', out).strip()
    # ④ 剥离"无标记包裹的裸工具调用对象"(模板版本字段形态)
    out = _strip_naked_tool_json(out)
    # ⑤ 读取文件成功 → 摘要(兼容全角/半角冒号,覆盖当前项目/全局/白名单/仓库根/全路径/跨目录)
    out = re.sub(
        r'🔹 指令\d+执行结果[::]✅ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|文件)成功[::](.+?)\n[\s\S]*?(?=\n🔹 指令|\n【第|\Z)',
        r'🔹 执行结果:✅ 读取文件「\1」成功，完整内容已在对话中返回，可随时重新调用查看',
        out
    )
    # ⑥ 读取文件失败 → 摘要(替换长错误栈)
    out = re.sub(
        r'🔹 指令\d+执行结果[::]❌ 读取(?:当前项目文件|全局文件|全局白名单文件|仓库根目录文件|项目文件|仓库文件|文件)失败[::](.+?)\n[\s\S]*?(?=\n🔹 指令|\n【第|\Z)',
        r'🔹 执行结果:❌ 读取文件「\1」失败，可重新调用工具查看详细错误信息',
        out
    )
    # ⑦ 文件编辑/写入/创建/删除/重命名 → 摘要(避免大段 JSON/代码存入记忆)
    out = re.sub(
        r'🔹 指令\d+执行结果[::]✅ (?:edit_file|write_file|create_file|delete_file|rename_file)操作成功[::](.+?)\n[\s\S]*?(?=\n🔹 指令|\n【第|\Z)',
        r'🔹 执行结果:✅ \1操作成功，操作详情可查看操作日志',
        out
    )
    # ⑧ RAG 检索 → 摘要(避免大段检索结果占满记忆)
    out = re.sub(
        r'🔹 指令\d+执行结果[::]✅ 代码检索结果[::]\n[\s\S]*?(?=\n🔹 指令|\n【第|\Z)',
        r'🔹 执行结果:✅ 代码检索完成，匹配结果已在对话中返回，可随时重新检索',
        out
    )
    # ⑨ 命令执行 → 摘要(避免大段终端输出存入记忆)
    out = re.sub(
        r'🔹 指令\d+执行结果[::]✅ 命令执行成功[::]命令[::].+?标准输出[::][\s\S]*?(?=\n🔹 指令|\n【第|\Z)',
        r'🔹 执行结果:✅ 命令执行成功，输出结果已在对话中返回',
        out
    )
    # ⑩ T-1538 剥离行首残留的「工具执行结果:」前缀（全/半角冒号），与主控 api_server.py 逐字同口径
    #   【位置约束】必须后置在本函数条④ _strip_naked_tool_json 之后:该字样正是 _strip_naked_tool_json
    #   约束3 的越界屏障，前置会提前抹掉屏障（T-1528 在主控踩过并回滚，契约注释见 api_server.py L3565~3572）。
    #   条⑤~⑨ 五条兜底正则起点为「🔹 指令\d+执行结果」，不依赖该前缀，位置调整不影响命中。
    #   冒号用 \uFF1A 转义书写，避免全角冒号在编辑链路中被转成半角而削弱匹配。
    out = re.sub(r'(?m)^工具执行结果[:\uFF1A]\s*', '', out)
    # 剥离后可能残留空行，收尾再收敛一次（与主控 api_server.py 收尾口径一致）
    out = re.sub(r'\n{3,}', '\n\n', out).strip()
    return out


def strip_tool_result_blocks(text: str) -> str:
    """展示净化:剥离次级落盘串里的「工具执行结果:…」段（只给前端展示用，记忆文件保留完整串）

    - 触发场景:api_server 的 /api/orch/secondary_history 返回前调用（展示净化，非落盘净化）；
    - 与落盘解耦:本函数只读不改，_append_secondary_msg 落盘内容与 _purify_secondary_text 均不受影响；
    - 切分规则:逐行扫描，行首（去前导空白后）命中「工具执行结果:」→ 进入丢弃态，
      该行与后续"带前导空白"的续行（工具输出的多行结果）一并丢弃；
      遇到"非缩进且非空"的行（视为下一段 AI 正文）→ 退出丢弃态并保留该行；
    - 目的:前端只看到 AI 正文，不再把「工具执行结果:…」铺上屏（口径:拼接内容只进记忆文件）。
    """
    _t = str(text or "")
    if not _t or "工具执行结果:" not in _t:
        return _t
    _kept: List[str] = []
    _dropping = False
    for _line in _t.split("\n"):
        if _line.strip().startswith("工具执行结果:"):
            _dropping = True
            continue
        if _dropping:
            if _line.strip() and not _line[:1].isspace():
                _dropping = False
            else:
                continue
        _kept.append(_line)
    return "\n".join(_kept).strip()


def _secondary_compaction_params(slot: int):
    """读取次级槽位的 token 压缩参数，供所有历史落盘路径共用。"""
    _win = 1000000
    _ratio, _retain, _sum_cap = 0.5, 0.15, 20000
    try:
        _ctx_cfg = (_ctx_config().get("context") or {})
        _slot_cfg = {}
        try:
            from model_registry import get_slot_config
            _slot_cfg = get_slot_config(int(slot)) or {}
        except Exception:
            pass
        _win = int(
            _slot_cfg.get("context_window_tokens")
            or _ctx_cfg.get("context_window_tokens", 1000000)
            or 1000000
        )
        _sc = _slot_cfg.get("compaction") or {}
        _ratio = float(_slot_cfg.get("compact_threshold_ratio")
                       or _sc.get("threshold_ratio") or _ratio)
        _retain = float(_slot_cfg.get("compact_retain_ratio")
                        or _sc.get("retain_ratio") or _retain)
        _sum_cap = int(_sc.get("summary_max_chars") or _sum_cap)
    except Exception:
        pass
    return _win, _ratio, _retain, _sum_cap


def _append_secondary_msg(slot: int, project_name: str, content: str) -> None:
    """追加一条次级记忆(结构与主模型 latest_chat_history_{项目}.json 逐字同构)

    - 外层结构:纯数组 [{"content": str, "timestamp": 毫秒 int}],与主模型完全一致;
    - 条目粒度:1 条 = 1 轮(用户问 + 回答,必要时追加"工具执行结果:"段),不再拆成两条;
    - content 拼装由调用方负责(如 f"用户问:{ask}\\n回答:{answer}"),本函数只做落盘;
    - 条数上限由全局次级历史配置控制;
    - 复用 SessionWriter 底座:单写锁(_IO_LOCK 为 RLock,read 可重入) + 原子写(_atomic_write_json)。
    - 兼容:文件内既有旧结构({"messages":[...]})时由 _load_secondary_history 归一读出,
      回写统一为新格式(纯数组),老条目靠回读侧兼容识别,不丢历史。
    """
    path = secondary_history_path(slot, project_name)
    rounds = 10
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
        rounds = 10
    except Exception:
        rounds = 10
    # 【2026-12-13】token 压力同步压缩（阈值/保留按槽位配置）
    _win, _ratio, _retain, _sum_cap = _secondary_compaction_params(slot)
    with _IO_LOCK:
        msgs = _load_secondary_history(slot, project_name)
        digest = _load_secondary_digest(slot, project_name)
        ts = int(time.time() * 1000)
        msgs.extend(_normalize_secondary_messages([
            {"role": "assistant", "content": str(content or ""), "timestamp": ts}
        ]))
        _save_secondary_state(slot, project_name, msgs, digest)
    try:
        _run_sub_compaction(int(slot), project_name, _win, _ratio, _retain, _sum_cap)
    except Exception as _ce:
        print(f"[Compactor] 次级压缩失败（保留原样）: {_ce}")


def _sub_log(event: str, **kw) -> None:
    try:
        import json as _j, time as _t, os as _o
        _d = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "logs")
        _o.makedirs(_d, exist_ok=True)
        rec = {"ts": _t.strftime("%Y-%m-%d %H:%M:%S"), "event": event}
        rec.update({k: v for k, v in kw.items() if isinstance(v, (int, float, str, bool))})
        with open(_o.path.join(_d, "compaction_events.jsonl"), "a", encoding="utf-8") as _f:
            _f.write(_j.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _run_sub_compaction(slot: int, project_name: str, window: int,
                        threshold_ratio: float, retain_ratio: float,
                        summary_max_chars: int) -> None:
    """次级历史压缩：复用主控同一套 compact_sync，且不再持有 _IO_LOCK 做网络调用。

    压缩摘要可能耗时数十秒；持锁期间前端读取次级历史会阻塞事件循环。
    因此这里与主控一致，直接调用 msg_ledger 版 compact_sync，让文件锁只在
    load/save 的短暂 I/O 阶段持有。
    """
    try:
        import context_compactor_tokens as _cct
        _rest = _cct.compact_sync(
            str(project_name),
            _secondary_ledger_session(int(slot)),
            int(slot),
            int(window),
            float(threshold_ratio),
            float(retain_ratio),
            max_summary_chars=int(summary_max_chars or 20000),
            event_prefix="sub_",
        )
        if _rest is not None:
            print(f"[Compactor] 次级槽位{slot} 已复用主控 compact_sync 完成压缩", flush=True)
    except Exception as e:
        print(f"[Compactor] 次级压缩失败（保留原样）: {e}")
        _sub_log("sub_error", slot=slot, msg=str(e)[:300])


# ============================ 角色池（自适应） ============================

def _limits() -> Dict[str, int]:
    """硬终止参数:runtime 节可覆盖（max_rework / task_timeout_sec / sub_session_rounds）"""
    result = dict(_DEFAULT_LIMITS)
    try:
        from model_registry import load_models_config
        runtime = (load_models_config() or {}).get("runtime") or {}
        if isinstance(runtime, dict):
            for k in list(result.keys()):
                v = runtime.get(k)
                if isinstance(v, int) and v >= 0:
                    result[k] = v
    except Exception as e:
        print(f"[Orchestrator] 读取 runtime 失败,用默认值: {e}")
    return result


# 任务目录清理默认参数（可由 tasks_config.json 覆盖,不硬编码）
_DEFAULT_TASKS_CONFIG = {
    "max_task_dirs": 100,
    "prune_on_create": True,
}

def _tasks_config() -> Dict[str, Any]:
    """任务目录清理参数:tasks_config.json 可覆盖（缺失走默认）

    【2026-10-13 新增】与 _limits() 同构:先 copy 默认值 → try 读文件 → 异常打印回退。
    按用户拍板 Q6:独立配置文件（与 memory_config.json 同级），前端可改。
    """
    result: Dict[str, Any] = dict(_DEFAULT_TASKS_CONFIG)
    try:
        cfg_path = os.path.join(_BASE_DIR, "tasks_config.json")
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
            if isinstance(cfg, dict):
                v = cfg.get("max_task_dirs")
                if isinstance(v, int) and v > 0:
                    result["max_task_dirs"] = v
                v = cfg.get("prune_on_create")
                if isinstance(v, bool):
                    result["prune_on_create"] = v
    except Exception as e:
        print(f"[Orchestrator] 读取 tasks_config 失败,用默认值: {e}")
    return result


# 上下文截断默认参数（可由 config.json 的 orchestrator.context_limits 节覆盖,不硬编码）
_DEFAULT_CONTEXT_LIMITS = {
    "secondary_summary": 400,
    "review_dev_report": 12000,
    "judge_dev_report": 8000,
    "judge_review_opinion": 8000,
    "decide_dev_report": 8000,
}

def _context_limits() -> Dict[str, int]:
    """上下文截断参数:config.json 的 orchestrator.context_limits 节可覆盖（缺失走默认）"""
    result = dict(_DEFAULT_CONTEXT_LIMITS)
    try:
        cfg_path = os.path.join(_BASE_DIR, "config.json")
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
            section = (cfg.get("orchestrator") or {}).get("context_limits") or {}
            if isinstance(section, dict):
                for k in list(result.keys()):
                    v = section.get(k)
                    if isinstance(v, int) and v > 0:
                        result[k] = v
    except Exception as e:
        print(f"[Orchestrator] 读取 context_limits 失败,用默认值: {e}")
    return result


def probe_slot(slot: int, force: bool = False) -> tuple:
    """极短探针（不阻断主流程）:复用 chat_with,结果带 TTL 缓存,避免每次派发都烧 token"""
    now = time.time()
    cached = _PROBE_CACHE.get(int(slot))
    if cached and not force and (now - cached.get("ts", 0)) < _PROBE_TTL:
        return cached.get("ok", False), cached.get("msg", "")
    ok, msg = False, ""
    try:
        from llm_client import chat_with
        resp = chat_with(int(slot), [{"role": "user", "content": "ping"}],
                         temperature=0.0, max_tokens=64)
        try:
            content = resp["choices"][0]["message"]["content"] or ""
            reasoning = resp["choices"][0]["message"].get("reasoning_content", "") or ""
        except Exception:
            content = str(resp)[:100]
            reasoning = ""
        # 兼容推理型模型:max_tokens 16→64 给正式输出留空间;reasoning_content 非空也视为可用
        ok = bool(str(content).strip()) or bool(str(reasoning).strip())
        msg = "可用" if ok else "返回为空"
    except Exception as e:
        ok, msg = False, str(e)[:150]
    _PROBE_CACHE[int(slot)] = {"ok": ok, "msg": msg, "ts": now}
    return ok, msg

def build_role_pool(with_probe: bool = False) -> List[Dict[str, Any]]:
    """自适应角色池:api_url + model_name + api_key + persona_name 全非空即入池。

    代码不判断角色含义 → 由主控读清单自主分发（与"角色匹配自适应"口径一致）。
    """
    try:
        from model_registry import load_models_config
        data = load_models_config() or {}
    except Exception as e:
        print(f"[Orchestrator] 读取模型配置失败: {e}")
        return []
    pool: List[Dict[str, Any]] = []
    for m in data.get("models", []) or []:
        if not isinstance(m, dict):
            continue
        needed = ("api_url", "model_name", "api_key", "persona_name")
        if any(not str(m.get(k, "") or "").strip() for k in needed):
            continue
        try:
            slot_no = int(m.get("slot", 0) or 0)
        except (TypeError, ValueError):
            continue
        pool.append({
            "slot": slot_no,
            "display_name": str(m.get("display_name", "") or f"模型{slot_no}"),
            "model_name": str(m.get("model_name", "") or ""),
            "persona_name": str(m.get("persona_name", "") or ""),
            "available": True,
        })
    pool.sort(key=lambda x: x["slot"])
    if with_probe:
        for item in pool:
            ok, _msg = probe_slot(item["slot"])
            item["available"] = bool(ok)
    return pool

def match_role_slot(pool: List[Dict[str, Any]], keyword: str,
                    exclude: Optional[List[int]] = None) -> Optional[int]:
    """兜底:按人设名 / 显示名子串就近匹配（仅当主控未给或给错槽位时使用,不静默乱派）"""
    # 【2026-12-05】容忍任务单写成「派给:@开发」——剥掉前导 @/＠ 再匹配
    kw = str(keyword or "").strip().lstrip("@＠").strip()
    if not kw:
        return None
    skip = set(int(x) for x in (exclude or []))
    for item in pool:
        if item["slot"] in skip or not item.get("available", True):
            continue
        # 用 .get 兜底:池项缺少 display_name 时不应抛 KeyError（2026-12-04 加固）
        if kw in str(item.get("persona_name") or "") or kw in str(item.get("display_name") or ""):
            return int(item["slot"])
    return None

def pool_brief(pool: List[Dict[str, Any]]) -> str:
    """生成交给主控的《可用角色清单》文本"""
    if not pool:
        return "(空:无可用角色)"
    lines = []
    for item in pool:
        flag = "可用" if item.get("available", True) else "上次失败"
        lines.append(f"- 槽位{item['slot']} | {item['display_name']} | 人设:{item['persona_name']} | {flag}")
    return "\n".join(lines)

# ============================ 标记头与三档压缩 ============================

def dispatch_header(target: str, task_id: str, round_no: int, round_total: int) -> str:
    """派发标记头:目标槽位 + 任务号 + 轮次"""
    return DISPATCH_HEADER_TPL.format(target=target, task_id=task_id,
                                      round_no=round_no, round_total=round_total)

def report_header(sender: str, task_id: str, round_no: int) -> str:
    """回报标记头:来源 + 任务号 + 轮次"""
    return REPORT_HEADER_TPL.format(sender=sender, task_id=task_id, round_no=round_no)

def _l2_compress(msg: dict) -> str:
    """L2:中段消息压成单行摘要"""
    content = str(msg.get("content", "") or "")
    head = content.split("\n", 1)[0][:80]
    who = msg.get("header", "") or msg.get("role", "")
    return f"[历史摘要] {who} {head}".strip()

def build_main_context(session_id: str, task_id: str = "") -> List[dict]:
    """三档压缩后的「注入视图」（不改落盘文件;用户插话永不压缩）"""
    data = SessionWriter.read(main_session_path(), default={"messages": []})
    msgs = list((data or {}).get("messages") or []) if isinstance(data, dict) else []
    if not msgs:
        return []
    tail = msgs[-L2_SINGLE_COUNT:]
    head_set = set(id(x) for x in tail[-L1_RAW_COUNT:])
    view: List[dict] = []
    for m in tail:
        if not isinstance(m, dict):
            continue
        if id(m) in head_set:
            continue
        if m.get("role") == "user":
            view.append({"role": "user", "content": str(m.get("content", ""))})
        else:
            view.append({"role": "system", "content": _l2_compress(m)})
    for m in tail[-L1_RAW_COUNT:]:
        if not isinstance(m, dict):
            continue
        view.append({"role": m.get("role", "assistant"), "content": str(m.get("content", ""))})
    return view
# ============================ 任务状态记录层（3 态 + 异常兜底） ============================

def _task_meta_path(task_id: str, project_name: str = "") -> str:
    return task_file(task_id, "meta", project_name)

def _new_task_id(project_name: str = "") -> str:
    """按「项目目录」生成 T-XXX 序号（项目内单调递增，永不复用；T-273 按项目独立编号）

    【2026-10-13 编号机制改造·按用户拍板 Q5】:
      原算法「从 1 找最小空号」在目录出现空洞时会复用编号（同一 #T-XXX 指向过
      两个不同任务，日志/前端排障无法区分）；本次改为「扫描现存目录取 max + 1」，
      保证:
        - 编号单调递增，永不复用（删任意旧目录后新号仍向下走）；
        - 4 位编号（T-1000）自动兼容（f-string 的 :03d 是"至少 3 位"，非"截断到 3 位"）；
        - 整条链路（目录路径 / 消息头 / get_task / 反解 int(parts[1])）对编号长度零假设。
    """
    _ensure_dirs()
    # T-273: 取号只看目标项目自己的目录（sessions/tasks/<项目>/T-XXX），根下老任务不参与
    base = _project_tasks_dir(project_name)
    try:
        os.makedirs(base, exist_ok=True)
    except Exception:
        pass
    max_seq = 0
    try:
        for name in os.listdir(base):
            parts = str(name).split("-")
            if len(parts) == 2 and parts[0] == "T":
                try:
                    seq = int(parts[1])
                    if seq > max_seq:
                        max_seq = seq
                except (TypeError, ValueError):
                    continue
    except Exception:
        pass
    return f"T-{max_seq + 1:03d}"

def _prune_old_tasks() -> int:
    """惰性清理 sessions/tasks/ 目录（按用户拍板 Q1~Q4）

    - 上限:目录总数 > max_task_dirs 时触发（只删至上限）；
    - 只清终态:meta.state_name ∈ TERMINAL_STATES（"已闭环"/"已驳回"/"已中止"/"超时中止"）；
      **进行中任务永不清理**（硬约束 Q3）；
    - 排序:按 meta.created_at 升序（最旧优先删）；
    - 动作:shutil.rmtree 整个目录（不归档 —— Q2 拍板:档案=缓存，直接删）；
    - 保护:以下情形直接返回 0:
        ① prune_on_create=false（配置开关关闭）；
        ② 扫描目录失败；
        ③ 目录数 ≤ 上限（最常见路径）；
        ④ 全部为进行中（无法清则临时超限，等终态后回收）；
    - 返回:实际删除的目录数（仅用于日志打印，不参与逻辑）。
    """
    cfg = _tasks_config()
    if not cfg.get("prune_on_create", True):
        return 0
    limit = int(cfg.get("max_task_dirs", 100) or 100)
    if limit <= 0:
        return 0
    _ensure_dirs()
    terminal_items = []
    total = 0
    try:
        for name, dir_path in _iter_task_dirs():
            total += 1
            meta = SessionWriter.read(os.path.join(dir_path, "meta.json"), default=None)
            if not isinstance(meta, dict):
                continue
            if meta.get("state_name") not in TERMINAL_STATES:
                continue
            try:
                ts = float(meta.get("created_at") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            terminal_items.append((ts, str(name), dir_path))
    except Exception as e:
        print(f"[Orchestrator] 清理任务目录:扫描失败,跳过: {e}")
        return 0
    if total <= limit:
        return 0
    terminal_items.sort(key=lambda x: x[0])
    need = total - limit
    removed = 0
    for _ts, _name, _path in terminal_items:
        if removed >= need:
            break
        try:
            import shutil as _shutil
            _shutil.rmtree(_path, ignore_errors=True)
            removed += 1
            print(f"[Orchestrator] 任务目录清理:删除终态目录 {_name}（超过上限 {limit}）")
        except Exception as e:
            print(f"[Orchestrator] 任务目录清理:删除 {_name} 失败: {e}")
    return removed


def get_task(task_id: str, project_name: str = "") -> Optional[Dict[str, Any]]:
    """读取任务 meta 快照（新老并存:老任务在 sessions/tasks/T-XXX，新任务在 sessions/tasks/<项目>/T-XXX）"""
    meta = SessionWriter.read(_task_meta_path(task_id, project_name), default=None)
    return meta if isinstance(meta, dict) else None

def create_task(requirement: str, session_id: str = "default",
                project_name: str = "default",
                card: Optional[Dict[str, Any]] = None,
                main_turns: int = 0) -> Dict[str, Any]:
    """建任务:落 meta + 空的 dev/review 次级会话,入 [0] 待派发

    - project_name（新增,可选）:任务归属项目名，次级对话按「项目 × 槽位」双维度隔离；
      不传 → 视为 default（向后兼容旧调用）；旧任务 meta 无此字段同样视为 default。
    - card（B1,可选）:任务单（task_card.parse_card 的产物）。不传 → type/fast_lane 为空，
      全流程与改造前完全一致（旧链路零回归）。
    """
    _ensure_dirs()
    try:
        import mainline_ensure as _me0
        _me0.ensure_mainline()
    except Exception:
        pass
    limits = _limits()
    _card = dict(card) if isinstance(card, dict) else {}
    _type = str(_card.get("type") or "")
    _lane = str(_card.get("lane") or "")
    _fast = bool(_card.get("fast_lane", False))
    with _TASK_LOCK:
        # 【2026-10-13 新增】惰性清理:建任务时按 tasks_config.json 上限滚动删除最旧终态目录
        #   （用户拍板 Q4）；清理在编号分配之前，保证扫到的目录列表即为本次分配依据；
        #   同一把 _TASK_LOCK 内 → 与编号分配 + 落盘互斥，无并发窗口；
        #   双 try/except 保护:调用点包一层 + 函数内已包一层，清理永不影响建任务主流程。
        try:
            _prune_old_tasks()
        except Exception as e:
            print(f"[Orchestrator] 清理任务目录失败,不影响建任务: {e}")
        task_id = _new_task_id(project_name)
        now = time.time()
        meta: Dict[str, Any] = {
            "task_id": task_id,
            "session_id": _safe_name(session_id),
            "project_name": str(project_name or "default"),
            "requirement": str(requirement or ""),
            "state": STATE_DISPATCH_PENDING,
            "state_name": STATE_NAMES[STATE_DISPATCH_PENDING],
            # 【2026-10-13 D 项修正·回滚保留】以下两字段并非"只写不读":
            #   · rework_count → _push_state 内 SSE payload["rework"] + list_tasks 列表字段
            #   · degraded_review → _push_state 内 SSE payload["degraded"] + list_tasks 列表字段
            #   剃除会让前端静默失真（回炉数恒 0 / 降级恒 False），故回滚保留。
            "rework_count": 0,
            "degraded_review": False,
            "dev_slot": None,
            "created_at": now,
            "updated_at": now,
            "deadline_at": 0,  # 任务不设截止时间
            # 【B1】任务单与通道（为空 = 旧链路，行为不变）
            "card": _card,
            "type": _type,
            "lane": _lane,
            "fast_lane": _fast,
            "confirms": 0,
            "rework": 0,
            # 【B2】派发前主控与用户的往返轮数（确认预算的观测口径:越大说明"问得越多"）
            "main_turns": max(0, int(main_turns or 0)),
            "metrics_started_at": now,
            "history": [{"ts": now, "state": STATE_NAMES[STATE_DISPATCH_PENDING], "note": "任务创建"}],
        }
        # 仅落 meta（状态机依赖）；dev/review 旧会话文件已废弃，不再生成，杜绝新旧双写
        # T-273: 新任务落 sessions/tasks/<项目>/<任务号>/meta.json
        SessionWriter.write(_task_meta_path(task_id, project_name), meta)
    _push_state(task_id, meta)
    # 【阶段二 P1】建任务文档：即使任务单解析为空也建，保证详情不空白
    if not _card:
        print(f"[Orchestrator] 任务单未结构化，按需求原文建任务文档: {task_id}")
    try:
        import base_tools as _bt_td
        _doc_goal = str(_card.get("goal") or requirement or "").strip()
        _bt_td.task_open(goal=_doc_goal[:200] or f"任务 {task_id}",
                         done_when=str(_card.get("verify") or ""),
                         scope=str(_card.get("scope") or ""),
                         owner="", task_id=task_id)
    except Exception as _td_e:
        print(f"[Orchestrator] 任务文档创建失败（不影响任务）: {str(_td_e)[:120]}")
    return meta

def advance(task_id: str, state: int, note: str = "",
            state_name: Optional[str] = None, **extra) -> Dict[str, Any]:
    """统一流转入口:更新 state + 追加 history + SSE 推送"""
    with _TASK_LOCK:
        meta = get_task(task_id) or {"task_id": task_id, "session_id": "default", "history": []}
        meta["state"] = state
        meta["state_name"] = state_name or STATE_NAMES.get(state, str(state))
        meta["updated_at"] = time.time()
        for k, v in extra.items():
            meta[k] = v
        meta.setdefault("history", []).append({
            "ts": meta["updated_at"],
            "state": meta["state_name"],
            "note": str(note or ""),
        })
        # 【2026-10-13 瘦身】history 限长保留最近 20 条，防止任务 meta 无限增长（原"只写不读"的元凶）
        HISTORY_MAX = 20
        if len(meta["history"]) > HISTORY_MAX:
            meta["history"] = meta["history"][-HISTORY_MAX:]
        SessionWriter.write(_task_meta_path(task_id), meta)
    _push_state(task_id, meta)
    return meta

def finalize(task_id: str, name: str, note: str = "") -> Dict[str, Any]:
    """走终态:已闭环 / 已驳回 / 已中止 / 超时中止（state 统一记 5,state_name 区分）"""
    if name not in TERMINAL_STATES:
        name = "已中止"
    # 【阶段二 P1】终态回写任务文档：自动追加一条进度并更新状态，
    #   不依赖模型是否主动调用 task_append（模型愿意调也保留）。
    _doc_state = "待确认" if name == "已闭环" else "已中止"
    try:
        import base_tools as _bt_fin
        _bt_fin.task_append(str(task_id), f"任务{name}：{str(note or '')[:100]}", role="系统")
        _bt_fin.task_state(str(task_id), _doc_state)
    except Exception as _fin_e:
        print(f"[Orchestrator] 终态回写任务文档失败（忽略）: {str(_fin_e)[:100]}")
    return advance(task_id, STATE_CLOSED, note=note, doc_state=_doc_state,
                   state_name=name, terminal=True)

# ============================ SSE 推送（复用 background_task_manager 同构范式） ============================

def set_sse_pusher(pusher: Optional[Callable[[str, dict], None]]) -> None:
    """注入 SSE 回调,签名与 push_sse_message(session_id, data) 同构"""
    global _SSE_PUSHER
    with _SSE_LOCK:
        _SSE_PUSHER = pusher


# 主控上下文追加器（由 api_server 启动时注入，避免 orchestrator 反向 import api_server 造成循环依赖）
_MAIN_INJECTOR: Optional[Callable[[str, str], None]] = None


def set_main_injector(injector: Optional[Callable[[str, str], None]]) -> None:
    """注入「主控上下文追加器」回调（签名:injector(text, sender)）

    - orchestrator 不 import api_server（避免循环依赖），改用回调注入（同 set_sse_pusher 先例）;
    - api_server 注入后，次级 @主控 的内容会被追加到 latest_chat_history_{项目}.json，
      主控模型下一轮 load_global_history 即可读到（真正送给主模型，而非只到前端）。
    """
    global _MAIN_INJECTOR
    with _SSE_LOCK:
        _MAIN_INJECTOR = injector


# 主控唤醒器（由 api_server 启动时注入；次级 @主控 后触发一次主控模型调用）
# 【2026-10-13 新增】按用户口径 S1:走 /api/chat 主链路自调用，与人手对话上下文天然同源。
_MAIN_WAKER: Optional[Callable[[str, str, str], None]] = None


def set_main_waker(waker: Optional[Callable[[str, str, str], None]]) -> None:
    """注入「主控唤醒器」回调（签名:waker(text, sender, task_id)）

    - 与 set_main_injector 完全同构:orchestrator 不 import httpx/api_server，改用回调注入;
    - api_server 注入后，次级 @主控 将真正触发一次主控模型调用（走 /api/chat 主链路）;
    - 按用户口径:不设链路深度上限，防无限续接完全交给主控提示词判断;失败仅打印，不重试。
    """
    global _MAIN_WAKER
    with _SSE_LOCK:
        _MAIN_WAKER = waker


def _push_state(task_id: str, meta: Dict[str, Any]) -> None:
    """任务状态每次流转推一条;推送失败不影响主流程"""
    with _SSE_LOCK:
        pusher = _SSE_PUSHER
    if not pusher:
        return
    payload = {
        "type": "task_state_changed",
        "task_id": task_id,
        "state": meta.get("state_name", ""),
        "rework": meta.get("rework_count", 0),
        "degraded": bool(meta.get("degraded_review")),
        "terminal": bool(meta.get("terminal")) or meta.get("state_name") in TERMINAL_STATES,
        "doc_state": meta.get("doc_state", ""),
        "archived_path": meta.get("archived_path", ""),
    }
    try:
        pusher(meta.get("session_id", "default"), payload)
    except Exception as e:
        print(f"[Orchestrator] SSE 推送失败: {e}")

def push_secondary_summary(session_id: str, text: str) -> None:
    """次级状态摘要推送（方案 §4.6）"""
    with _SSE_LOCK:
        pusher = _SSE_PUSHER
    if not pusher or not text:
        return
    try:
        pusher(session_id or "default", {"type": "secondary_summary", "content": str(text)[:_context_limits()["secondary_summary"]]})
    except Exception as e:
        print(f"[Orchestrator] 次级摘要推送失败: {e}")

# push_to_main（次级→主控回流）已按用户口径移除:系统不再把次级输出搬回主对话,也不再冒充用户写主会话

_DISPATCH_WAKER = None


def set_dispatch_waker(fn) -> None:
    """主程序注册：派单时直接唤起派单窗口（不依赖前端 SSE 链路）。"""
    global _DISPATCH_WAKER
    _DISPATCH_WAKER = fn


def push_secondary_event(session_id: str, etype: str, content: str,
                         slot: Optional[int] = None,
                         project: str = "",
                         gen: str = "",
                         terminal: str = "") -> None:
    """次级对话页业务事件推送（对齐 1.vue 的 dispatch / report type）

    - 派发 → type=dispatch；开发/审查回报 → type=report；
    - slot（B-2 新增,可选）:事件归属的次级槽位号,前端据此过滤本页事件（旧调用不传→向后兼容）；
    - 通道隔离（新增）:有 slot → 推 sec_{slot} 独立通道（与主控 default 物理隔离，杜绝串台）；
      etype=secondary_to_main（次级→主控通知）例外强制走 default，主控页才能显示「来自XX的消息」；
      无 slot 的旧调用 → 保持原 key（向后兼容，零回归）；
    - 推送失败只打印，绝不影响主流程。
    """
    with _SSE_LOCK:
        pusher = _SSE_PUSHER
    if not pusher:
        return
    payload: Dict[str, Any] = {"type": str(etype or "report"), "content": str(content or "")}
    if slot is not None:
        try:
            payload["slot"] = int(slot)
        except Exception:
            pass
    # 【2026-10-25 派单代次】gen = 本次派单代次（直接复用 task_id:_new_task_id 单调递增、永不复用）:
    #   main.py 进程内 pusher 据此判定「这条 report 是否属于当前活跃窗口的那一代」——
    #   旧任务的收尾 report 不再能隐藏新一代窗口（吞窗根治）。
    #   零回归:旧调用不传 gen → payload 无 "gen" 键 → pusher/前端按空处理，行为与改动前完全一致。
    if gen:
        payload["gen"] = str(gen)
    # terminal:仅信息标记（interrupted = 次级模型任务中断），供日志/排查区分中断与正常收尾，
    #   🔴 按玲珑裁决 A:**不参与 hide 判定**（代次校验已独立覆盖"重派保住 / 未重派正常关"两场景）。
    if terminal:
        payload["terminal"] = str(terminal)
    # 目标通道（Step 1 新增 + 方案C 项目维度）:次级事件走 sec_{slot}_{project} 独立分包。
    # 【方案C·根因修复·跨项目串台】原实现通道键仅为 sec_{slot}，项目A 与 项目B 物理上是同一条通道:
    #   项目A 派发 → 写入 SESSION_LAST_OUTPUT["sec_2"]；切到项目B → B 页连的仍是 sec_2
    #   → 后端把 A 的残留快照回放给 B 页 → 用户看到"两个项目的次级对话页面都显示同一内容"。
    #   现改为通道键 = sec_{slot}_{project}，与前端 URL `/api/chat/stream/sec_{slot}_{project}` 严格对应，
    #   项目 A 与 项目 B 物理上是两条独立通道 + 各自独立快照，串台从根上消除。
    #   项目名归一化:空值统一回 default，与前端 secProjectName() 的口径严格一致
    #   （前端 localStorage 无值时也返回 'default'，两端拼接出的通道键字符串完全相同）。
    _chan = session_id or "default"
    if str(etype or "") == "secondary_to_main":
        _chan = "default"
    elif slot is not None:
        try:
            _proj = str(project or "").strip() or "default"
            _chan = f"sec_{int(slot)}_{_proj}"
        except Exception:
            _chan = session_id or "default"
    try:
        pusher(_chan, payload)
        # 【SEC-HOST-001-R3·派单广播信号】派单时同步推一份信号到 sec_dispatch_signal 频道:
        #   SecHost.vue(全局常驻宿主)常驻订阅该频道 → 收到 {slot, project} 后按需建连
        #   sec_{slot}_{project}，避免宿主硬订 8 条通道撞浏览器 6 连接上限（按需订阅闭环）。
        #   注:api_server.py 的 SSE 端点 /api/chat/stream/{session_id} 为通配，无需改后端 API。
        if str(etype or "") == "dispatch":
            try:
                try:
                    if _DISPATCH_WAKER:
                        _DISPATCH_WAKER(slot, str(project or "").strip() or "default",
                                       str(gen or ""))
                        try:
                            _lg = os.path.join(BASE_DIR, "logs", "dispatch_window.log")
                            with open(_lg, "a", encoding="utf-8") as _lf:
                                _lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} waker called slot={slot} gen={gen}\n")
                        except Exception:
                            pass
                    else:
                        try:
                            _lg = os.path.join(BASE_DIR, "logs", "dispatch_window.log")
                            with open(_lg, "a", encoding="utf-8") as _lf:
                                _lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} waker NOT SET\n")
                        except Exception:
                            pass
                except Exception as _dw_e:
                    print(f"[Orchestrator] 派单窗直连唤起失败: {_dw_e}")
                pusher("sec_dispatch_signal", {
                    "type": "dispatch_signal",
                    "slot": slot,
                    "project": str(project or "").strip() or "default",
                    # 【2026-10-25 派单代次】广播同步携带代次，供接收端（pusher / 前端）记住"当前窗口属于哪一代"；
                    #   旧调用不传 gen → 空串，接收端按"无代次"处理，零回归。
                    "gen": str(gen or ""),
                })
            except Exception:
                pass
    except Exception as e:
        print(f"[Orchestrator] 次级业务推送失败: {e}")


def _has_main_mention(text: str) -> bool:
    """判断文本里是否 @主控（或主控人设名）—— 全项目唯一口径。

    - 口径来源:由原 push_secondary_to_main 内的 @主控 识别逻辑**原样抽出**，逐字同源;
    - _names = ["主控"] + 主控槽位的 persona_name（用户在主控槽位改人设名 → 自动生效）;
    - 匹配方式:子串 "@名字"（与原实现一致，零行为漂移）;
    - 异常:抛错按「未命中」处理并打印真实异常摘要（与原 try/except 行为一致）;
    - 🔴 共用方:
        ① push_secondary_to_main()（次级 → 主控 派发门控）;
        ② _call_model_with_tools()（中断检测:无工具 且 无@主控 = 中断）。
      两处**必须**共用本函数，禁止各自复制 _names 逻辑，否则「检测认玲珑、派发认主控」口径漂移。
    """
    body = str(text or "")
    if not body:
        return False
    try:
        _pool = build_role_pool()
        _main = _main_slot(_pool)
        _names = ["主控"]
        for _it in (_pool or []):
            if _main is not None and int(_it.get("slot", 0) or 0) == int(_main):
                if str(_it.get("persona_name", "") or "").strip():
                    _names.append(str(_it.get("persona_name", "")).strip())
        return any(("@" + _n) in body for _n in _names if _n)
    except Exception as e:
        print(f"[Orchestrator] @主控识别失败(按未命中处理): {str(e)[:120]}")
        return False


def _secondary_interrupt_kind(text: str) -> str:
    """次级模型任务中断分型:「格式错误型」/「空转型」。

    - 格式错误型:输出含非规范工具标记（DSML 尖括号竖线类标记），解析器抓不到 →
      工具未执行 → 无结果回灌 → 循环无法继续;
    - 空转型:输出是普通文本，既无工具调用、也无 @主控 → 无循环条件、无任务提交。
    """
    s = str(text or "")
    try:
        if "DSML" in s.upper():
            return "格式错误型"
        if re.search(r"<[\\\|｜]", s):
            return "格式错误型"
    except Exception as e:
        print(f"[Orchestrator] 中断分型判定失败(按空转型处理): {str(e)[:120]}")
    return "空转型"


def _task_receipt_block(task_id: str) -> str:
    """生成任务回执摘要：目标/完成条件/最近进度/下一阶段提示。"""
    if not task_id:
        return ""
    try:
        meta = get_task(task_id) or {}
        card = meta.get("card") or {}
        import base_tools as _bt
        import json as _json
        try:
            doc = _json.loads(_bt.task_read(task_id, "5"))
        except Exception:
            doc = {}
        goal = str(card.get("goal") or doc.get("goal") or "")[:60]
        verify = str(card.get("verify") or doc.get("done_when") or "")[:120]
        recent = (doc.get("recent") or [])[-3:]
        lines = [f"\n【任务回执】{task_id}",
                 f"项目：{meta.get('project_name') or 'default'}",
                 f"状态：{meta.get('state_name') or ''} / 文档：{meta.get('doc_state') or ''}",
                 f"目标：{goal}"]
        if verify:
            lines.append(f"完成条件：{verify}")
        if recent:
            lines.append("最近进度：")
            lines.extend(f"- {x}" for x in recent)
        lines.append("【请主控决定】继续派发下一阶段 / 返工 / 收口；未决定时按下一阶段继续。")
        return "\n".join(lines)
    except Exception:
        return ""

def wake_main_with_task(body: str, sender: str = "系统", task_id: str = "") -> bool:
    """直接唤醒主控写主线；成功/失败写 logs/mainline_wake.log。"""
    ok = False
    waker = _MAIN_WAKER
    try:
        if waker:
            # 必须在后台线程调用：wake_main 有防死锁检查，事件循环线程内会被拒绝
            def _call_waker():
                try:
                    waker(str(body or ""), str(sender or "系统"), str(task_id or ""))
                except Exception as _we:
                    print(f"[Orchestrator] 后台唤醒主控失败: {_we}")
            threading.Thread(target=_call_waker, daemon=True, name=f"wake-{task_id}").start()
            ok = True
    except Exception as e:
        print(f"[Orchestrator] 启动唤醒线程失败: {e}")
    try:
        _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        os.makedirs(_d, exist_ok=True)
        with open(os.path.join(_d, "mainline_wake.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} task={task_id} waker={'set' if waker else 'none'} ok={ok}\n")
    except Exception:
        pass
    return ok


def push_secondary_to_main(session_id: str, sender: str, text: str, task_id: str = "",
                           slot: int = 0) -> None:
    """次级 → 主控通知（仅当次级输出里 @主控/@玲珑 时调用）

    - 【2026-10-13 头像接入】新增 slot 参数（可选，默认 0 = 旧调用零副作用）:
      前端 PageO0x2f.vue 的 senderIcon() 需按槽位切图（slot 2~9 → model_{slot}.png），
      而本函数原 payload 只带 sender（人设名），slot 5~9 人设名为空 → 无法反查，
      故在此透传真实槽位号，保证 8 张头像全部可用。
    - 条件触发:正文必须含 @主控 或主控人设名，否则直接返回（不打扰主模型）;
    - 做三件事:①推 secondary_to_main 事件（主对话页显示「来自XX的消息」）;
      ②追加写编排自身主会话（main_session_path，供编排内部回溯）;
      ③调用 api_server 注入的 main_waker，走 /api/chat 主链路自调用，
        把回报作为"一条用户提交"打进主控模型（与人手对话上下文天然同源）—— 这一步才真正唤醒主控;
    - 【2026-10-13 去重】原 main_injector 预写已删:它与唤醒时 /api/chat 的落盘功能重叠，
      会造成主控下轮读到双份回报，故只留唤醒一步。
    - 按用户口径:唤醒必须成功（失败即架构失效，只修复不留兜底）;不设深度上限，防无限续接交给主控提示词。
    """
    body = str(text or "").strip()
    if not body:
        return
    _receipt = _task_receipt_block(str(task_id or ""))
    if _receipt:
        body = body + _receipt
    # 🔴【2026-10-24 口径统一】@主控 识别已抽出为 _has_main_mention():
    #   本函数（派发）与「次级模型中断检测」共用同一实现 —— 用户在主控槽位改人设名，
    #   两处同步生效；禁止各写一套导致「检测认玲珑、派发认主控」的口径漂移。
    if not _has_main_mention(body):
        return
    payload = {"type": "secondary_to_main", "sender": str(sender or ""),
               "content": body, "task_id": str(task_id or ""),
               "slot": int(slot or 0)}
    with _SSE_LOCK:
        pusher = _SSE_PUSHER
    if pusher:
        try:
            pusher(session_id or "default", payload)
        except Exception as e:
            print(f"[Orchestrator] 次级→主控通知推送失败: {e}")
    try:
        SessionWriter.append(main_session_path(), {
            "role": "user",
            "header": f"[来自{sender}|任务 #{task_id}]",
            "content": body,
        })
    except Exception as e:
        print(f"[Orchestrator] 次级→主控通知写主会话失败: {e}")
    # ④ 【2026-10-13 新增】真正唤醒主控模型（唯一投递路径；旧 ③ injector 预写已删，避免重复落盘）:
    #    调用 api_server 注入的唤醒器，走 /api/chat 主链路自调用（与人手对话上下文天然同源）;
    #    按用户口径:唤醒必须成功（失败即架构失效，只修复不留兜底）;不设深度上限，回到主控提示词判断。
    try:
        waker = _MAIN_WAKER
    except NameError:
        waker = None
    if waker:
        try:
            waker(body, str(sender or ""), str(task_id or ""))
        except Exception as e:
            print(f"[Orchestrator] 次级→主控 唤醒主控模型失败: {e}")

def _on_secondary_interrupt(session_id: str, slot: int, text: str, task_id: str = "",
                                project: str = "", sender: str = "次级模型") -> str:
    """次级模型「任务中断」处置:次级窗口提示 + @主控 报警。

    - 触发条件（用户定义，一刀切）:本轮输出「无工具调用」且「无 @主控」→ A 且 B → 任务中断；
    - 处置两件事:
        ① 次级窗口推一条 ai_output 气泡 —— 用户在次级窗口直接看到「中断类型 + 原因 + 输出摘要」；
        ② 复用 push_secondary_to_main 把带 @主控 的报文送到主对话页 ——
           该函数内部走 _has_main_mention 门控（报文含 @主控 必命中）+ _MAIN_WAKER 唤醒主控模型；
    - 🔴 本函数**不调用 finalize**:
        advance() 无终态保护（meta["state"] 无条件覆盖），若在此标「已中止」，
        会被 _run_task 收尾时的 finalize(task_id, "已闭环") 覆盖 → 报警白报、状态错。
        故终态改由 _run_task 收尾统一标记（与派发描述的必要差异，已在回报中说明）。
    - 返回中断原因串:供 _run_task 判定 _abnormal 并去重（避免主控收到两份报警）。
    """
    kind = _secondary_interrupt_kind(text)
    _tail = str(text or "").strip()
    if len(_tail) > 200:
        _tail = _tail[:200] + "…"
    _reason = f"{kind}:本轮既无工具调用、也无 @主控（无继续循环的条件）"
    # ① 次级窗口提示（与正常轮次同一条 ai_output 通道，前端无需改动）
    try:
        _bubble = (f"⚠️【任务中断】{_reason}\n"
                   f"模型最后一段输出摘要:\n{_tail or '（空）'}")
        push_secondary_event(session_id, "ai_output", _bubble, slot=slot, project=project)
    except Exception as e:
        print(f"[Orchestrator] 中断提示推次级窗口失败(忽略): {str(e)[:120]}")
    # 【2026-12-08】中断时不再 @主控:
    #   中断只代表"本次尝试失败"，系统随后会自动重试(max_rework)；
    #   过早报警会让主控误判任务已废 → 重复派发，与自动重试撞车。
    #   只有重试耗尽、最终标「已中止」时，才由 _run_task 统一回报一次。
    print(f"[Orchestrator] 中断（未通知主控，等待自动重试）:{kind}")
    return _reason


# ============================ 模型调用与角色路由 ============================

def _call_model_ex(slot: int, messages: List[dict],
                   temperature: float = 0.5,
                   max_tokens: Optional[int] = None,
                   usage_out: Optional[dict] = None):
    """扩展调用入口:额外返回模型「真思考」（reasoning_content），与主控 api_server 同源同口径

    - 返回 (content, reasoning) 二元组；非推理型模型 reasoning 为空串（前端不渲染空思考气泡）;
    - 与 _call_model 共用 llm_client.chat_with（信号量 + 重试 + 动态超时全部不变）;
    - 新增本函数是为了「次级窗口=用户与模型聊天」里的 AI思考过程 能拿到真思考，
      而不是像之前那样拿正文（含工具调用块）冒充思考。
    """
    from llm_client import chat_with
    resp = chat_with(int(slot), messages, temperature=temperature, max_tokens=max_tokens,
                     usage_out=usage_out)
    try:
        msg = resp["choices"][0]["message"]
    except Exception:
        return str(resp), ""
    content = str(msg.get("content") or "")
    reasoning = str(msg.get("reasoning_content") or "")
    return content, reasoning


def _call_model(slot: int, messages: List[dict],
                temperature: float = 0.5, max_tokens: Optional[int] = None) -> str:
    """统一调用入口（复用 llm_client.chat_with:自带信号量 + 重试 + 动态超时）

    - 保持原签名与返回值（只返回正文），旧调用零回归；内部复用 _call_model_ex 丢弃真思考。
    """
    return _call_model_ex(slot, messages, temperature=temperature, max_tokens=max_tokens)[0]


def _call_model_stream(slot: int, messages: List[dict],
                       on_reasoning=None, on_content=None,
                       temperature: float = 0.5,
                       max_tokens: Optional[int] = None,
                       usage_out: Optional[dict] = None,
                       tools: Optional[List[dict]] = None,
                       tool_calls_out: Optional[List[dict]] = None,
                       extra_request_kwargs: Optional[dict] = None):
    """流式调用入口（对齐主控 api_server /api/chat 的 stream 口径）

    - 优先走 llm_client.chat_with(stream=True):逐 delta 回调 on_reasoning / on_content，
      让次级窗口具备与主对话页一致的"逐字流式"观感，延迟显著小于整段返回;
    - 返回 (content, reasoning) 完整串（供上层落盘 / 工具块解析）;
    - 兼容兜底:若 stream 初始化失败或中途异常 → 自动降级为 _call_model_ex 整段调用，
      保证功能永不丢失（宁可无流式，不可无输出）。

    参数:
    - on_reasoning(text_chunk): 真思考增量回调（可能被调用多次）
    - on_content(text_chunk):   正文增量回调（可能被调用多次）
    """
    from llm_client import chat_with
    full_content = ""
    full_reasoning = ""
    _tc_acc = {}
    try:
        _stream_kwargs = {"tools": tools} if tools else {}
        if extra_request_kwargs:
            _stream_kwargs.update(extra_request_kwargs)
        stream_resp = chat_with(int(slot), messages, temperature=temperature,
                                max_tokens=max_tokens, stream=True, usage_out=usage_out,
                                **_stream_kwargs)
        # 兼容 llm_client 在无配置/异常时直接返回 dict（非生成器）的分支:直接降级整段
        if isinstance(stream_resp, dict) or not hasattr(stream_resp, "__iter__"):
            raise RuntimeError("stream 初始化失败（返回非迭代对象）")
        for chunk in stream_resp:
            try:
                choice = (chunk.get("choices") or [None])[0] or {}
                delta = choice.get("delta") or {}
                r = str(delta.get("reasoning_content") or "")
                c = str(delta.get("content") or "")
                _tcs = delta.get("tool_calls") or []
            except Exception:
                continue
            for _tc in _tcs:
                try:
                    _idx = int(_tc.get("index", 0) or 0)
                    _acc = _tc_acc.setdefault(_idx, {"id": "", "name": "", "arguments": ""})
                    if _tc.get("id"):
                        _acc["id"] = str(_tc.get("id"))
                    _fn = _tc.get("function") or {}
                    if _fn.get("name"):
                        _acc["name"] = str(_fn.get("name"))
                    if _fn.get("arguments"):
                        _acc["arguments"] += str(_fn.get("arguments"))
                except Exception:
                    pass
            if r:
                full_reasoning += r
                if on_reasoning:
                    try:
                        on_reasoning(r)
                    except Exception:
                        pass
            if c:
                full_content += c
                if on_content:
                    try:
                        on_content(c)
                    except Exception:
                        pass
        if tool_calls_out is not None:
            try:
                for _idx in sorted(_tc_acc):
                    _c = _tc_acc[_idx]
                    if not _c.get("name"):
                        continue
                    tool_calls_out.append({
                        "id": str(_c.get("id") or f"call_{_idx}"),
                        "type": "function",
                        "function": {
                            "name": str(_c.get("name") or ""),
                            "arguments": str(_c.get("arguments") or "{}"),
                        },
                    })
            except Exception:
                pass
        return full_content, full_reasoning
    except Exception as e:
        # 已收到部分增量（流式中途异常）→ 不降级整段，直接返回已收内容，避免"部分流式 + 整段"重复
        if full_content or full_reasoning:
            print(f"[Orchestrator] 流式中途异常，返回已收到的部分内容: {str(e)[:150]}")
            return full_content, full_reasoning
        # 完全未收到任何增量（stream 初始化失败等）→ 降级为整段调用（行为与改造前一致，保证输出不丢）
        print(f"[Orchestrator] 流式调用失败，降级为整段返回: {str(e)[:150]}")
        return _call_model_ex(slot, messages, temperature=temperature, max_tokens=max_tokens,
                              usage_out=usage_out)


def _main_slot(pool: List[Dict[str, Any]]) -> Optional[int]:
    """主控槽位:优先人设名含「主控」/「玲珑」,其次槽位 1,最后池内第一个"""
    for item in pool:
        if ("主控" in item["persona_name"]) or ("玲珑" in item["persona_name"]):
            return int(item["slot"])
    for item in pool:
        if int(item["slot"]) == 1:
            return 1
    return int(pool[0]["slot"]) if pool else None

def _route_by_main(meta: Dict[str, Any], pool: List[Dict[str, Any]], purpose: str,
                   keyword: str, exclude: Optional[List[int]] = None) -> Optional[int]:
    """角色路由:主控自主分发优先,失败转人设名子串兜底（两种都失败返回 None → 前置拦截）"""
    skip = [int(x) for x in (exclude or [])]
    valid = [int(it["slot"]) for it in pool if it.get("available", True) and int(it["slot"]) not in skip]
    if not valid:
        return None
    main = _main_slot(pool)
    if main is not None and main not in skip:
        prompt = (
            f"你是任务统筹中枢,当前任务 #{meta.get('task_id', '')}。\n"
            f"可用角色清单:\n{pool_brief(pool)}\n"
            f"请为「{purpose}」选择最合适的槽位。只输出一个数字槽位号,不要任何解释。"
        )
        try:
            txt = _call_model(main, [{"role": "user", "content": prompt}],
                              temperature=0.0, max_tokens=16)
            for n in re.findall(r"\d+", txt or ""):
                if int(n) in valid:
                    return int(n)
        except Exception as e:
            print(f"[Orchestrator] 主控路由失败,转兜底匹配: {e}")
    return match_role_slot(pool, keyword, exclude=skip)

def extract_dispatch_mentions(text: str, pool: List[Dict[str, Any]]) -> Optional[int]:
    """从主模型回复提取首个派发 @角色 → 槽位号（甲-2 / 甲-2a）

    - 跳过标记头行（以 [ 开头），只扫正文；
    - 排除主控自身槽位（复用 _main_slot，零硬编码）；
    - 一轮回复只取第一个命中的派发 mention；
    - 【行首派发·防误派发】只认「行首 @角色」（line 已 strip，等价于允许前置 0~N 空格/Tab）:
      句中提及（如"当前可用:@开发、@审查"）一律不算派发；
      一旦命中，照旧「整段投递」（需求描述不丢，派发行为与改动前完全一致）。
    """
    body = str(text or "")
    if not body or not pool:
        return None
    main_slot = _main_slot(pool)
    exclude = [int(main_slot)] if main_slot is not None else []
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("["):
            continue
        # 【行首派发·防误派发】只认「行首 @角色」（strip 后即行首，等价于允许前置 0~N 空格/Tab）；
        #   句中提及（如"当前可用:@开发、@审查"）一律不算派发 —— 根治系统误派发。
        #   命中后本行 @角色 之后仍可跟需求描述，整段文本照旧投递（需求内容不丢）。
        # 【2026-12-04 放宽】兼容全角 ＠ 与 "@ 审查"（@ 后空格）；仍只认行首，不放开句内匹配。
        m = re.match(r"[@＠]\s*([\u4e00-\u9fa5A-Za-z0-9_]+)", line)
        if not m:
            continue
        kw = m.group(1).strip()
        if not kw:
            continue
        slot = match_role_slot(pool, kw, exclude=exclude)
        if slot is not None:
            return slot
    return None

# ============================ 提示词构造 ============================

def _build_tool_context(slot: Optional[int] = None) -> str:
    """次级可用插件清单（复用主控同源数据源 tool_template_manager.get_merged_tool_list）

    - 严格照 api_server 主控口径:仅对带 plugin_config 的模板生成插件描述；
    - 内置工具（read_file/edit_file/...）已由槽位 fixed_prompt_1 覆盖，此处不重复。
    - 【插件按槽位过滤】enabled_plugins 缺失/非list/空数组 → 全量注入（口径与主控逐字对齐）。
    """
    try:
        from tool_template_manager import ToolTemplateManager
        merged = ToolTemplateManager.get_merged_tool_list() or {}
    except Exception as e:
        print(f"[Orchestrator] 工具清单读取失败: {e}")
        return ""
    # 【按槽位过滤】读该槽位 enabled_plugins；缺失/非list/空数组一律全量，防误清空致模型裸奔
    try:
        from model_registry import get_slot_config as _get_slot_cfg_tool
        _tool_cfg = (_get_slot_cfg_tool(int(slot)) or {}) if slot is not None else {}
    except Exception:
        _tool_cfg = {}
    _enabled_plugins = _tool_cfg.get("enabled_plugins")
    if isinstance(_enabled_plugins, list) and len(_enabled_plugins) > 0:
        _allowed_plugins = set(str(x) for x in _enabled_plugins)
        _filtered_merged = {}
        for _tid, _tpl in merged.items():
            _pid = str(((_tpl or {}).get("plugin_config") or {}).get("plugin_id", _tid))
            if _pid in _allowed_plugins or str(_tid) in _allowed_plugins:
                _filtered_merged[_tid] = _tpl
        merged = _filtered_merged
    plugin_desc: List[str] = []
    for _tool_id, template in (merged or {}).items():
        if not isinstance(template, dict):
            continue
        cfg = template.get("plugin_config")
        if not isinstance(cfg, dict):
            continue
        param_desc_list = []
        for param in (cfg.get("parameters") or []):
            required_tag = "必填" if param.get("required", False) else "可选"
            param_desc_list.append(
                f"{param.get('name', '')}（{required_tag}，{param.get('description', '')}）")
        params_desc = "；".join(param_desc_list)
        trigger_words = "、".join(cfg.get("trigger_words", []) or [])
        plugin_desc.append(
            f"【插件】工具名:{cfg.get('plugin_id', _tool_id)}，名称:{cfg.get('name', '')}，"
            f"描述:{cfg.get('description', '')}，参数要求:{params_desc}，"
            f"触发关键词:{trigger_words}，调用时工具名称必须填写工具名！"
        )
    if not plugin_desc:
        return ""
    return "\n【可用插件列表】\n" + "\n".join(plugin_desc)

def _build_secondary_sys_tail(slot: int) -> str:
    """CTX-ORDER-001 次级【尾部】system（紧邻生成位置）:人设 + 3 固定提示 + 插件清单

    - 内部顺序与改造前 _build_role_system 完全一致（人设 → fixed_1/2/3 → 插件）；
    - 仅去掉「项目上下文」，项目上下文改由 _build_secondary_sys_head() 放首条 system，
      从而实现「工具调用规则贴近生成位置」。
    """
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
    except Exception as e:
        print(f"[Orchestrator] 次级配置读取失败: {e}")
        return ""
    parts: List[str] = []
    persona_name = str(cfg.get("persona_name", "") or "")
    persona_prompt = str(cfg.get("persona_prompt", "") or "").strip()
    if persona_prompt:
        parts.append(
            f"========== 模型人设（{persona_name or cfg.get('display_name', '')}）==========\n"
            f"{persona_prompt}\n=================================="
        )
    for fk in ("fixed_prompt_1", "fixed_prompt_2", "fixed_prompt_3"):
        fv = str(cfg.get(fk, "") or "").strip()
        if fv:
            parts.append(fv)
    # 开发角色的思考内容较长时，先约束“重复已验证事实”，不降低推理投入。
    # 只对开发角色注入，避免把开发任务提示扩散到主控或其他岗位。
    if int(slot) == 2 or "开发" in persona_name:
        parts.append(
            "【开发思考约束】思考以当前决策所需为限："
            "不要重复任务目标、已读文件内容、已验证事实或已经回传的工具结果，"
            "不要重述已经排除的方案；信息足够后直接调用工具或给出结论。"
            "思考深度不因此设限，复杂问题可以充分推理。"
        )
    try:
        import tool_registry as _tr2
        _mcp_tools2 = []
        try:
            import mcp_client as _mc2
            _mcp_tools2 = _mc2.list_tools()
        except Exception:
            pass
        _extra2 = list(_mcp_tools2 or [])
        try:
            import tool_recipes as _trc3
            _extra2 += _trc3.render_for_registry()
        except Exception:
            pass
        _tools_text2 = _tr2.render(cfg.get("enabled_tools") or [], extra=_extra2)
        if _tools_text2.strip():
            parts.append(_tools_text2)
    except Exception as _tre2:
        print(f"[Orchestrator] 工具清单注入失败: {_tre2}")
    tool_ctx = _build_tool_context(int(slot))
    if tool_ctx.strip():
        parts.append(tool_ctx.strip())
    return "\n".join(parts)

def _build_secondary_sys_head() -> str:
    """CTX-ORDER-001 次级【头部】system:当前开发项目上下文（与主控逐字同格式）

    - 只放项目文件信息，不掺身份/规则，保证首条 system 轻量、语义单一。
    """
    proj_ctx = _build_project_context()
    return proj_ctx.strip() if proj_ctx else ""

def _build_role_system(slot: int) -> str:
    """兼容包装（保留给历史调用点，输出与改造前逐字一致）

    - 改造前顺序:人设 → fixed_1/2/3 → 插件 → 项目上下文；
    - 此处按 tail + "\n" + head 拼回同一顺序，任一为空时避免多余换行。
    """
    _tail = _build_secondary_sys_tail(int(slot))
    _head = _build_secondary_sys_head()
    if _tail and _head:
        return _tail + "\n" + _head
    return _tail or _head

def _build_project_context() -> str:
    """当前开发项目上下文（复刻主控 api_server 逐字同格式）

    - A 方案:次级自注入 —— 延迟 import api_server 读 CURRENT_PROJECT（破循环依赖，同 set_sse_pusher 先例）；
    - 键名与主控完全一致:project_name / project_root / file_list；
    - 文件清单超过 100 条自动截断（与主控同口径）；
    - 任何异常静默降级返回空串，绝不阻断派发。
    """
    try:
        import api_server as _api
        cp = _api.CURRENT_PROJECT or {}
        if not cp.get("project_name"):
            return ""
        project_root = os.path.normpath(cp["project_root"]).replace("\\", "/")
        file_list = cp.get("file_list", []) or []
        abs_file_list = []
        for rel_path in file_list:
            abs_path = os.path.normpath(os.path.join(project_root, rel_path)).replace("\\", "/")
            abs_file_list.append(abs_path)
        ctx = "\n========== 当前开发项目上下文 ==========\n"
        ctx += f"当前开发项目名称:{cp['project_name']}\n"
        ctx += f"项目根目录完整绝对路径:{project_root}\n"
        ctx += "项目文件清单（均为标准化绝对路径，可直接调用文件操作工具使用）:\n"
        if not abs_file_list:
            ctx += "✅ 当前为全局状态，如要进行项目开发请提醒用户选择相关项目，工作台使用项目隔离记忆方式\n"
        else:
            if len(abs_file_list) > 100:
                ctx += "\n".join([f"- {p}" for p in abs_file_list[:100]])
                ctx += "\n... 文件过多，仅显示前100个，可调用get_project_tree获取完整目录树\n"
            else:
                ctx += "\n".join([f"- {p}" for p in abs_file_list]) + "\n"
        ctx += "💡 以上所有文件路径均为标准化绝对路径，统一使用/分隔符，可直接调用文件操作工具使用，无需自行拼接路径\n"
        ctx += "==================================\n"
        return ctx
    except Exception as e:
        print(f"[Orchestrator] 项目上下文构造失败(已忽略): {str(e)[:120]}")
        return ""

def _build_secondary_history(slot: Optional[int] = None, project_name: str = "") -> List[dict]:
    """次级会话历史（读单文件 latest_secondary_history_项目_角色.json，取最近 N 轮原文 + 逐条时间戳）

    - 存储结构（本轮改造）:纯数组 [{"content": "用户问:…\\n回答:…", "timestamp": 毫秒}],
      与主模型 latest_chat_history_{项目}.json 逐字同构（1 条 = 1 轮）;
    - 回读拆分:content 按 "\\n回答:" 拆成 user/assistant 两条供模型上下文;
      若 content 里无 "\\n回答:" 标记（老格式记忆）→ 按 role 原样透传（向后兼容，老文件可读）;
    - 过程消息过滤（A1 口径）:think（真思考）/ ai（含工具调用块的正文）/ tool（已废弃）
      仅用于前端展示，不进入下一轮模型上下文 —— 否则模型会重复看到自己的思考与工具调用原文，
      导致上下文膨胀与自我复读；真正需要跨任务保留的只有 dispatch（user）与 report（assistant）。
    - 轮数口径:1 轮 = 1 条（user+assistant 合并落盘），回读时拆成 2 条，
      实际进入上下文条数上限 = 4 轮（【SEC-PERSIST-001·滚动窗口对齐】与前端次级页 4 轮滚动窗口严格一致；
      上限固定为 4 轮）× 2；
    - 时间戳口径:与主控逐条时间戳一致，前缀 [YYYY-MM-DD HH:MM]；
      ts 由 SessionWriter.append 自动补（秒级 float），兼容毫秒（>1e11 自动 /1000），缺失用当前时间兜底；
    - 三档压缩（L1/L2）已按口径弃用，不再生成「[历史摘要]」条目。
    """
    # 【SEC-PERSIST-001·滚动窗口对齐】默认 4 轮、上限钳到 4:
    #   与前端次级页 4 轮滚动窗口严格一致，避免"镜像为空时回退真源"返回超过 4 轮的旧历史，
    #   造成前端数组被真源回灌撑大（上限固定为 4 轮）。
    # 【2026-12-08】改为"账本式":不再硬截 4 轮，保留全部（上限=压缩阈值 16），
    #   两次压缩之间只追加、不滑动，前缀才能稳定命中。
    try:
        _ctxc = (_ctx_config().get("context") or {})
        SEC_MAX_ROUNDS = 10 ** 9  # 不截断，压缩阈值控制
    except Exception:
        SEC_MAX_ROUNDS = 10 ** 9
    rounds = SEC_MAX_ROUNDS   # 上限=压缩阈值(16)，两次压缩之间全部注入、只追加
    raw = _load_secondary_history(int(slot or 0), str(project_name or ""))
    _digest_txt = _load_secondary_digest(int(slot or 0), str(project_name or "")) if slot else ""
    if not raw:
        return []
    now_ts = time.time()

    def _fmt_ts(_v) -> str:
        """时间戳归一:兼容秒(float) / 毫秒 int(>1e11 自动 /1000)，缺失用当前时间兜底"""
        try:
            _n = float(_v or now_ts)
        except Exception:
            _n = now_ts
        if _n > 1e11:
            _n = _n / 1000.0
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(_n))

    _ts_prefix_re = re.compile(
        r"^\s*(?:\[[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}\]\s*)+"
    )

    def _strip_model_ts(value) -> str:
        """去掉历史消息中模型自己写的时间戳；系统时间由下方统一重加。"""
        return _ts_prefix_re.sub("", str(value or ""), count=1).strip()

    # 归一化:1 条 = 1 轮(用户问 + 回答)
    #   - 新格式（纯数组 + f"用户问:…\n回答:…"）:按主模型口径拆成 user / assistant 两条;
    #   - 老格式（{role, content, ts, header, msg_type}）:无 "\n回答:" 标记 → 按 role 原样透传,
    #     保证历史文件向后兼容可读（老记忆不丢）;
    #   - 展示型过程消息（老格式遗留 msg_type=think/ai/tool）:仍过滤,不进入下一轮模型上下文。
    norm: List[dict] = []
    for m in raw:
        if not isinstance(m, dict):
            continue
        if str(m.get("msg_type") or "") in ("think", "ai", "tool"):
            continue
        _c = str(m.get("content", "") or "")
        _ts_str = _fmt_ts(m.get("timestamp") or m.get("ts"))
        if "\n回答:" in _c:
            _ask_raw, _ans_raw = _c.split("\n回答:", 1)
            _ask = _ask_raw[len("用户问:"):] if _ask_raw.startswith("用户问:") else _ask_raw
            _ans = _ans_raw[len("回答:"):] if _ans_raw.startswith("回答:") else _ans_raw
            _ask = _strip_model_ts(_ask)
            _ans = _strip_model_ts(_ans)
            norm.append({"role": "user", "content": f"[{_ts_str}] {_ask}"})
            norm.append({"role": "assistant", "content": f"[{_ts_str}] {_ans}"})
        else:
            _item = {
                "role": str(m.get("role") or "assistant"),
                "content": f"[{_ts_str}] {_strip_model_ts(_c)}",
            }
            # Native tool/reasoning history must survive the text-history
            # projection; otherwise tool messages lose tool_call_id and the
            # provider rejects the next request with 422.
            for _k in ("reasoning", "reasoning_content", "tool_calls", "tool_call_id", "name"):
                if _k in m and m.get(_k) not in (None, ""):
                    _item[_k] = m.get(_k)
            norm.append(_item)
    _digest_msg = None
    if _digest_txt:
        try:
            import context_compactor as _cc
            _digest_msg = _cc.digest_message(_digest_txt)
        except Exception:
            _digest_msg = {"role": "system", "content": "【会话摘要·本会话权威背景】\n" + _digest_txt}
    if not norm:
        return ([_digest_msg] if _digest_msg else [])
    # 1 轮 = user + assistant 两条，取尾部 rounds*2 条；摘要放最前，保证前缀稳定
    out = norm[-(rounds * 2):]
    if _digest_msg:
        out = [_digest_msg] + out
    return out

def _build_secondary_history_text(history: list) -> str:
    """方案B:次级历史消息转文本块（倒序，最新在前），仅 new 时占用。

    - 输入:_build_secondary_history() 返回的 [{"role":..,"content":..}]（时间正序）；
    - 输出:倒序文本块，user/assistant 成对压缩，空历史返回空串；
    - 不落盘、不修改任何记忆文件；old 时不调用本函数。
    """
    if not history:
        return ""
    pairs = []
    i = 0
    n = len(history)
    while i < n:
        _m = history[i]
        ask = ""
        ans = ""
        if isinstance(_m, dict) and _m.get("role") == "user":
            ask = str(_m.get("content") or "").strip()
            if i + 1 < n and isinstance(history[i + 1], dict) and history[i + 1].get("role") == "assistant":
                ans = str(history[i + 1].get("content") or "").strip()
                i += 2
            else:
                i += 1
        else:
            if isinstance(_m, dict):
                ans = str(_m.get("content") or "").strip()
            i += 1
        if ask or ans:
            pairs.append((ask, ans))
    if not pairs:
        return ""
    lines = []
    for ask, ans in reversed(pairs):
        if ask:
            lines.append(f"用户:{ask}")
        if ans:
            _ans_brief = ans
            if len(ans) > 500:
                half = 250
                _ans_brief = f"{ans[:half]}\n……（中略，共{len(ans)}字）……\n{ans[-half:]}"
            lines.append(f"助手:{_ans_brief}")
        lines.append("---")
    if lines and lines[-1] == "---":
        lines.pop()
    # T-1569 历史块外层包裹标记（与主控 api_server.py L1648 同口径·先标记后补全的硬前置）:
    #   整段历史外层是唯一收口点，一处覆盖全部注入路径；防模型把历史里的调用形状当待执行指令重跑。
    _hist_wrap = "【历史记录·仅作格式参考·勿重复执行】"
    return (_hist_wrap + "\n========== 历史记忆（倒序·最新在前，仅供背景参考）==========\n"
            + "\n".join(lines)
            + "\n==================================\n" + _hist_wrap + "\n")
def _build_secondary_messages(slot: int, project_name: str, prompt: str) -> List[dict]:
    """CTX-ORDER-002:inject_order 开关控制 head/tail 拼接顺序

    - old:head=项目上下文，tail=人设+工具+规则（改造前逐字一致）；
    - new:head=人设+工具+规则，conv=历史正序，tail=项目上下文+规则锚；
    - 必须在「本轮 prompt 落盘之前」调用，避免本轮 prompt 在历史中重复出现；
    - 次级不注入角色清单、不注入记忆召回；提示词文本全部原样复用。
    """
    messages: List[dict] = []
    _rule_text = _build_secondary_sys_tail(slot)  # 人设 + fixed_1/2/3 + 插件清单
    _proj_text = _build_project_context()
    _order = "new"
    try:
        import api_server as _api_cfg
        _orch_cfg = _api_cfg.load_config().get("orchestrator") or {}
        _order = str(_orch_cfg.get("inject_order", "new") or "new")
    except Exception:
        _order = "new"

    _hist_msgs = _build_secondary_history(slot, project_name)
    if _order == "old":
        head = _proj_text
        tail = _rule_text
        history_to_extend = _hist_msgs
    else:
        # 【2026-12-08】与主控对齐:历史(摘要+消息)放用户任务之前，tail 只留项目上下文+规则锚。
        #   旧实现把历史压成文本塞 tail（用户之后），跨任务前缀只剩 head，命中率上不去。
        head = _rule_text
        tail = ""
        if _proj_text.strip():
            tail += _proj_text
        tail += "\n以上规则已在开头完整给出，最后重申:禁正文写工具结果、禁自拼 JSON、禁 reasoning 里放调用。"
        history_to_extend = _hist_msgs

    if head.strip():
        messages.append({"role": "system", "content": head})
    messages.extend(history_to_extend)
    _prompt_text = str(prompt)
    # 【2026-12-09】文档岗任务末尾注入工具提示（不强制，只说明收益）
    try:
        _is_doc = int(slot) == 5
        if not _is_doc:
            from model_registry import get_slot_config as _gsc
            _is_doc = "文档" in str((_gsc(int(slot)) or {}).get("persona_name") or "")
        if _is_doc:
            _prompt_text += ("\n\n【工具提示】可用 `doc_commit(report=报告路径)` 一次完成"
                             "归档+要点+主线+手册；它比逐个文件编辑少很多次调用，能节省用户的 token 费用。")
    except Exception:
        pass
    messages.append({"role": "user", "content": _prompt_text})
    if tail.strip():
        messages.append({"role": "system", "content": tail})
    return messages

def _build_dev_prompt(meta: Dict[str, Any]) -> str:
    """开发派发提示词:有任务单 → 结构化重排；无任务单 → 原样派发（旧链路零回归）。

    【B1】原实现直接 return meta["requirement"]（主控整段回复原文）；
    接入任务单后，字段化的目标/验收/范围/产出先给，主控原文降级为"补充说明"，
    避免散文淹没任务边界，也避免次级把背景句当成交付范围。
    """
    _req = str(meta.get("requirement", "") or "")
    _card = meta.get("card") or {}
    if task_card is not None and isinstance(_card, dict) and _card:
        try:
            _rendered = task_card.render_card(_card)
            if _rendered:
                # 任务单已在结构化文本里，补充说明里剥掉原块，避免同一份内容重复两遍
                _rest = _req
                try:
                    _o, _c = task_card.CARD_OPEN, task_card.CARD_CLOSE
                    if _o in _rest and _c in _rest:
                        _s = _rest.find(_o)
                        _e = _rest.find(_c, _s) + len(_c)
                        _rest = (_rest[:_s] + _rest[_e:]).strip()
                except Exception:
                    _rest = _req
                return _rendered + "\n\n【主控补充说明】\n" + _rest[:2000]
        except Exception as e:
            print(f"[Orchestrator] 任务单渲染失败，回退原文派发: {e}")
    return _req

def _build_review_prompt(meta: Dict[str, Any], dev_report: str, round_no: int,
                         round_total: int, degraded: bool = False) -> str:
    """审查派发提示词（只含派发标识 + 原始需求 + 开发回报,不加任何命令式内容）"""
    lines = [
        dispatch_header("审查", meta.get("task_id", ""), round_no, round_total),
        f"原始需求:{meta.get('requirement', '')}",
        "【开发回报】",
        str(dev_report)[:_context_limits()["review_dev_report"]],
    ]
    return "\n".join(lines)

# _ask_main_judge（主控裁决）已按用户口径移除:系统不再让代码驱动主控裁决


# _rule_parse_dev_status（C1-B规则兜底）已按用户口径移除:系统不替主控改判


# _ask_main_decide_review（主控三态决策）已按用户口径移除:系统不再驱动主控判断"继续开发/转审查/闭环"


# ========================================================================
# A1:次级工具执行循环（与主控 api_server /api/chat 工具循环同源、同口径）
# ------------------------------------------------------------------------
# 设计要点:
#   1) 检测/解析口径与主控一致（成对标记 + 编辑专用通道 + 通用通道）;
#   2) 执行层延迟 import api_server 复用主控模块级函数,非另起一套;
#   3) 同步阻塞实现（次级运行在后台线程,无事件循环）;
#   4) 循环上限读取「该模型自己的」max_reply_rounds（预设 20）。
# 注意:源码中以常量拼接成对标记,避免写入时被上层标记解析误截断。
# ========================================================================
_TC_OPEN = "【工具调用" + "开始】"
_TC_CLOSE = "【工具调用" + "结束】"
_TOOL_BLOCK_RE = re.compile(re.escape(_TC_OPEN) + r"(.*?)" + re.escape(_TC_CLOSE), re.S)
# 全角冒号常量(源码以 chr 构造,规避写入通道把全角冒号吞成半角冒号)
_FC = chr(0xFF1A)
# 冒号分隔正则片段:匹配全角冒号或半角冒号
_FC_SEP = "[" + _FC + ":]"
# 通用通道参数名白名单（与主控 ALL_PARAM_NAMES 同口径）
_TOOL_PARAM_NAMES = {"file_name", "operation", "target_block", "content", "gzt_anchor",
                     "gzt_newtext", "path", "is_dir", "old_path", "new_name", "query", "cmd",
                     # 基础提效工具参数（2026-12-08）
                     "root", "depth", "pattern", "symbol", "ext", "expr", "base",
                     "action", "text", "task_id", "max_lines", "dedupe", "grep", "args", "timeout",
                     "digest", "mainline", "report", "conclusion", "count", "archive", "source",
                     "goal", "done_when", "done", "scope", "boundary", "owner", "role", "state", "limit", "section",
                     "manual", "manual_anchor", "manual_path", "anchor", "manual_file"}
# 修改类工具（防死循环与回填口径，与主控保持一致）
_TOOL_MODIFY_TOOLS = {"edit_file", "create_file", "delete_file", "rename_file", "write_file"}


def _tool_param_names(tool_name: str) -> set:
    """参数名白名单:注册表 + 旧集合兼容 + 插件参数。"""
    names = set(_TOOL_PARAM_NAMES)
    try:
        import tool_registry as _trp2
        names |= set(_trp2.param_names(tool_name))
    except Exception:
        pass
    if tool_name == "read_file":
        names.update({"start_line", "end_line"})
    if tool_name == "locate_symbol":
        names.update({"symbol", "file", "with_content"})
    # 视频区间参数仅 read_media 需要，按工具名放行（FIX-VIDEO-RANGE-008）
    if tool_name == "read_media":
        names.update({"start", "duration"})
    try:
        import api_server as _api
        cfg = _api.tool_template_manager.get_plugin_config(tool_name)
        if cfg:
            names.update([p["name"] for p in cfg.get("parameters", [])])
    except Exception:
        pass
    return names


def _tool_parse_params(tool_name: str, params_str: str) -> Dict[str, Any]:
    """解析参数列表文本 -> params（复刻主控口径:编辑专用通道 + 通用通道）"""
    params: Dict[str, Any] = {}
    raw = str(params_str or "")

    # ---- 编辑专用通道:长内容工具 100% 稳定优先，杜绝内容误截断 ----
    if tool_name in ("edit_file", "create_file"):
        try:
            norm = raw.replace(_FC, ":", 50)
            if tool_name == "edit_file":
                m = re.search(r'^[ \t]*file_name' + _FC_SEP + r'[ \t]*(.*?)(?=\n[ \t]*(operation|gzt_anchor|gzt_newtext|target_block|content)' + _FC_SEP + r'|\Z)', norm, re.S | re.M)
                if m:
                    params["file_name"] = m.group(1).strip()
                m = re.search(r'^[ \t]*operation' + _FC_SEP + r'[ \t]*(.*?)(?=\n[ \t]*(gzt_anchor|gzt_newtext|target_block|content)' + _FC_SEP + r'|\Z)', norm, re.S | re.M)
                if m:
                    params["operation"] = m.group(1).strip()
                m = re.search(r'^[ \t]*gzt_anchor' + _FC_SEP + r'[ \t]*(.*?)(?=\n[ \t]*gzt_newtext' + _FC_SEP + r'|\Z)', norm, re.S | re.M)
                if m:
                    v = m.group(1)
                    if v.startswith("\n"):
                        v = v[1:]
                    params["gzt_anchor"] = v.rstrip("\n")
                m = re.search(r'^[ \t]*gzt_newtext' + _FC_SEP + r'(.*)', norm, re.S | re.M)
                if m:
                    v = m.group(1)
                    if v.startswith("\n"):
                        v = v[1:]
                    params["gzt_newtext"] = v.rstrip("\n")
                if "file_name" in params and "operation" in params:
                    if params.get("operation") in ("insert_start", "insert_end") or "gzt_anchor" in params:
                        return params
            elif tool_name == "create_file":
                m = re.search(r'^[ \t]*path' + _FC_SEP + r'[ \t]*(.*?)(?=\n[ \t]*(is_dir|gzt_newtext|content)' + _FC_SEP + r')', norm, re.S | re.M)
                if m:
                    params["path"] = m.group(1).strip()
                m = re.search(r'^[ \t]*is_dir' + _FC_SEP + r'[ \t]*(.*?)(?=\n[ \t]*(?:gzt_newtext|content)' + _FC_SEP + r'|$)', norm, re.S | re.M)
                if m:
                    params["is_dir"] = m.group(1).strip().lower() in ("true", "1", "yes")
                m = re.search(r'^[ \t]*(?:gzt_newtext|content)' + _FC_SEP + r'[ \t]*(.*)', norm, re.S | re.M)
                if m:
                    v = m.group(1)
                    if v.startswith("\n"):
                        v = v[1:]
                    params["gzt_newtext"] = v.rstrip()
                if "path" in params:
                    return params
        except Exception:
            params = {}

    # ---- 通用通道:顶格参数名切分,内容原样保留（含换行/缩进） ----
    # 【P0-2 修复 2026-11-06】吞内容型参数（cmd/content）一旦开始收集，后续顶格行一律归入
    # 该参数，不再识别为新参数起点。根因:命令/正文值内出现 "query:"/"content:" 等顶格
    # 白名单行时，原逻辑会把当前参数提前切断（实测 29→4，且多出 query/content 错误参数）。
    # 【返工 2026-11-06 · 审查 P1/X1】曾扩到 5 个（cmd/content/gzt_newtext/gzt_anchor/target_block）。
    # 【再返工 2026-11-06 · X4 边界实测】实测发现 target_block 加入后会吞掉其后的 content:
    #   X4 输入 target_block:'old' + content:'new' → 结果 keys=['operation','target_block']，
    #   content 丢失。真实 edit_file 旧格式（target_block + content）同样会被吞。
    # 按「X4 发现误吞即停手」铁律，回撤为 3 个（均为各自工具末位，不吞任何后续合法参数）:
    #   cmd         → exec_cmd 唯一参数，末位
    #   content     → create_file 末位（与 gzt_newtext 二选一）/ edit_file delete 时 setdefault
    #   gzt_newtext → edit_file、create_file 末位（专用通道 (.*) 贪婪到块尾）
    # gzt_anchor / target_block 的截断修复须改 edit_file 专用通道正则（加 target_block 前瞻解析），
    # 超出本轮「只改 _BULK_PARAMS 一处」范围，已停手报玲珑拍板，未擅自扩改。
    # 新增含长内容参数的工具时，必须同步加入此集合；加入前须确认该参数位于参数列表末尾。
    _BULK_PARAMS = {"cmd", "content", "gzt_newtext"}
    names = _tool_param_names(tool_name)
    _is_mcp = str(tool_name).startswith("mcp__") or str(tool_name).startswith("recipe__")
    # 【FIX-MCP-SCHEMA-PARSE-001】MCP 参数名以服务端 inputSchema 为准:
    # 旧规则「任何顶格 key: 行都算新参数」会把脚本里的 for x: / if y: 当成参数，code 被静默截断。
    _mcp_schema_names = None
    _mcp_required: List[str] = []
    _mcp_unknown: List[str] = []
    if str(tool_name).startswith("mcp__"):
        try:
            import mcp_client as _mc_schema2
            _sn2, _sr2 = _mc_schema2.tool_param_names(tool_name)
            if _sn2:
                _mcp_schema_names = set(_sn2)
                _mcp_required = list(_sr2 or [])
        except Exception:
            _mcp_schema_names = None
    _names_for_check = set(names) | set(_mcp_schema_names or ())
    cur_name = None
    cur_val: List[str] = []
    for line in raw.split("\n"):
        check_line = line
        for pn in _names_for_check:
            if line.lstrip().startswith(pn + _FC):
                check_line = line.replace(_FC, ":", 1)
                break
        # 吞内容型参数生效中:跳过新参数识别,整行原样追加
        if (cur_name not in _BULK_PARAMS) and (not line.startswith((" ", "\t"))) and ":" in check_line.strip():
            k = check_line.split(":", 1)[0].strip()
            if _mcp_schema_names is not None:
                _k_ok = bool(k) and (k in _mcp_schema_names) and (k not in params)
                if k and (k not in params) and not _k_ok:
                    _mcp_unknown.append(k)
            else:
                _k_ok = bool((( _is_mcp and k) or k in names) and k not in params)
            if _k_ok:
                if cur_name is not None:
                    params[cur_name] = "\n".join(cur_val).rstrip("\n")
                cur_name = k
                cur_val = [check_line.split(":", 1)[1]]
                continue
        if cur_name is not None:
            cur_val.append(line)
    if cur_name is not None:
        params[cur_name] = "\n".join(cur_val).rstrip("\n")
    # 【FIX-MCP-SCHEMA-PARSE-001】schema 可用时校验必填参数；缺参把可疑拼错的参数名一并报出
    if _mcp_schema_names is not None and _mcp_required:
        _missing = [p for p in _mcp_required if p not in params or not str(params[p]).strip()]
        if _missing:
            _tip = ""
            if _mcp_unknown:
                _kw2 = {"if", "else", "elif", "for", "while", "try", "except", "finally", "def",
                        "class", "with", "return", "import", "from", "raise", "assert", "break",
                        "continue", "pass", "print"}
                _sus = [x for x in dict.fromkeys(_mcp_unknown)
                        if str(x).isidentifier() and str(x) not in _kw2]
                if _sus:
                    _tip = "；检测到未识别的参数名（可能拼错）:" + "、".join(_sus[:5])
            params["__parse_error__"] = (f"❌ 参数解析失败:{_missing[0]}参数值为空，"
                                         f"请检查格式是否正确（参数名必须顶格写，冒号使用英文/中文冒号均可）{_tip}")

    # ---- 统一后置:类型归一（与主控口径一致） ----
    if tool_name == "edit_file" and params.get("operation") == "delete":
        params.setdefault("content", "")
    if "is_dir" in params and isinstance(params["is_dir"], str):
        params["is_dir"] = params["is_dir"].strip().lower() == "true"
    for k, v in list(params.items()):
        if k in ("content", "target_block", "gzt_newtext", "gzt_anchor") or not isinstance(v, str):
            continue
        vs = v.strip()
        if vs and (vs[0] in '{["0123456789-tfn' or vs in ("true", "false", "null")):
            try:
                import json as _json
                pv = _json.loads(vs)
                if not isinstance(pv, str):
                    params[k] = pv
            except Exception:
                pass
    return params


def _tool_parse_blocks(text: str) -> List[Dict[str, Any]]:
    """从模型输出文本解析工具调用块 -> [{name, params}, ...]
    【P0-1 修复 2026-11-06】弃用 _TOOL_BLOCK_RE.findall 非贪婪匹配（cmd 值含结束标记字面量
    即被腰斩，实测 13→5），改为与主控侧（api_server.py 逐行扫描）同口径:
    仅当整行 strip 后与起止标记完全相等时才计为边界，正文内提及/示例引用不参与切分。
    与主控侧注释「正则 .*? 会把相邻两个块跨块合并成一个大块」同一问题、同一修法。
    """
    blocks: List[Dict[str, Any]] = []
    raw_blocks: List[str] = []
    in_block = False
    buf: List[str] = []
    for scan_line in str(text or "").splitlines():
        s = scan_line.strip()
        if s == _TC_OPEN:
            in_block = True
            buf = []
        elif s == _TC_CLOSE:
            if in_block:
                raw_blocks.append("\n".join(buf))
                in_block = False
                buf = []
        elif in_block:
            buf.append(scan_line)
    for raw in raw_blocks:
        body = raw.strip()
        m = re.search(r'工具名称' + _FC_SEP + r'\s*(\w+)', body)
        if not m:
            continue
        name = m.group(1).strip()
        pm = re.search(r'参数列表' + _FC_SEP + r'\s*(.*)', body, re.S)
        if not pm:
            continue
        _blk_params = _tool_parse_params(name, pm.group(1))
        _blk_err = _blk_params.pop("__parse_error__", "") if isinstance(_blk_params, dict) else ""
        _blk: Dict[str, Any] = {"name": name, "params": _blk_params}
        if _blk_err:
            _blk["error"] = _blk_err
        blocks.append(_blk)
    # 【2026-12-09】原生格式兜底:模型偶尔会输出 DeepSeek 原生 XML 工具调用
    #   <｜｜DSML｜｜invoke name="exec_cmd">…</…>，不是本平台的【工具调用开始】协议。
    #   以前解析结果为空 → 被判"无工具且无@主控" → 任务中断（实测 T-3538/T-3540）。
    #   这里把原生调用转成标准 {name, params} 结构，后续执行链路完全复用。
    if not blocks and "DSML" in str(text or ""):
        try:
            # 兼容真实输出里的空格:<｜｜DSML｜｜ invoke name="...">（实测 T-3538）
            # 同时兼容当前 DeepSeek 输出的单竖线形式:<｜DSML｜ invoke name="...">。
            _inv = re.compile(
                r'<\s*[｜|]+\s*DSML\s*[｜|]+\s*invoke\b[^>]*?name="([^"]+)"[^>]*>(.*?)'
                r'</\s*[｜|]+\s*DSML\s*[｜|]+\s*invoke\s*>',
                re.S | re.I)
            _par = re.compile(
                r'<\s*[｜|]+\s*DSML\s*[｜|]+\s*parameter\b[^>]*?name="([^"]+)"[^>]*>(.*?)'
                r'</\s*[｜|]+\s*DSML\s*[｜|]+\s*parameter\s*>',
                re.S | re.I)
            for _m in _inv.finditer(str(text or "")):
                _name = _m.group(1).strip()
                _body = _m.group(2)
                _params: Dict[str, Any] = {}
                for _pm in _par.finditer(_body):
                    _v = _pm.group(2)
                    for _a, _b in (("&quot;", '"'), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&")):
                        _v = _v.replace(_a, _b)
                    _params[_pm.group(1)] = _v.strip("\n")
                if _name:
                    blocks.append({"name": _name, "params": _params})
            if blocks:
                try:
                    import json as _json_d
                    _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
                    os.makedirs(_d, exist_ok=True)
                    with open(os.path.join(_d, "trunc_diag.jsonl"), "a", encoding="utf-8") as _f:
                        _f.write(_json_d.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                "type": "dsml_converted",
                                                "names": [b.get("name") for b in blocks]},
                                               ensure_ascii=False) + "\n")
                except Exception:
                    pass
        except Exception as _e_dsml:
            print(f"[Orchestrator] 原生工具调用解析失败(忽略): {str(_e_dsml)[:120]}")
    return blocks


def _rounds_left_hint(total: int, round_no: int) -> str:
    """【T-272】倒数第二轮的工具反馈提示:明确写出「剩余 N 轮」（原生/文本两套工具循环共用）。"""
    _left = max(1, int(total) - int(round_no))
    return (
        f"🛑【系统强制提示】工具调用轮次即将用完:本槽位上限 {int(total)} 轮，当前第 {int(round_no)} 轮，"
        f"剩余 {_left} 轮（仅剩 {_left} 次回复机会）。"
        "下一轮禁止再出现任何工具调用标记/原生 tool call，必须立即停止调用工具并直接输出当前任务的阶段性总结:"
        "①已完成的内容与执行结果；②未完成的事项明确告知，顺延到下一轮任务中执行。")


def _exhaust_closure_note(task_id: str, report: str = "") -> str:
    """【T-272】轮次耗尽时判断「任务是否已提交/闭环」，给主控一行结论+依据。

    判定依据（按优先级）:
      ① meta.state_name ∈ TERMINAL_STATES 或 文档状态=已完成 → 已闭环;
      ② 任务文档状态=待确认（或 meta.doc_state=待确认）→ 已提交待确认（未归档）;
      ③ 最后输出含 @主控/@玲珑 → 已提交;
      ④ 其余 → 未提交/未闭环（模型未输出最终回报）。
    """
    _st, _ms, _md = "", "", ""
    try:
        import base_tools as _bt_x
        import json as _json_x
        _doc = _json_x.loads(_bt_x.task_read(task_id, "1") or "{}")
        _st = str((_doc or {}).get("status") or "")
    except Exception:
        _st = ""
    try:
        _m = get_task(task_id) or {}
        _ms = str(_m.get("state_name") or "")
        _md = str(_m.get("doc_state") or "")
    except Exception:
        pass
    if _ms in TERMINAL_STATES or _md == "已完成" or _st == "已完成":
        return f"已闭环/已提交（任务状态:{_ms or '未知'}，文档状态:{_st or _md or '未知'}）"
    if _st == "待确认" or _md == "待确认":
        return f"已提交待确认（文档状态:{_st or _md}，尚未归档闭环）"
    if _has_main_mention(report):
        return f"已提交（最后输出含 @主控，文档状态:{_st or _md or '未知'}）"
    return f"未提交/未闭环（任务状态:{_ms or '未知'}，文档状态:{_st or _md or '未知'}；模型未输出最终回报）"


def _call_model_with_tools(slot: int, messages: List[dict], session_id: str,
                           max_rounds: int = 20, temperature: float = 0.5,
                           max_tokens: Optional[int] = None,
                           task_id: str = "", kind: str = "dev",
                           history_out: Optional[List[str]] = None,
                           messages_out: Optional[List[dict]] = None,
                           project: str = "",
                           interrupt_out: Optional[List[str]] = None,
                           exhaust_info: Optional[Dict[str, Any]] = None) -> str:
    """A1:次级工具执行循环（与主控 api_server /api/chat 同源同口径）

    流程:调模型 → 检测工具块 → 执行 → 回填 messages → 再调模型 → 无工具即结束
    - 所有次级槽位共用本函数（只传各自 slot），行为完全一致;
    - max_rounds 读取「该模型自己的」max_reply_rounds（预设 20）;
    - 执行器为同步阻塞实现（次级运行在后台线程，无事件循环）;
    - 返回最后一轮 AI 原文（即任务总结，2a 口径）;
    - task_id/kind（新增,可选）:传值后 think/tool 过程消息会同步落盘到次级会话文件，
      让晚打开/切项目后的历史回读也能看到完整过程（不传 → 不落盘，旧调用零回归）。
    - history_out（新增,可选）:传值后按「轮」累积记忆落盘片段（每轮 AI 正文原文 +
      每轮工具执行结果「工具执行结果:…」段），由调用方 _run_task 收尾时按主模型
      latest_chat_history_{项目}.json 口径一次性拼装「用户问:…\n回答:…」落盘;
      不传（旧调用）→ 零影响，行为与改造前完全一致。
    - interrupt_out（新增,2026-10-24）:传值后，若某轮「无工具调用 且 无@主控」被判定为
      任务中断，则把中断提示串追加进该列表，供调用方 _run_task 收尾统一标记「已中止」；
      不传（旧调用）→ 中断仍会被检测处置，只是不向外回报，其余行为零变化。
    """
    conv: List[dict] = list(messages or [])
    accumulated: List[str] = []
    _native_retry = 0
    total = max(1, int(max_rounds or 1))
    if exhaust_info is not None:
        exhaust_info.clear()
    _last_cur = ""
    import message_context as _mc_native
    import native_tools as _nt_native
    _reasoning_mode = _mc_native.get_reasoning_mode(int(slot))
    _native_mode = _reasoning_mode == _mc_native.REASONING_MODE_NATIVE
    _native_tools = _nt_native.build_native_tools(int(slot)) if _native_mode else []
    # CTX-ORDER-001:分离 head(项目上下文) / tail(人设+工具+规则)，累积区 conv 不含这两段；
    # 每轮调用前重新组装，保证末尾 system 恒紧邻生成；工具结果 append 到 conv 后 tail 仍在末尾。
    # 末尾/开头不是 system 时（旧调用形态）原样透传，零回归。
    _tail_txt = ""
    if conv and conv[-1].get("role") == "system":
        _tail_txt = str(conv.pop().get("content") or "")
    _head_txt = ""
    if conv and conv[0].get("role") == "system":
        _head_txt = str(conv.pop(0).get("content") or "")
    if _native_mode:
        _tail_txt += (
            "\n【原生工具模式】当前使用 API tools 原生工具调用；"
            "需要调用工具时必须使用原生 tool calls，不要输出【工具调用开始】文本块。"
            "工具结果由系统以 tool 消息回传。\n"
        )
    # 只记录本次任务新增的真实消息；conv 中的历史来自账本，不能再次落盘造成翻倍。
    _new_start = max(0, len(conv) - 1)
    _empty_rounds = 0  # 【2026-12-09】空正文轮次计数（只有思考、没有正文）
    _task_progress = False  # 【阶段二 P2】本轮是否通过 task_* 提交了进展
    _exhausted = False  # 原生/文本工具循环用完轮次仍没有最终回报
    for round_no in range(1, total + 1):
        # 流式改造:逐 delta 实时推送真思考 + 正文，让次级窗口具备与主对话页一致的逐字流式观感
        # CTX-ORDER-001:每轮重组消息——复用主控同一把尺子（含 SUPPORT_MULTI_SYSTEM 降级），主次不漂移。
        # conv 是累积区（含历史 + 工具结果），只作为组装输入，不做重建，工具结果永不丢失。
        try:
            import api_server as _api_cm
            _call_msgs = _api_cm._compose_chat_messages(
                _head_txt, conv, _tail_txt, _api_cm.SUPPORT_MULTI_SYSTEM)
        except Exception as _e_cm:
            print(f"[Orchestrator] 消息组装失败(降级直传): {str(_e_cm)[:120]}")
            _call_msgs = list(conv) + ([{"role": "system", "content": _tail_txt}] if _tail_txt else [])
        _call_msgs = _mc_native.to_provider_messages(_call_msgs, _reasoning_mode)
        # 说明:
        #   ① 回调 on_reasoning → ai_reasoning（真思考，来自 delta.reasoning_content）
        #   ② 回调 on_content   → ai_output_stream（正文，含工具调用指令块）
        #   ③ 中间轮与最终轮统一走流式（此前只有中间轮整段推、最终轮靠 report 整段 → 无流式感）
        #   ④ 降级兜底:若模型端不支持 stream 或中途异常，_call_model_stream 自动回退整段调用，
        #      此时回调不会触发 → 由下方「回调未产生增量」分支补推一次，保证前端不空白。
        _reason_buf: List[str] = []
        _content_buf: List[str] = []

        def _on_reasoning_chunk(chunk: str) -> None:
            if not chunk:
                return
            _reason_buf.append(chunk)
            try:
                # 【方案C·串台修复】透传 project → 通道键带项目维度，项目A 与 项目B 物理隔离
                push_secondary_event(session_id, "ai_reasoning", chunk, slot=slot, project=project)
            except Exception as _e:
                print(f"[Orchestrator] ai_reasoning 推送失败(忽略): {str(_e)[:120]}")

        def _on_content_chunk(chunk: str) -> None:
            if not chunk:
                return
            _content_buf.append(chunk)
            try:
                # 【方案C·串台修复】透传 project → 通道键带项目维度
                push_secondary_event(session_id, "ai_output_stream", chunk, slot=slot, project=project)
            except Exception as _e:
                print(f"[Orchestrator] ai_output_stream 推送失败(忽略): {str(_e)[:120]}")

        _usage_out = {}
        _native_calls: List[dict] = []
        try:
            # 流式入口:同一次调用里同时拿到「正文 + 真思考」（避免为拿思考再调一次模型）
            # CTX-ORDER-001:传组装后的消息（head + conv + tail），累积区 conv 不动
            try:
                import cache_diag as _cd_sec
                _cd_sec.record(slot, session_id, _call_msgs, tag="secondary")
            except Exception:
                pass
            text, reasoning = _call_model_stream(
                slot, _call_msgs,
                on_reasoning=_on_reasoning_chunk, on_content=_on_content_chunk,
                temperature=temperature, max_tokens=max_tokens,
                usage_out=_usage_out,
                tools=(_native_tools if _native_mode else None),
                tool_calls_out=(_native_calls if _native_mode else None),
                extra_request_kwargs=(
                    {"top_p": 0.9, "extra_body": {"thinking": {"type": "enabled"},
                                                  "reasoning_effort": "high"}}
                    if _native_mode else None
                ),
            )
        except Exception as e:
            # 【2026-12-04 修正】模型调用失败必须上抛:
            #   原实现把 "❌ 模型调用失败…" 当作正常回报返回，导致 _run_task 走验收重试、
            #   最终标成「已闭环」（实测 T-3182 六秒"完成"，401 被完全吞掉）。
            #   上抛后由 _run_task 的 except 统一收尾为「已中止」并回报主控。
            print(f"[Orchestrator] 模型调用失败(slot={slot}): {str(e)[:200]}")
            raise
        # 优先使用 chat_with 透传的真实 usage；只有渠道不返回 usage 时才估算兜底。
        try:
            import usage_stats as _us_sec
            _u_obj = (_usage_out or {}).get("usage")
            if _u_obj is not None:
                _uv = _us_sec.extract_usage(_u_obj)
                try:
                    from model_registry import get_slot_config as _get_slot_cfg
                    _mname = str((_get_slot_cfg(slot) or {}).get("model_name") or "")
                except Exception:
                    _mname = ""
                _us_sec.record(slot=slot, model=_mname,
                               prompt_tokens=_uv["prompt"],
                               completion_tokens=_uv["completion"],
                               cache_hit=_uv["hit"],
                               cache_miss=_uv["miss"],
                               source="api_call", session_id=session_id, calls=1)
            else:
                _in_chars = sum(len(str(m.get("content") or "")) for m in (_call_msgs or []))
                _us_sec.record(slot=slot, model="",
                               prompt_tokens=int(_in_chars / 1.6),
                               completion_tokens=int((len(str(text or "")) + len(str(reasoning or ""))) / 1.6),
                               source="est", session_id=session_id)
        except Exception:
            pass
        cur = str(text or "")
        reasoning = str(reasoning or "")
        _last_cur = cur
        if _native_mode:
            if _native_calls:
                conv.append(_mc_native.assistant_message(cur, reasoning, _native_calls, _reasoning_mode))
                try:
                    push_secondary_event(session_id, "ai_output", cur, slot=slot, project=project)
                except Exception:
                    pass
                for _ncall in _native_calls:
                    _nname = str((_ncall.get("function") or {}).get("name") or "")
                    if _nname in ("task_append", "task_close", "task_state", "task_claim"):
                        _task_progress = True
                    _nargs_raw = str((_ncall.get("function") or {}).get("arguments") or "{}")
                    _nres = ""
                    try:
                        _nargs = json.loads(_nargs_raw) if _nargs_raw.strip() else {}
                        if not isinstance(_nargs, dict):
                            _nargs = {}
                    except Exception as _nje:
                        _nargs = {}
                        _nres = f"❌ 原生工具参数不是合法 JSON: {str(_nje)[:160]}"
                    if not _nres:
                        try:
                            _nres = _execute_tool_sync(_nname, _nargs, session_id)
                        except Exception as _nte:
                            _nres = f"❌ 原生工具执行异常: {str(_nte)[:200]}"
                    conv.append(_mc_native.tool_message(str(_nres or ""), str(_ncall.get("id") or ""), _nname))
                # 【T-272】倒数第二轮提示:原生模式此前 continue 直接跳过文本分支的收尾提示 → 这次没体现
                if total - round_no == 1:
                    conv.append({"role": "user", "content": _rounds_left_hint(total, round_no)})
                continue
            if not cur.strip():
                # 原生模式也可能只有 reasoning 没有正文；不能把空正文当成
                # “任务已完成”静默闭环。先纠偏两次，仍为空则按未完成处理。
                _empty_rounds += 1
                if _empty_rounds <= 2 and round_no < total:
                    conv.append({"role": "user", "content": (
                        "⚠️【系统提示】你上一轮没有输出任何正文（只有思考内容）。"
                        "请直接输出任务结论与 @玲珑 回报，不要只思考。")})
                    continue
                _exhausted = True
                break
            conv.append(_mc_native.assistant_message(cur, reasoning, None, _reasoning_mode))
            accumulated.append(cur)
            try:
                push_secondary_event(session_id, "ai_output", cur, slot=slot, project=project)
            except Exception:
                pass
            break
        # 【2026-12-09】空正文自愈:模型有时只输出思考(reasoning)、正文为空，
        #   旧逻辑会把它当成"无工具且无@主控"→ 任务中断（实测"空转型"中断）。
        #   这里先回灌一句提示让它继续，连续 2 次仍空才走中断判定。
        if not cur.strip():
            _empty_rounds += 1
            try:
                import json as _json_e
                _d_e = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
                os.makedirs(_d_e, exist_ok=True)
                with open(os.path.join(_d_e, "trunc_diag.jsonl"), "a", encoding="utf-8") as _f_e:
                    _f_e.write(_json_e.dumps({
                        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "type": "empty_round", "task_id": str(task_id or ""),
                        "slot": int(slot), "round": int(round_no),
                        "reasoning_len": len(reasoning),
                    }, ensure_ascii=False) + "\n")
            except Exception:
                pass
            print(f"[Orchestrator] 第 {round_no} 轮正文为空（reasoning {len(reasoning)} 字），"
                  f"回灌提示要求继续（{_empty_rounds}/2）")
            if _empty_rounds <= 2:
                conv.append({"role": "user", "content": (
                    "⚠️【系统提示】你上一轮没有输出任何正文（只有思考内容）。"
                    "请直接输出工具调用块，或给出任务结论与 @玲珑 回报，不要只思考。")})
                continue
        # 降级兜底:若流式回调未产生任何增量（模型端不支持 stream / 中途异常已降级整段），
        # 则在此补推一次整段，保证前端一定能看到本轮内容。
        if reasoning and not _reason_buf:
            try:
                # 【方案C·串台修复】透传 project → 通道键带项目维度
                push_secondary_event(session_id, "ai_reasoning", reasoning, slot=slot, project=project)
            except Exception as _e:
                print(f"[Orchestrator] ai_reasoning 补推失败(忽略): {str(_e)[:120]}")
        if cur and not _content_buf:
            try:
                # 【方案C·串台修复】透传 project → 通道键带项目维度
                push_secondary_event(session_id, "ai_output_stream", cur, slot=slot, project=project)
            except Exception as _e:
                print(f"[Orchestrator] ai_output_stream 补推失败(忽略): {str(_e)[:120]}")
        # 【需求2·分气泡】本轮 AI 正文收尾 → 补推 ai_output 终态事件（对齐主对话页 PageO0x2f.vue L908-916 口径）:
        #   前端收到 ai_output 后显式置空 roundThinkMsg / roundAiMsg 指针,
        #   下一轮流式（ai_output_stream）自然落到新气泡 —— 与主对话页分轮机制 100% 同构。
        #   工具执行结果按用户口径不推前端 → 用户看到的一轮一轮分气泡 = 纯 AI 输出内容。
        #   与 report 事件不冲突:前端 report 分支优先用 streamedThisTurn 判重,不会重复 push。
        if cur:
            try:
                # 【方案C·串台修复】透传 project → 通道键带项目维度
                push_secondary_event(session_id, "ai_output", cur, slot=slot, project=project)
            except Exception as _e:
                print(f"[Orchestrator] ai_output 终态推送失败(忽略): {str(_e)[:120]}")
        # 过程消息（think / ai）按决策3不再落盘；SSE 实时推送已在上方完成，前端显示不受影响。
        if cur:
            accumulated.append(cur)
            # 记忆文件累积（可选）:调用方传 history_out 时，把每轮 AI 正文原文累积下来，
            # 供 _run_task 收尾时按主模型口径拼装「用户问:…\n回答:…」一次性落盘。
            # 不传（旧调用）→ 零影响，SSE 实时推送与返回值语义均不变。
            if history_out is not None:
                history_out.append(cur)
        # 【2026-10-12 根因修复·次级通道补全器接入】
        # 根因:玲珑派发的开发任务走本函数，与主控 /api/chat 是两条物理隔离链路;
        #   而工具块补全器此前只存在于 api_server 的 /api/chat 内，本链路零兜底:
        #   模型漏写结束标记时，下方 _TOOL_BLOCK_RE.findall 抓不到该块 →
        #   _tool_parse_blocks 返回空 → if not blocks 直接 break（误判"无工具调用"）→
        #   工具不执行、文件不写入、任务中断。这是"主链路改了、任务链未改"的真实根因。
        # 做法:解析前先补全（复用 api_server 同一份实现，两端永远同一把尺子）;
        #   仅补"结束标记"、不猜任何内容;无补足时原样返回，零行为变更;
        #   遇新开始标记先就地闭合旧块 —— 连续多块均未闭合的场景也能正确拆块。
        # 注意:上方 SSE 已按原文推送、history_out 已按原文落盘 —— 前端显示与记忆不受影响。
        try:
            import api_server as _api_ac
            _cur_fixed, _ac_pad = _api_ac._autoclose_tool_blocks(cur)
            if _ac_pad > 0:
                print(f"[Orchestrator] 检测到本轮回复中有 {_ac_pad} 个工具块缺少结束标记，"
                      f"已在解析前自动补全（仅补标记，不补内容）")
                cur = _cur_fixed
        except Exception as _e_ac:
            print(f"[Orchestrator] 工具块补全失败(忽略，按原文解析): {str(_e_ac)[:120]}")
        # 严格协议：原生工具调用 → 不执行，要求重发（最多 2 次）
        try:
            import tool_protocol_guard as _tpg2
            _nat = _tpg2.detect_native_tool_call(cur)
            if _nat and not _tpg2.has_platform_block(cur):
                _native_retry += 1
                if _native_retry > 2:
                    return (f"【任务状态】未完成\n【未完成部分】模型未按工具协议输出"
                            f"（{_nat.get('format')}），片段：{str(_nat.get('snippet'))[:300]}")
                conv.append({"role": "assistant",
                             "content": "[原生工具调用已拦截，已要求改用平台格式]"})
                conv.append({"role": "user", "content": _tpg2.correction_message(str(_nat.get("format")))})
                continue
        except Exception as _tpg2_e:
            print(f"[Orchestrator] 协议检测失败（忽略）: {_tpg2_e}")
        blocks = _tool_parse_blocks(cur)
        if any(str(b.get("name") or "") in ("task_append", "task_close", "task_state", "task_claim")
               for b in (blocks or [])):
            _task_progress = True
        if not blocks:
            # 【2026-10-13 根因修复·取消静默闭环】
            # 原「无块即 break」把「解析失败/输出截断」当成了「模型已收尾」:
            #   模型输出半截工具块（只有开始标记、缺名称/参数/结束标记）时，
            #   工具结果永远回灌不到模型（下方 conv.append(user) 回灌走不到），任务被静默当完成。
            # 按用户口径:闭环只能由「模型自己不再调工具、给出总结」体现，代码不得代判。
            #   ① 输出里无开始标记 → 真·模型已给总结 → 正常结束（唯一合法闭环出口）;
            #   ② 输出里有开始标记但块不完整 → 截断异常，非闭环;回灌纠错提示让模型重发。
            if _TC_OPEN in str(cur or ""):
                # 【2026-12-09】诊断:记录不完整块的原文尾部与标记计数，便于确认是
                #   "重复块/错标记/真截断"中的哪一种（logs/trunc_diag.jsonl）。
                try:
                    import json as _json_t
                    _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
                    os.makedirs(_d, exist_ok=True)
                    with open(os.path.join(_d, "trunc_diag.jsonl"), "a", encoding="utf-8") as _f:
                        _f.write(_json_t.dumps({
                            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                            "task_id": str(task_id or ""), "slot": int(slot),
                            "round": int(round_no),
                            "open": str(cur or "").count(_TC_OPEN),
                            "close": str(cur or "").count(_TC_CLOSE),
                            "tail": str(cur or "")[-400:],
                        }, ensure_ascii=False) + "\n")
                except Exception:
                    pass
                # 【2026-12-09 误判修复】把本轮残缺文本从累积区/记忆区移除:
                #   否则该文本会进入最终 dev_report，即使后续重发成功，收尾仍会
                #   因残留「【工具调用开始】」被判"输出截断"，把已完成的任务标中止。
                try:
                    if accumulated:
                        accumulated.pop()
                except Exception:
                    pass
                try:
                    if history_out is not None and history_out:
                        history_out.pop()
                except Exception:
                    pass
                print(f"[Orchestrator] 第 {round_no} 轮检测到工具调用块不完整（有开始标记、无完整内容），"
                      f"已回灌纠错提示要求模型重发")
                conv.append({"role": "assistant", "content": cur})
                conv.append({"role": "user", "content": (
                    "⚠️【系统提示】你上一条回复中的工具调用块不完整:缺少"
                    "「工具名称」/「参数列表」/「" + _TC_CLOSE + "」中的一项或多项，系统无法执行。"
                    "请重新完整输出该工具调用块（四部分必须齐全）。"
                    "若内容较长，请拆成多个工具块，每块不超过 150 行，不要一次写入整份大文件。")})
                continue
            # 🔴【2026-10-24 新增·次级模型任务中断检测】用户定义，一刀切:
            #   「无工具调用」且「无 @主控」→ A 且 B 同时成立 = 任务中断。
            #   此时既无工具结果回灌（无继续循环的条件），也无任务提交（无 @主控），
            #   原实现直接 break 当正常闭环 → 用户白等、静默卡死、浪费 tokens。
            #   故:先判 @主控（与 push_secondary_to_main 共用 _has_main_mention，唯一口径）:
            #     ① 有 @主控 → 模型已提交任务 → 不误报，走原 break 正常闭环；
            #     ② 无 @主控 → 判为中断 → 次级窗口气泡提示 + @主控 报警唤起主控，
            #        并把原因串写入 interrupt_out 供 _run_task 收尾标记「已中止」。
            #   注意:此处**不调用 finalize**（advance 无终态保护，会被 _run_task 覆盖）。
            if not _has_main_mention(cur) and not _task_progress:
                _ir_sender = "次级模型"
                try:
                    for _it_p in (build_role_pool() or []):
                        if int(_it_p.get("slot", 0) or 0) == int(slot):
                            _pn_p = str(_it_p.get("persona_name", "") or "").strip()
                            if _pn_p:
                                _ir_sender = _pn_p
                            break
                except Exception as _e_pn:
                    print(f"[Orchestrator] 中断回报发送者取值失败(回退默认): {str(_e_pn)[:120]}")
                _ir_reason = _on_secondary_interrupt(
                    session_id, slot, cur, task_id, project=project, sender=_ir_sender)
                if interrupt_out is not None:
                    interrupt_out.append(_ir_reason)
                print(f"[Orchestrator] 第 {round_no} 轮判定为任务中断（无工具且无@主控）:{_ir_reason}")
                break
            break  # 真·无工具调用 → 模型已给总结，正常结束（唯一合法闭环出口）
        # 回填 assistant 本轮到对话（与主控 messages.append 口径一致）
        conv.append({"role": "assistant", "content": cur})
        # 依次执行本轮所有工具
        results: List[str] = []
        for idx, blk in enumerate(blocks):
            name = str(blk.get("name") or "").strip()
            params = blk.get("params") or {}
            if blk.get("error"):
                results.append(f"🔹 指令{idx + 1}执行结果:{blk.get('error')}")
                continue
            if not name:
                results.append("❌ 工具指令解析失败:缺少工具名称字段")
                continue
            try:
                res = _execute_tool_sync(name, params, session_id)
            except Exception as e:
                res = f"❌ 工具执行异常:{str(e)[:200]}"
            results.append(f"🔹 指令{idx + 1}执行结果:{res}")
        # 记忆文件累积（可选）:本轮工具执行结果按主模型口径追加为「工具执行结果:…」段，
        # 与 api_server 主模型 structured_content 的写法逐字同构（Q4=A 恢复落盘）。
        # 不传（旧调用）→ 零影响，工具结果仍只在本任务内存对话 conv 中回填给模型。
        if history_out is not None and results:
            history_out.append("工具执行结果:" + "\n".join(results))
        conv.append({"role": "user", "content": "\n".join(results)})
        # A6 补插:媒体像素只能落在 user 角色多模态消息内（工具角色不接受 image_url 块）
        # 与主控 api_server 完全同源（同一 media_reader 登记表 + 同一总量闸门），无登记则零开销跳过
        try:
            import media_reader as _mr2
            _pend2 = _mr2.take_media()
            if _pend2:
                _cfg2 = _mr2.get_media_config()
                _lim2 = int(float(_cfg2.get("media_total_max_mb", 12.0)) * 1024 * 1024)
                _keep2, _used2, _drop2 = [], 0, 0
                for _it in _pend2:
                    _b2 = int(len(_it.get("b64", "")) * 3 / 4)
                    if _keep2 and _used2 + _b2 > _lim2:
                        _drop2 += 1
                        continue
                    _keep2.append(_it)
                    _used2 += _b2
                _ln2 = [f"📎 本次读取 {len(_pend2)} 项媒体，随本消息传入 {len(_keep2)} 项:"]
                _blk2 = [{"type": "text", "text": ""}]
                for _i2, _it in enumerate(_keep2, 1):
                    _m2 = _it.get("meta") or {}
                    _k2 = "图片" if _it.get("kind") == "image" else "视频帧"
                    _ln2.append(f"{_i2}. [{_k2}] {_it.get('path')}｜{_m2.get('width')}x{_m2.get('height')}｜{_m2.get('final_size_mb')}MB")
                    _blk2.append({"type": "image_url", "image_url": {"url": f"data:{_m2.get('mime', 'image/jpeg')};base64,{_it.get('b64')}"}})
                if _drop2:
                    _ln2.append(f"⚠️ 受总量上限 {_cfg2.get('media_total_max_mb')}MB 限制，已裁剪 {_drop2} 项未传入")
                _blk2[0]["text"] = "\n".join(_ln2)
                conv.append({"role": "user", "content": _blk2})
        except Exception as _e2:
            print(f"[Orchestrator] 媒体像素补插失败(忽略): {str(_e2)[:120]}")
        # 说明（A1 口径）:工具执行结果不单独推送/落盘 —— 主对话页从未有此独立节点，
        #   工具结果仅在本任务的「内存对话 conv」中回填给模型，供其继续下一轮决策。
        #   这样次级窗口 100% 与主对话页一致:主控原话 → AI真思考(折叠) → AI正文(含工具调用原文) → 最终回报。
        # 剩余轮次=1 时注入强制收尾提示（与主控 L2603-2610 同口径）
        # 【T-272】文案改为明确写出「剩余 N 轮」，原生/文本两套循环共用 _rounds_left_hint
        if total - round_no == 1:
            conv.append({"role": "user", "content": _rounds_left_hint(total, round_no)})
    else:
        # 第 total 轮仍然继续调用了工具（或原生响应为空），for 循环正常
        # 走完而没有 break：这不是闭环，是轮次耗尽。
        _exhausted = True
    if _exhausted:
        _exhaust_note = (
            f"【任务状态】未完成：开发工具调用轮次达到上限（{total} 轮），"
            "模型没有输出最终回报。请主控重新派发，或评估是否提高该槽位的回复上限。"
        )
        try:
            if interrupt_out is not None and not interrupt_out:
                interrupt_out.append(_exhaust_note)
        except Exception:
            pass
        try:
            if exhaust_info is not None:
                exhaust_info["exhausted"] = True
                exhaust_info["rounds"] = int(total)
                exhaust_info["last_output"] = str(_last_cur or "")[-1200:]
        except Exception:
            pass
        try:
            conv.append({"role": "assistant", "content": _exhaust_note})
            accumulated.append(_exhaust_note)
        except Exception:
            pass
        print(f"[Orchestrator] 工具调用轮次耗尽: slot={slot} task={task_id} max_rounds={total}，按未完成处理")
    if messages_out is not None:
        try:
            _captured = [dict(m) for m in conv[_new_start:]]
            _final_txt = (accumulated[-1] if accumulated else "").strip()
            if _final_txt:
                _last_ok = bool(
                    _captured
                    and _captured[-1].get("role") == "assistant"
                    and str(_captured[-1].get("content") or "") == _final_txt
                )
                if not _last_ok and not (
                    _captured
                    and _captured[-1].get("role") == "assistant"
                    and str(_captured[-1].get("content") or "") == str(cur or "")
                ):
                    _captured.append({"role": "assistant", "content": _final_txt})
            messages_out.extend(_captured)
        except Exception:
            pass
    return (accumulated[-1] if accumulated else "").strip()


def _slot_max_rounds(slot: int, default: int = 20) -> int:
    """读取「该模型自己的」max_reply_rounds（与主控 api_server 同源同口径,预设 20）"""
    try:
        from model_registry import get_slot_config
        cfg = get_slot_config(int(slot)) or {}
        return max(1, int(cfg.get("max_reply_rounds", default) or default))
    except Exception:
        return max(1, int(default))


def _execute_tool_sync(tool_name: str, params: Dict[str, Any], session_id: str) -> str:
    # 次级文件工具统一接入备份（内容寻址 + 影子 Git）
    if str(tool_name) in ("edit_file", "create_file", "delete_file", "rename_file", "write_file"):
        try:
            import backup_service as _bs
            import api_server as _api_bk
            _p = params or {}
            _raw = (_p.get("file_name") or _p.get("path") or _p.get("file")
                    or _p.get("old_path") or "")
            if _raw:
                _abs = _raw if os.path.isabs(str(_raw)) else _api_bk.get_real_physical_path(str(_raw))
                _bs.snapshot(_abs, source="secondary:" + str(tool_name))
                _root = (getattr(_api_bk, "CURRENT_PROJECT", {}) or {}).get("project_root") or _api_bk.REPOSITORY_PATH
                _bs.schedule_git_commit(_root, "[AI-GZT] secondary " + str(tool_name))
        except Exception:
            pass
    if str(tool_name) in ("schedule_task_create", "schedule_task_list", "schedule_task_cancel", "schedule_task_delete"):
        try:
            import schedule_tools as _st2
            _sp2 = dict(params or {})
            if str(tool_name) == "schedule_task_create":
                # 【T-275】记录创建时的项目与会话（次级链路兜底：取当前项目/传入会话）
                try:
                    import api_server as _api_sch
                    _cp2 = str((getattr(_api_sch, "CURRENT_PROJECT", {}) or {}).get("project_name") or "")
                    if _cp2:
                        _sp2.setdefault("project_name", _cp2)
                except Exception:
                    pass
                _sp2.setdefault("session_id", str(session_id or "default"))
            return _st2.dispatch(str(tool_name), _sp2)
        except Exception as _e:
            return f"❌ 定时任务工具失败: {_e}"
    if str(tool_name) in ("screenshot_full", "screenshot_window", "list_windows", "focus_window",
                          "mouse_click", "key_type", "hotkey", "clipboard_write", "clipboard_read", "ui_tree",
                          "clipboard_write_image", "clipboard_read_image", "uia_tree", "uia_action",
                          "screen_info", "wechat_search_contact"):
        try:
            import desktop_tools as _dt2
            return _dt2.dispatch(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ 桌面工具失败: {_e}"
    if str(tool_name) in ("web_fetch", "web_search"):
        try:
            import web_tools as _wt2
            return _wt2.dispatch(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ 网络工具失败: {_e}"
    if str(tool_name).startswith("recipe__"):
        try:
            import tool_recipes as _trc4
            return _trc4.execute(str(tool_name)[len("recipe__"):], params or {}, session_id)
        except Exception as _e:
            return f"❌ 配方执行失败: {_e}"
    if str(tool_name) in ("tool_recipe_create", "tool_recipe_list", "tool_recipe_test",
                          "tool_recipe_enable", "tool_recipe_get"):
        try:
            import tool_recipes as _trc5
            return _trc5.dispatch_admin(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ 配方管理失败: {_e}"
    if str(tool_name) in ("plugin_search", "plugin_install", "plugin_install_git", "plugin_set_enabled", "plugin_inspect", "plugin_audit"):
        try:
            import plugin_tools as _pt2
            return _pt2.dispatch(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ 插件能力工具失败: {_e}"
    if str(tool_name) in ("mcp_runtime_check", "mcp_install_preset", "mcp_test_server",
                          "mcp_enable", "mcp_config_get", "mcp_config_save",
                          "mcp_add_server", "mcp_remove_server"):
        try:
            import mcp_tools as _mt2
            return _mt2.dispatch(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ MCP 管理工具失败: {_e}"
    if str(tool_name).startswith("mcp__"):
        try:
            import mcp_client as _mc3
            return _mc3.call_tool(str(tool_name), params or {})
        except Exception as _e:
            return f"❌ MCP 调用失败: {_e}"
    """A1:次级工具执行器（同步阻塞,与主控 api_server /api/chat 工具分支同源同口径）

    覆盖:只读类（get_project_tree/read_file/rag_search/locate_symbol）+ 执行类（exec_cmd）
    + 后台任务（query_background_task/cancel_background_task）+ 修改类与插件（见后续批次）。
    公共函数走延迟 import api_server 复用与主控同源（get_real_physical_path/is_path_forbidden/
    add_operation_log/add_file_operation_log/truncate_tool_output/build_simple_tree 及
    command_runner/background_task_manager/rag_manager/ast_symbol_index 等单例）。
    环境差异适配:req.session_id → 入参 session_id;push_sse_message(req.session_id,..) →
    _api.push_sse_message(session_id,..);次级运行在后台线程（无事件循环）,不用 asyncio.create_task。
    """
    # ⚠️ 本函数支持的工具清单须与 api_server.py 主控分发保持一致，缺项会报「❌ 未识别的工具」
    import api_server as _api
    # 【2026-12-08】基础工具优先分发（与主控同源）
    try:
        import base_tools as _bt2
        _bt2_out = _bt2.dispatch(tool_name, params)
        if _bt2_out is not None:
            return _bt2_out
    except Exception as _bte2:
        print(f"⚠️ 基础工具分发异常（回退原链路）: {_bte2}")
    try:
        if tool_name == "get_project_tree":
            cp = _api.CURRENT_PROJECT
            if cp["project_root"]:
                root_path = cp["project_root"]
                root_name = cp["project_name"]
                root_tag = "current_project"
            else:
                root_path = _api.REPOSITORY_PATH
                root_name = "仓库根目录"
                root_tag = "repo_root"
            tree_children, path_map = _api.build_simple_tree(root_path, tag=root_tag)
            root_abs_path = os.path.normpath(root_path).replace("\\", "/")
            path_map[""] = {
                "abs_path": root_abs_path,
                "tag": root_tag,
                "is_dir": True
            }
            tree_data = {root_name: tree_children}
            return_data = {
                "tree": tree_data,
                "path_map": path_map,
                "tip": "💡 所有文件/文件夹的绝对路径已在path_map中给出，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径，路径已统一标准化为/分隔符"
            }
            exec_result = f"✅ 文件列表读取成功:{json.dumps(return_data, ensure_ascii=False, indent=2)}"
            _api.add_operation_log("文件操作", f"✅ 文件列表读取成功，共返回{len(path_map)}个路径条目")
            return _api.truncate_tool_output("get_project_tree", 1, exec_result)

        elif tool_name == "read_file":
            file_name = str(params.get("file_name", "") or "").strip()
            raw_start_line = params.get("start_line")
            raw_end_line = params.get("end_line")
            if isinstance(raw_start_line, str) and not raw_start_line.strip():
                raw_start_line = None
            if isinstance(raw_end_line, str) and not raw_end_line.strip():
                raw_end_line = None
            page_start, page_end = None, None
            if raw_start_line is not None or raw_end_line is not None:
                try:
                    is_start_wild = isinstance(raw_start_line, str) and raw_start_line.strip() == "*"
                    is_end_wild = isinstance(raw_end_line, str) and raw_end_line.strip() == "*"
                    if is_start_wild and is_end_wild:
                        page_start, page_end = None, None
                    else:
                        if raw_start_line is None or raw_end_line is None:
                            raise ValueError("必须同时提供start_line和end_line")
                        page_start = 1 if is_start_wild else int(raw_start_line)
                        page_end = 10 ** 12 if is_end_wild else int(raw_end_line)
                        if page_start < 1 or page_end < page_start:
                            raise ValueError("行号范围非法")
                except (TypeError, ValueError):
                    return "❌ 参数错误:read_file翻页参数非法，start_line/end_line必须同时为正整数且end_line>=start_line（行号从1开始）；需要完整读取文件时显式传start_line=*和end_line=*（可规避翻页参数被自动补全导致的超界错误），请修正参数后重试"
            target_file_path = _api.get_real_physical_path(file_name)
            if not target_file_path:
                return f"❌ 路径为空:{file_name}"
            forbidden, reason = _api.is_path_forbidden(target_file_path)
            if forbidden:
                _api.add_file_operation_log("read", file_name, "fail", reason)
                return f"⚠️ {reason}，禁止读取"
            if not os.path.exists(target_file_path):
                err_msg = f"❌ 文件不存在:{file_name}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径拼写错误/文件不存在），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                _api.add_operation_log("文件操作", f"❌ 读取文件失败:{file_name}，文件不存在")
                return err_msg
            if not os.path.isfile(target_file_path):
                err_msg = f"❌ 路径是文件夹不是文件:{file_name}（标准化后路径:{target_file_path}）\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（路径指向文件夹而非文件），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                _api.add_operation_log("文件操作", f"❌ 读取文件失败:{file_name}，路径是文件夹")
                return err_msg
            try:
                # A6 收口:图片读取统一走 media_reader（与 api_server 完全同源，杜绝两处实现与文案漂移）
                # 像素由登记表承载，由 orchestrator 消息组装处补插 user 多模态消息送达模型
                import media_reader as _mr
                _IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".ico", ".psd", ".tga", ".pcx", ".dds", ".qoi", ".icns"}
                file_ext = os.path.splitext(target_file_path)[1].lower()
                if file_ext in _IMG_EXTS:
                    try:
                        media_b64, media_meta = _mr.media_image_to_base64(target_file_path)
                    except Exception as e:
                        return f"❌ 图片读取失败:{file_name}（绝对路径:{target_file_path}）\n原因:{e}\n💡 heic/avif/svg/相机RAW 等格式 PIL 无法解码，请先转换为 PNG/JPG 后再读取。"
                    cp = _api.CURRENT_PROJECT
                    if cp["project_root"] and target_file_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                        log_msg = f"✅ 读取当前项目图片文件成功:{file_name}（绝对路径:{target_file_path}）"
                    else:
                        log_msg = f"✅ 读取图片文件成功:{file_name}（绝对路径:{target_file_path}）"
                    _mtip = f"📸 {media_meta.get('width')}x{media_meta.get('height')}｜格式 {media_meta.get('format')}｜原始 {media_meta.get('original_size_mb')}MB｜输出 {media_meta.get('final_size_mb')}MB"
                    if not media_b64:
                        # 第三级兜底:只返元信息文字，不登记像素
                        _api.add_operation_log("文件操作", log_msg)
                        return f"{log_msg}\n{_mtip}\n⚠️ {media_meta.get('degrade_reason')}"
                    _mr.register_media("image", target_file_path, media_b64, media_meta)
                    _api.add_operation_log("文件操作", log_msg)
                    return f"{log_msg}\n{_mtip}\n💡 图片像素已随本消息传入，可直接识别其中的文字、场景、物体与图表，无需再次读取。"
                elif file_ext in _mr.VIDEO_EXTENSIONS:
                    # 视频分支（阶段B）:ffprobe 探测 → 停滞段扫描 → 五道闸门智能抽帧 → 逐帧三级降级 → 登记像素
                    # 与主控 api_server 完全同源（同一 media_reader + 同一登记表），像素由上层补插逻辑送达模型
                    _vres = _mr.extract_video_frames(target_file_path, None, None)
                    # 阶段 2E:语音转写透出兜底（与 api_server 同一 render_asr_block，输出逐字一致）
                    # report 已内嵌转写文字时返回空串 → 绝不重复拼接
                    _asr_extra = _mr.render_asr_block(_vres)
                    _asr_line = (f"\n{_asr_extra}") if _asr_extra else ""
                    if _vres.get("ok"):
                        _vframes = _vres.get("frames") or []
                        _vstamps = [f.get("timestamp") for f in _vframes if isinstance(f, dict)]
                        log_msg = f"✅ 读取视频文件成功:{file_name}（绝对路径:{target_file_path}）"
                        _api.add_operation_log("文件操作", log_msg)
                        return (
                            f"{log_msg}\n{_vres.get('report') or _vres.get('message')}{_asr_line}\n"
                            f"💡 已抽取 {len(_vframes)} 帧（时间戳(s): {_vstamps}），帧像素已随本消息传入，可直接识别画面内容，无需再次读取。"
                        )
                    return f"⚠️ 视频读取暂不可用:{file_name}\n{_vres.get('message')}{_asr_line}"
                with open(target_file_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                if page_start is not None:
                    all_lines = content.split("\n")
                    total_lines = len(all_lines)
                    if page_start > total_lines:
                        _api.add_operation_log("文件操作", f"⚠️ 翻页超出文件末尾:{file_name}，共{total_lines}行")
                        return f"❌ 参数错误:start_line={page_start}超出文件总行数{total_lines}，请用1-{total_lines}范围内的行号重新读取"
                    seg_start = max(1, page_start)
                    seg_end = min(page_end, total_lines)
                    sliced = "\n".join(all_lines[seg_start - 1:seg_end])
                    cp = _api.CURRENT_PROJECT
                    if cp["project_root"] and target_file_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                        page_log_msg = f"✅ 读取当前项目文件成功:{file_name}（绝对路径:{target_file_path}）"
                    else:
                        page_log_msg = f"✅ 读取文件成功:{file_name}（绝对路径:{target_file_path}）"
                    step = seg_end - seg_start + 1
                    prev_tip = f"上一段start_line={max(1, seg_start - step)}&end_line={seg_start - 1}" if seg_start > 1 else "已是文件开头"
                    next_tip = f"下一段start_line={seg_end + 1}&end_line={min(total_lines, seg_end + step)}" if seg_end < total_lines else "已是文件末尾"
                    _api.add_operation_log("文件操作", page_log_msg + f"，翻页第{seg_start}-{seg_end}行/共{total_lines}行")
                    return (f"{page_log_msg}\n📄 文件共{total_lines}行，当前显示第{seg_start}-{seg_end}行\n"
                            f"📍 翻页提示:{prev_tip}；{next_tip}\n内容:\n{sliced}\n"
                            f"📢 以上为文件第{seg_start}-{seg_end}行片段，需要其他段落用start_line/end_line继续翻页；根据读取信息执行下一步指令（注意:修改指令代码缩进要和原文匹配）。")
                _total_lines = content.count("\n") + 1
                _len_hint = ("（内容较长，可用 start_line/end_line 分段读取，也可整读）"
                             if _total_lines > 300 else "")
                cp = _api.CURRENT_PROJECT
                if cp["project_root"] and target_file_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                    log_msg = f"✅ 读取当前项目文件成功:{file_name}（绝对路径:{target_file_path}）"
                    return_msg = f"✅ 读取当前项目文件成功:{file_name}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配） 。"
                else:
                    log_msg = f"✅ 读取文件成功:{file_name}（绝对路径:{target_file_path}）"
                    return_msg = f"✅ 读取文件成功:{file_name}（绝对路径:{target_file_path}）\n内容:\n{content}\n📄 文件共{_total_lines}行{_len_hint}\n📢 这是文件完整内容，根据用户需求后给予反馈信息:\n 1. 用户要求读取文件，给出文件结构化说明，无需进行下一步操作；\n 2. 执行一轮修复任务当中（如果本轮任务已经完成直接给出任务完成说明），根据读取信息给出修复说明，并执行下一个指令（注意:修改指令代码缩进要和原文匹配）。"
                _api.add_operation_log("文件操作", log_msg)
                return return_msg
            except Exception as e:
                err_msg = f"❌ 读取文件失败:{file_name}（绝对路径:{target_file_path}），错误:{str(e)}\n⚠️ 分析工具调用失败原因:\n1. 指令执行错误（文件权限不足/文件被占用），请向用户说明并执行一次重试；\n2. 工作台系统错误无法执行或者已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。"
                _api.add_operation_log("文件操作", f"❌ 读取文件失败:{file_name}，错误:{str(e)}", "error")
                return err_msg

        elif tool_name == "read_media":
            # 与主控 api_server.py 的 read_media 分支同源（A6 收口），纯读取、复用 is_path_forbidden
            # 像素由 media_reader 登记表承载，orchestrator 消息组装处 take_media() 负责补插多模态消息
            import media_reader as _mr
            _media_arg = str(params.get("path", "") or "").strip()
            if not _media_arg:
                return "❌ 参数错误:read_media 缺少必填参数 path（媒体文件路径，如 D:/xxx/a.png 或 D:/xxx/a.mp4）"
            # 宿主层可能为未传的可选参数注入空串，统一转字符串再 strip，避免被误判为"已传参"
            _raw_s = params.get("start", None)
            _raw_d = params.get("duration", None)
            _start_arg = (_raw_s if isinstance(_raw_s, str) else str(_raw_s or "")).strip() or None
            _dur_arg = (_raw_d if isinstance(_raw_d, str) else str(_raw_d or "")).strip() or None
            _media_path = _api.get_real_physical_path(_media_arg)
            if not _media_path:
                return f"❌ 路径为空:{_media_arg}"
            _forbid, _reason = _api.is_path_forbidden(_media_path, operation_type="read")
            if _forbid:
                _api.add_file_operation_log("read", _media_arg, "fail", _reason)
                return f"⚠️ {_reason}，禁止读取"
            if not os.path.exists(_media_path):
                return f"❌ 媒体文件不存在:{_media_arg}（标准化后路径:{_media_path}）\n⚠️ 请检查路径拼写是否正确，或文件是否已被移动，确认后重新调用。"
            if not os.path.isfile(_media_path):
                return f"❌ 路径是文件夹不是文件:{_media_arg}（标准化后路径:{_media_path}）"
            _media_ext = os.path.splitext(_media_path)[1].lower()
            _MEDIA_IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".ico", ".psd", ".tga", ".pcx", ".dds", ".qoi", ".icns"}
            try:
                if _media_ext in _MEDIA_IMG_EXTS:
                    # 图片分支:三级降级转码（像素级 → 质量级 → 兜底只返元信息）
                    try:
                        _mb64, _mmeta = _mr.media_image_to_base64(_media_path)
                    except Exception as e:
                        return f"❌ 图片读取失败:{_media_arg}（绝对路径:{_media_path}）\n原因:{e}\n💡 heic/avif/svg/相机RAW 等格式 PIL 无法解码，请先转换为 PNG/JPG 后再读取。"
                    _mtip = f"尺寸 {_mmeta.get('width')}x{_mmeta.get('height')}｜格式 {_mmeta.get('format')}｜原始 {_mmeta.get('original_size_mb')}MB｜输出 {_mmeta.get('final_size_mb')}MB"
                    if not _mb64:
                        # 第三级兜底:仅返回元信息文字，不登记像素（永不 OOM、永不爆 token）
                        _mlog = f"✅ 读取图片成功（已降级为元信息）:{_media_arg}\n📸 {_mtip}\n⚠️ {_mmeta.get('degrade_reason')}"
                    else:
                        _mr.register_media("image", _media_path, _mb64, _mmeta)
                        _mlog = f"✅ 读取图片文件成功:{_media_arg}（绝对路径:{_media_path}）\n📸 {_mtip}\n💡 图片像素已随本消息传入，可直接识别其中的文字、场景、物体与图表，无需再次读取。"
                    _api.add_operation_log("文件操作", _mlog)
                    return _mlog
                elif _media_ext in _mr.VIDEO_EXTENSIONS:
                    # 视频分支:透传 start / duration，支持区间读取（本次修复的第二个短板）
                    _vres = _mr.extract_video_frames(_media_path, _start_arg, _dur_arg)
                    # 阶段 2E:语音转写透出兜底（与 api_server / read_file 分支同一 render_asr_block）
                    _asr_extra = _mr.render_asr_block(_vres)
                    _asr_line = (f"\n{_asr_extra}") if _asr_extra else ""
                    if _vres.get("ok"):
                        _vframes = _vres.get("frames") or []
                        _vstamps = [f.get("timestamp") for f in _vframes if isinstance(f, dict)]
                        _mlog = (
                            f"✅ 读取视频文件成功:{_media_arg}（绝对路径:{_media_path}）\n"
                            f"{_vres.get('report') or _vres.get('message')}{_asr_line}\n"
                            f"💡 已抽取 {len(_vframes)} 帧（时间戳(s): {_vstamps}），帧像素已随本消息传入，可直接识别画面内容，无需再次读取。"
                        )
                    else:
                        _mlog = f"⚠️ 视频读取暂不可用:{_media_arg}\n{_vres.get('message')}{_asr_line}"
                    _api.add_operation_log("文件操作", _mlog)
                    return _mlog
                return (f"⚠️ read_media 不支持该类型:{_media_ext or '无扩展名'}（{_media_arg}）\n"
                        f"💡 支持图片（jpg/png/webp/gif/bmp 等）与视频（mp4/mov/mkv 等）；其他文件请改用 read_file 按文本读取。")
            except Exception as e:
                return f"❌ 媒体读取异常:{_media_arg}（绝对路径:{_media_path}），错误:{e}"
        elif tool_name == "rag_search":
            query = str(params.get("query", "") or "").strip()
            cp = _api.CURRENT_PROJECT
            current_project = cp["project_name"] if cp["project_name"] else None
            results = _api.rag_manager.search(query, project_name=current_project)
            exec_result = f"✅ 代码检索结果:\n"
            _api.add_operation_log("文件操作", f"✅ 代码检索结果:\n")
            for res in results:
                file_abs_path = _api.get_real_physical_path(res['file_name'])
                res['abs_path'] = file_abs_path
                exec_result += f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n"
                _api.add_operation_log("文件操作", f"📄 文件:{res['file_name']}（绝对路径:{file_abs_path}）\n```\n{res['content']}\n```\n")
            exec_result += "\n💡 检索结果已自动补全文件绝对路径，直接使用abs_path字段调用文件操作工具即可，无需自行拼接路径"
            return _api.truncate_tool_output("rag_search", 1, exec_result)

        elif tool_name == "locate_symbol":
            symbol = str(params.get("symbol", "") or "").strip()
            file_arg = str(params.get("file", "") or "").strip()
            with_content = params.get("with_content", True)
            if isinstance(with_content, str):
                with_content = with_content.strip().lower() not in ("false", "0", "no", "")
            locate_result = _api.ast_symbol_index.locate_symbol(symbol, file=file_arg or None, with_content=bool(with_content))
            if not locate_result.get("found"):
                exec_result = f"❌ 未定位到符号「{symbol}」:{locate_result.get('message', '')}"
                _api.add_operation_log("文件操作", exec_result, "error")
                return exec_result
            exec_result = f"✅ 符号定位结果（共 {locate_result['match_count']} 处，匹配方式:{locate_result.get('match_type')}）:\n"
            _api.add_operation_log("文件操作", f"✅ 符号定位结果:{symbol}\n")
            for m in locate_result["matches"]:
                header = (f"📄 符号:{m['qualified_name']}（类型:{m['type']}）\n"
                          f"   文件:{m['file']}（绝对路径:{m['abs_path']}）\n"
                          f"   行号:{m['start_line']}-{m['end_line']}\n"
                          f"   签名:{m['signature']}\n")
                exec_result += header
                _api.add_operation_log("文件操作", header)
                if m.get("content"):
                    exec_result += f"```\n{m['content']}\n```\n"
            exec_result += "\n💡 已补齐文件绝对路径与精确行号:可直接用 read_file（start_line/end_line）读取，或用 edit_file（signature 整行作锚点）精确修改"
            return _api.truncate_tool_output("locate_symbol", 1, exec_result)

        elif tool_name == "exec_cmd":
            cmd = str(params.get("cmd", "") or "").strip()
            exec_result = ""
            lower_cmd = cmd.lower()
            # 【2026-10-12 调整】按用户要求取消 & 命令拼接拦截，仅保留危险程序段首匹配保护。
            is_dangerous = _api._contains_dangerous_command(cmd)
            if is_dangerous:
                exec_result = "❌ 禁止执行危险命令，仅允许执行查询类命令"
                _api.add_operation_log("AI执行命令", exec_result, "error")
                return exec_result
            try:
                _exec_timeout = int(_api._get_tool_output_config().get("exec_cmd_timeout", 60))
            except Exception:
                _exec_timeout = 60
            try:
                _tmp_task_id = "tmp_%s_%06d" % (time.strftime("%Y%m%d%H%M%S"),
                                                 int.from_bytes(os.urandom(3), "big") % 1000000)
                _run_cmd = cmd
                if str(cmd).lower().startswith("ps:"):
                    if _api._contains_dangerous_command(str(cmd)[3:]):
                        return "❌ 禁止执行危险命令（ps: 通道）"
                    _run_cmd = _api._to_ps_command(cmd)
                _exec_cwd = (_api.CURRENT_PROJECT.get("project_root") or _api.REPOSITORY_PATH)
                _handle = _api.command_runner.start_command(_run_cmd, cwd=_exec_cwd, task_id=_tmp_task_id)
                _wait_r = _api.command_runner.wait_or_promote(_handle, _exec_timeout)
                if _wait_r.get("finished"):
                    _output = _api.command_runner.read_tail(_handle, lines=100000)
                    _rc = _wait_r.get("returncode")
                    if _rc == 0:
                        exec_result = f"✅ 命令执行成功:命令:{cmd} 标准输出:{_output} "
                        _api.add_operation_log("AI执行命令", f"执行命令成功:{cmd}")
                    else:
                        exec_result = (f"❌ 命令执行失败:命令:{cmd}，返回码:{_rc}\n"
                                      f"输出（标准输出与标准错误按控制台顺序合并）:{_output}\n"
                                      f"⚠️ 请根据返回码和错误信息分析失败原因、修正命令后重试，不要重复执行完全相同的失败命令")
                        _api.add_operation_log("AI执行命令", f"❌ 命令执行失败:{cmd}，返回码:{_rc}，错误:{_output[:200]}", "error")
                else:
                    _bg_enabled = True
                    try:
                        _bg_enabled = bool(_api.load_config().get("bg_task", {}).get("enabled", True))
                    except Exception:
                        _bg_enabled = True
                    _bg_tid = None
                    if _bg_enabled:
                        _bg_tid = _api.background_task_manager.background_task_manager.register_and_promote(
                            _handle, cmd, session_id)
                    if _bg_tid:
                        exec_result = _api.background_task_manager.background_task_manager.build_promote_text(
                            _bg_tid, cmd, _exec_timeout)
                        _api.add_operation_log("AI执行命令", f"🟢 命令已提升后台运行[{_bg_tid}]:{cmd}", "warning")
                    else:
                        _api.command_runner.terminate_tree(_handle)
                        exec_result = (f"⏱️ 命令执行超时（超过{_exec_timeout}秒未结束），系统已递归终止整棵进程树（taskkill /F /T，cmd及其子进程、孙进程一并结束）:{cmd}\n"
                                      f"终止前输出（最后200行）:{_wait_r.get('tail', '')}\n"
                                      f"建议:①缩小输出范围（加过滤条件/head/tail/Select-Object -First等）；"
                                      f"②改用read_file的start_line/end_line分页读取文件；"
                                      f"③确属长耗时命令，可在配置tool_output.exec_cmd_timeout调大超时秒数")
                        _api.add_operation_log("AI执行命令", f"⏱️ 命令执行超时（{_exec_timeout}秒）已递归终止进程树:{cmd}", "warning")
            except Exception as e:
                exec_result = f"❌ 命令执行失败:{str(e)}向用户说明执行指令后得到结构化信息"
                _api.add_operation_log("AI执行命令", f"❌ 命令执行失败:{str(e)}")
            return _api.truncate_tool_output("exec_cmd", 1, exec_result)

        elif tool_name == "query_background_task":
            _bg_tid = str(params.get("task_id", "") or "").strip()
            _snap = _api.background_task_manager.background_task_manager.query(_bg_tid, session_id)
            if not _snap:
                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}（请核对任务ID，或该任务已过保留期被清理）"
            else:
                _tail = _api.background_task_manager.background_task_manager.read_logs(_bg_tid, session_id, 200)
                exec_result = _api.background_task_manager.background_task_manager.build_query_text(_snap, _tail)
            return exec_result

        elif tool_name == "cancel_background_task":
            _bg_tid = str(params.get("task_id", "") or "").strip()
            _snap = _api.background_task_manager.background_task_manager.cancel(_bg_tid, session_id)
            if not _snap:
                exec_result = f"❌ 未找到属于当前会话的后台任务:{_bg_tid}，无法取消（请核对任务ID）"
            else:
                _tail = _api.background_task_manager.background_task_manager.read_logs(_bg_tid, session_id, 200)
                exec_result = _api.background_task_manager.background_task_manager.build_cancel_text(_snap, _tail)
                _api.add_operation_log("AI执行命令", f"🛑 用户手动终止后台任务[{_bg_tid}]")
            return exec_result

        elif tool_name == "write_file":
            file_name = str(params.get("file_name", "") or "").strip()
            content = params.get("content", "")
            write_path = _api.get_real_physical_path(file_name)
            forbidden, reason = _api.is_path_forbidden(write_path)
            if forbidden:
                _api.add_file_operation_log("write", file_name, "fail", reason)
                return f"⚠️ {reason}，禁止写入"
            try:
                import base_tools as _bt_wf2
                _bt_wf2.write_text_file(write_path, content, params.get("append", False))
                write_abs_path = _api.get_real_physical_path(write_path)
                _api.add_operation_log("文件操作", f"✅ 写入文件成功:{file_name}，绝对路径:{write_abs_path}")
                cp = _api.CURRENT_PROJECT
                if cp["project_root"] and write_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                    rel_file_name = os.path.relpath(write_path, cp["project_root"]).replace("\\", "/")
                    if rel_file_name not in cp["file_list"]:
                        cp["file_list"].append(rel_file_name)
                    try:
                        _api.project_manual_manager.update_manual_detail_table(cp["manual_path"])
                    except Exception:
                        pass
                    _api.update_current_project_file_list()
                try:
                    import rag_write_queue as _rq_o
                    _rq_o.enqueue(write_path)
                except Exception:
                    try:
                        try:

                            import rag_write_queue as _rq_x

                            _rq_x.enqueue(write_path)

                        except Exception:

                            _api.rag_manager.add_file(write_path)
                    except Exception:
                        pass
                try:
                    _api.broadcast_file_change()
                except Exception:
                    pass
                _res_w = f"✅ 写入文件成功:{file_name}（绝对路径:{write_abs_path}）"
                try:
                    import backup_service as _bs_w2
                    _bid_w = _bs_w2.latest_id(write_abs_path)
                    if _bid_w:
                        _res_w += f"\n🧷 修改前快照:{_bid_w}（统一备份 .ai_backup）"
                except Exception:
                    pass
                return _res_w
            except Exception as e:
                _api.add_operation_log("文件操作", f"❌ 写入文件失败:{str(e)}，路径:{write_path}", "error")
                return f"❌ 写入文件失败:{str(e)}，路径:{write_path}"

        elif tool_name == "create_file":
            path = str(params.get("path", "") or "").strip()
            raw_is_dir = params.get("is_dir", False)
            if isinstance(raw_is_dir, str):
                is_dir = raw_is_dir.strip().lower() == "true"
            else:
                is_dir = bool(raw_is_dir)
            content = params.get("gzt_newtext") or params.get("content", "")
            create_path = _api.get_real_physical_path(path)
            forbidden, reason = _api.is_path_forbidden(create_path)
            if forbidden:
                _api.add_file_operation_log("create", path, "fail", reason)
                return f"⚠️ {reason}，禁止创建"
            if os.path.exists(create_path):
                _api.add_file_operation_log("create", path, "fail", "路径已存在")
                return f"❌ 创建失败:路径【{path}】已存在（标准化后路径:{create_path}）"
            try:
                if is_dir:
                    os.makedirs(create_path, exist_ok=True)
                    create_abs_path = _api.get_real_physical_path(create_path)
                    _api.add_operation_log("文件操作", f"✅ 文件夹创建成功:{path}，绝对路径:{create_abs_path}")
                    exec_result = f"✅ 文件夹创建成功:{path}（绝对路径:{create_abs_path}）"
                else:
                    os.makedirs(os.path.dirname(create_path), exist_ok=True)
                    with open(create_path, "w", encoding="utf-8") as f:
                        f.write(content)
                    create_abs_path = _api.get_real_physical_path(create_path)
                    if content:
                        _api.add_operation_log("文件操作", f"✅ 文件创建+写入成功:{path}，绝对路径:{create_abs_path}")
                        exec_result = f"✅ 文件创建+写入成功:{path}（绝对路径:{create_abs_path}），共写入{len(content)}字符"
                    else:
                        _api.add_operation_log("文件操作", f"✅ 空文件创建成功:{path}，绝对路径:{create_abs_path}")
                        exec_result = f"✅ 空文件创建成功:{path}（绝对路径:{create_abs_path}）"
                cp = _api.CURRENT_PROJECT
                if cp["project_root"] and create_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                    try:
                        _api.project_manual_manager.update_manual_detail_table(cp["manual_path"])
                    except Exception:
                        pass
                    _api.update_current_project_file_list()
                try:
                    try:

                        import rag_write_queue as _rq_x

                        _rq_x.enqueue(create_path)

                    except Exception:

                        _api.rag_manager.add_file(create_path)
                except Exception:
                    pass
                try:
                    _api.broadcast_file_change()
                except Exception:
                    pass
                return exec_result
            except Exception as e:
                _api.add_operation_log("文件操作", f"❌ 创建失败:{str(e)}，路径:{create_path}", "error")
                return f"❌ 创建失败:{str(e)}，路径:{create_path}"

        elif tool_name == "delete_file":
            file_name = str(params.get("file_name", "") or "").strip()
            delete_path = _api.get_real_physical_path(file_name)
            forbidden, reason = _api.is_path_forbidden(delete_path)
            if forbidden:
                _api.add_file_operation_log("delete", file_name, "fail", reason)
                return f"⚠️ {reason}，禁止删除"
            if not os.path.exists(delete_path):
                _api.add_file_operation_log("delete", file_name, "fail", "路径不存在")
                return f"❌ 删除失败:路径【{file_name}】不存在（标准化后路径:{delete_path}）"
            try:
                if os.path.isdir(delete_path):
                    import shutil
                    shutil.rmtree(delete_path)
                else:
                    os.remove(delete_path)
                delete_abs_path = _api.get_real_physical_path(delete_path)
                _api.add_operation_log("文件操作", f"✅ 删除成功:{file_name}，绝对路径:{delete_abs_path}")
                cp = _api.CURRENT_PROJECT
                if cp["project_root"] and delete_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                    rel_file_name = os.path.relpath(delete_path, cp["project_root"]).replace("\\", "/")
                    if rel_file_name in cp["file_list"]:
                        cp["file_list"].remove(rel_file_name)
                    try:
                        _api.project_manual_manager.update_manual_detail_table(cp["manual_path"])
                    except Exception:
                        pass
                    _api.update_current_project_file_list()
                try:
                    _api.rag_manager.delete_file(delete_path)
                except Exception:
                    pass
                try:
                    _api.broadcast_file_change()
                except Exception:
                    pass
                return f"✅ 删除成功:{file_name}（绝对路径:{delete_abs_path}）"
            except Exception as e:
                _api.add_operation_log("文件操作", f"❌ 删除失败:{str(e)}，路径:{delete_path}", "error")
                return f"❌ 删除失败:{str(e)}，路径:{delete_path}"

        elif tool_name == "rename_file":
            old_path = str(params.get("old_path", "") or "").strip()
            new_name = str(params.get("new_name", "") or "").strip()
            old_abs_path = _api.get_real_physical_path(old_path)
            new_abs_path = os.path.join(os.path.dirname(old_abs_path), new_name).replace("\\", "/")
            if not os.path.exists(old_abs_path):
                _api.add_file_operation_log("rename", old_path, "fail", "原路径不存在")
                return f"❌ 重命名失败:原路径【{old_path}】不存在（标准化后路径:{old_abs_path}）"
            if os.path.exists(new_abs_path):
                _api.add_file_operation_log("rename", old_path, "fail", "目标路径已存在")
                return f"❌ 重命名失败:目标路径【{new_name}】已存在（标准化后路径:{new_abs_path}）"
            forbidden_old, reason_old = _api.is_path_forbidden(old_abs_path)
            if forbidden_old:
                _api.add_file_operation_log("rename", old_path, "fail", reason_old)
                return f"⚠️ {reason_old}，禁止重命名"
            forbidden_new, reason_new = _api.is_path_forbidden(new_abs_path)
            if forbidden_new:
                _api.add_file_operation_log("rename", old_path, "fail", reason_new)
                return f"⚠️ {reason_new}，目标路径禁止操作"
            try:
                os.rename(old_abs_path, new_abs_path)
                new_abs_path_std = _api.get_real_physical_path(new_abs_path)
                _api.add_operation_log("文件操作", f"✅ 重命名成功:{old_path} → {new_name}，新路径:{new_abs_path_std}")
                cp = _api.CURRENT_PROJECT
                if cp["project_root"] and old_abs_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                    rel_old_path = os.path.relpath(old_abs_path, cp["project_root"]).replace("\\", "/")
                    rel_new_path = os.path.relpath(new_abs_path, cp["project_root"]).replace("\\", "/")
                    if rel_old_path in cp["file_list"]:
                        cp["file_list"].remove(rel_old_path)
                    if rel_new_path not in cp["file_list"]:
                        cp["file_list"].append(rel_new_path)
                    try:
                        _api.project_manual_manager.update_manual_detail_table(cp["manual_path"])
                    except Exception:
                        pass
                    _api.update_current_project_file_list()
                try:
                    _api.rag_manager.delete_file(old_abs_path)
                except Exception:
                    pass
                try:
                    try:

                        import rag_write_queue as _rq_x

                        _rq_x.enqueue(new_abs_path)

                    except Exception:

                        _api.rag_manager.add_file(new_abs_path)
                except Exception:
                    pass
                try:
                    _api.broadcast_file_change()
                except Exception:
                    pass
                return f"✅ 重命名成功:{old_path} → {new_name}（新路径绝对路径:{new_abs_path_std}）"
            except Exception as e:
                _api.add_operation_log("文件操作", f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}", "error")
                return f"❌ 重命名失败:{str(e)}，原路径:{old_abs_path}，新路径:{new_abs_path}"

        elif tool_name == "edit_file":
            file_name = str(params.get("file_name", "") or "").strip()
            operation = str(params.get("operation", "") or "").strip()
            target_block = params.get("gzt_anchor") or params.get("target_block", "")
            content = params.get("gzt_newtext") or params.get("content", "")
            formatted_target_block = _api.safe_escape_restore(target_block)
            formatted_content = _api.safe_escape_restore(content)
            if not file_name or not operation:
                return "⚠️ 参数错误:file_name和operation为必填参数"
            allowed_operations = ["delete", "insert_before", "insert_after", "replace", "insert_start", "insert_end"]
            if operation not in allowed_operations:
                return f"⚠️ 不支持的操作类型:{operation}，可选值:{','.join(allowed_operations)}"
            if operation not in ["insert_start", "insert_end"] and not target_block:
                return "⚠️ 参数错误:delete/insert_before/insert_after/replace操作必须传入gzt_anchor参数"
            op_path = _api.get_real_physical_path(file_name)
            forbidden, reason = _api.is_path_forbidden(op_path)
            if forbidden:
                _api.add_file_operation_log(operation, file_name, "fail", reason)
                return f"⚠️ {reason}，禁止操作，请向用户说明"
            cp = _api.CURRENT_PROJECT
            if cp["project_root"] and op_path.startswith(os.path.normpath(cp["project_root"]).replace("\\", "/")):
                rel_file_name = os.path.relpath(op_path, cp["project_root"]).replace("\\", "/")
                if rel_file_name not in cp["file_list"] and os.path.exists(op_path):
                    cp["file_list"].append(rel_file_name)
                    _api.update_current_project_file_list()
            try:
                success, msg = _api.intelligent_file_editor.edit_file(
                    file_path=op_path,
                    operation=operation,
                    target_block=formatted_target_block,
                    content=formatted_content
                )
                if success:
                    if os.path.isabs(file_name):
                        op_abs_path = _api.get_real_physical_path(file_name)
                    else:
                        _base = cp["project_root"] if cp["project_root"] else _api.REPOSITORY_PATH
                        op_abs_path = _api.get_real_physical_path(os.path.relpath(op_path, _base))
                    _api.add_operation_log("文件操作", f"✅ {operation}操作成功:{file_name}，绝对路径:{op_abs_path}")
                    try:
                        try:

                            import rag_write_queue as _rq_x

                            _rq_x.enqueue(op_path)

                        except Exception:

                            _api.rag_manager.add_file(op_path)
                    except Exception:
                        pass
                    _api.update_current_project_file_list()
                    try:
                        _api.broadcast_file_change()
                    except Exception:
                        pass
                    _ret = (f"✅ {operation}操作成功:{file_name}\n{msg}\n"
                            f"📂 文件绝对路径:{op_abs_path}")
                    _df = _api._edit_diff_summary(op_abs_path)
                    return _ret + ("\n" + _df if _df else
                                   "\n确认改动:可调 verify_edit 对比（只回变更块），或按需回读。")
                else:
                    _api.add_operation_log("文件操作", f"❌ {operation}操作失败:{file_name}，错误:{msg}", "error")
                    return (f"❌ {operation}操作失败:{file_name}\n{msg}\n"
                            f"⚠️ 分析工具调用失败原因:\n"
                            f"1.指令执行错误（锚点错误，:符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性，锚点内容必须整行），请向用户说明并执行一次重试；\n"
                            f"2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。")
            except Exception as e:
                _api.add_operation_log("文件操作", f"❌ 编辑文件异常:{file_name}，错误:{str(e)}", "error")
                return (f"❌ 编辑文件异常:{str(e)}\n"
                        f"⚠️ 分析工具调用失败原因:\n"
                        f"1. 指令执行错误（锚点错误，:符号大小写错误导致匹配不上或者是锚点内容太少缺少唯一性锚点内容必须整行），请向用户说明并执行一次重试；\n"
                        f"2. 工作台系统错误无法执行，已经执行第二次重试，请停止任务执行并向用户说明，给出可能性分析。")

        else:
            # 判断是否是插件（未识别的工具名 -> 动态加载 plugin 目录下的插件）
            try:
                plugin_config = _api.tool_template_manager.get_plugin_config(tool_name)
            except Exception:
                plugin_config = None
            if plugin_config:
                try:
                    if not _api.tool_template_manager.is_enabled(tool_name):
                        return f"❌ 插件已禁用:{plugin_config.get('name', tool_name)}"
                except Exception:
                    pass
                if str(plugin_config.get("runtime") or "python").lower() in ("cli", "exe"):
                    # 【FIX-PLUGIN-LOG-002】cli/exe 分支补齐「插件执行」日志与 SSE（开始/成功/失败）
                    _pname_c2 = plugin_config.get('name', tool_name)
                    try:
                        _cstart2 = f"🔄 开始执行插件【{_pname_c2}({tool_name})】，参数:{json.dumps(params or {}, ensure_ascii=False)}"
                        _api.add_operation_log("插件执行", _cstart2)
                        try:
                            _api.push_sse_message(session_id, {
                                "type": "operation_log",
                                "oper_type": "插件执行",
                                "content": _cstart2,
                                "status": "running",
                                "timestamp": time.time()
                            })
                        except Exception:
                            pass
                    except Exception:
                        pass
                    try:
                        import plugin_runtime as _pr2
                        # 【FIX-PLUGIN-OKFLAG-001】用 (ok, text)，不按「❌」前缀猜成败
                        _cli2_ok, _cli2_out = _pr2.execute_cli_ex(tool_name, params or {})
                        try:
                            if not _cli2_ok:
                                _cfail2 = f"❌ 执行插件【{_pname_c2}】失败:{str(_cli2_out)[:500]}"
                                _api.add_operation_log("插件执行", _cfail2, "error")
                                try:
                                    _api.push_sse_message(session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": _cfail2,
                                        "status": "error",
                                        "timestamp": time.time()
                                    })
                                except Exception:
                                    pass
                            else:
                                _csuc2 = f"✅ 执行插件【{_pname_c2}】成功，返回结果:{str(_cli2_out)[:200]}"
                                _api.add_operation_log("插件执行", _csuc2)
                                try:
                                    _api.push_sse_message(session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": _csuc2,
                                        "status": "success",
                                        "timestamp": time.time()
                                    })
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        return _cli2_out
                    except Exception as _pre2:
                        try:
                            _cexc2 = f"❌ 执行插件【{_pname_c2}】异常:{_pre2}"
                            _api.add_operation_log("插件执行", _cexc2, "error")
                            try:
                                _api.push_sse_message(session_id, {
                                    "type": "operation_log",
                                    "oper_type": "插件执行",
                                    "content": _cexc2,
                                    "status": "error",
                                    "timestamp": time.time()
                                })
                            except Exception:
                                pass
                        except Exception:
                            pass
                        return f"❌ 插件执行失败: {_pre2}"
                if str(plugin_config.get("runtime") or "python").lower() in (
                        "native-python", "python", "python-venv", "python-venv-stdio"):
                    # 【FIX-PLUGIN-SUBPROC-001】次级链路同样改走子进程（原来同进程 import + run）
                    # 【FIX-PLUGIN-LOG-001】补回「插件执行」日志与 SSE（开始/成功/失败三类）
                    _pname_n = plugin_config.get('name', tool_name)
                    try:
                        _pstart_n = f"🔄 开始执行插件【{_pname_n}({tool_name})】，参数:{json.dumps(params or {}, ensure_ascii=False)}"
                        _api.add_operation_log("插件执行", _pstart_n)
                        try:
                            _api.push_sse_message(session_id, {
                                "type": "operation_log",
                                "oper_type": "插件执行",
                                "content": _pstart_n,
                                "status": "running",
                                "timestamp": time.time()
                            })
                        except Exception:
                            pass
                    except Exception:
                        pass
                    try:
                        # 【FIX-PLUGIN-OKFLAG-001】改用 (ok, text):不再靠「以 ❌ 开头」猜成败
                        import plugin_runtime as _prn2
                        _nat2_ok, _nat2 = _prn2.execute_native_ex(tool_name, params or {})
                        _nat2_str = str(_nat2)
                        try:
                            if not _nat2_ok:
                                _pfail_n = f"❌ 执行插件【{_pname_n}】失败:{_nat2_str[:500]}"
                                _api.add_operation_log("插件执行", _pfail_n, "error")
                                try:
                                    _api.push_sse_message(session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": _pfail_n,
                                        "status": "error",
                                        "timestamp": time.time()
                                    })
                                except Exception:
                                    pass
                            else:
                                _psuc_n = f"✅ 执行插件【{_pname_n}】成功，返回结果:{_nat2_str[:200]}{'...' if len(_nat2_str) > 200 else ''}"
                                _api.add_operation_log("插件执行", _psuc_n)
                                try:
                                    _api.push_sse_message(session_id, {
                                        "type": "operation_log",
                                        "oper_type": "插件执行",
                                        "content": _psuc_n,
                                        "status": "success",
                                        "timestamp": time.time()
                                    })
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        return _api.truncate_tool_output(
                            tool_name, 1,
                            (f"✅ 插件执行成功:{tool_name}\n{_nat2}" if _nat2_ok else
                             f"❌ 插件执行失败:{tool_name}\n{_nat2}"))
                    except Exception as _prn2e:
                        try:
                            _pexc_n = f"❌ 执行插件【{_pname_n}】异常:{_prn2e}"
                            _api.add_operation_log("插件执行", _pexc_n, "error")
                            try:
                                _api.push_sse_message(session_id, {
                                    "type": "operation_log",
                                    "oper_type": "插件执行",
                                    "content": _pexc_n,
                                    "status": "error",
                                    "timestamp": time.time()
                                })
                            except Exception:
                                pass
                        except Exception:
                            pass
                        return f"❌ 插件执行失败: {_prn2e}"
                try:
                    params_str = json.dumps(params, ensure_ascii=False)
                    start_log_content = f"🔄 开始执行插件【{plugin_config['name']}({tool_name})】，参数:{params_str}"
                    _api.add_operation_log("插件执行", start_log_content)
                    try:
                        _api.push_sse_message(session_id, {
                            "type": "operation_log",
                            "oper_type": "插件执行",
                            "content": start_log_content,
                            "status": "running",
                            "timestamp": time.time()
                        })
                    except Exception:
                        pass
                    plugin_path = os.path.join(_api.tool_template_manager.PLUGIN_DIR, tool_name, plugin_config["entry"])
                    if not os.path.exists(plugin_path):
                        fail_log_content = f"❌ 执行插件【{plugin_config['name']}】失败:插件入口文件不存在:{plugin_config['entry']}"
                        _api.add_operation_log("插件执行", fail_log_content, "error")
                        try:
                            _api.push_sse_message(session_id, {
                                "type": "operation_log",
                                "oper_type": "插件执行",
                                "content": fail_log_content,
                                "status": "error",
                                "timestamp": time.time()
                            })
                        except Exception:
                            pass
                        return f"❌ 插件入口文件不存在:{plugin_config['entry']}"
                    import importlib.util
                    import sys as _sys
                    plugin_module_name = f"plugin_{tool_name}"
                    if plugin_module_name in _sys.modules:
                        del _sys.modules[plugin_module_name]
                    spec = importlib.util.spec_from_file_location(plugin_module_name, plugin_path)
                    plugin_module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(plugin_module)
                    plugin_module.plugin_config = plugin_config["merged_config"]
                    exec_result = plugin_module.run(params)
                    result_str = str(exec_result)
                    success_log_content = f"✅ 执行插件【{plugin_config['name']}】成功，返回结果:{result_str[:200]}{'...' if len(result_str) > 200 else ''}"
                    _api.add_operation_log("插件执行", success_log_content)
                    try:
                        _api.push_sse_message(session_id, {
                            "type": "operation_log",
                            "oper_type": "插件执行",
                            "content": success_log_content,
                            "status": "success",
                            "timestamp": time.time()
                        })
                    except Exception:
                        pass
                    plugin_exec_result = f"✅ 插件执行成功:{tool_name}\n{exec_result}"
                    return _api.truncate_tool_output(tool_name, 1, plugin_exec_result)
                except Exception as e:
                    fail_log_content = f"❌ 执行插件【{plugin_config.get('name', tool_name)}】异常:{str(e)}"
                    _api.add_operation_log("插件执行", fail_log_content, "error")
                    try:
                        _api.push_sse_message(session_id, {
                            "type": "operation_log",
                            "oper_type": "插件执行",
                            "content": fail_log_content,
                            "status": "error",
                            "timestamp": time.time()
                        })
                    except Exception:
                        pass
                    return f"❌ 插件执行失败:{str(e)}"

        # ---- P4-DONE ----
        return f"❌ 未识别的工具:{tool_name}"
    except Exception as e:
        return f"❌ 工具执行异常:{str(e)[:300]}"


# ============================ 任务执行线程（含三条硬终止） ============================

_ABORT_FLAG: Dict[str, bool] = {}

def is_aborted(task_id: str) -> bool:
    return bool(_ABORT_FLAG.get(task_id))

def request_abort(task_id: str) -> Dict[str, Any]:
    """手动中止:置标志 + 走终态「已中止」"""
    meta = get_task(task_id)
    if not meta:
        return {"ok": False, "msg": "任务不存在"}
    if meta.get("state_name") in TERMINAL_STATES:
        return {"ok": False, "msg": f"任务已处于终态:{meta.get('state_name')}"}
    _ABORT_FLAG[task_id] = True
    finalize(task_id, "已中止", "用户手动中止")
    return {"ok": True, "task_id": task_id, "state": "已中止"}

def _run_task_impl(task_id: str, forced_slot: Optional[int] = None) -> None:
    """后台工作线程:派发 → 开发 → 审查 → 裁决,含三条硬终止

    forced_slot 非空时:直接按该槽位派发（甲-2 mention 定槽，跳过路由）；
    为空时:保持原逻辑（_route_by_main 主控自主分发）—— 旧链路零改动。
    """
    meta = get_task(task_id)
    if not meta:
        return
    limits = _limits()
    deadline = float(meta.get("deadline_at") or (time.time() + limits["task_timeout_sec"]))
    # 【2026-10-25 C-1 主修复】统一收尾兜底:任何终止路径都必须推一次带本任务 gen 的 report。
    #   不推 → pusher 收不到 hide → 窗口永久挂住（无角色/无槽位/超时/异常/手动中止五条路径必现）。
    #   幂等:_reported[0] 置位后不重复推（正常路径已推过 report → 不再重复）。
    #   slot 取法:优先 forced_slot（submit_by_mention 定槽，meta 落盘前就已知道），否则 0；
    #   0 也能形成 sec_0_{proj}，满足 pusher 的 startswith("sec_") 前缀判据（不校验 slot 数值）。
    _proj0 = str(meta.get("project_name", "") or "")
    _reported = [False]
    def _close_report(_slot, _proj, _reason) -> None:
        if _reported[0]:
            return
        _reported[0] = True
        _slot_i = int(_slot if _slot is not None else 0)
        _proj_s = str(_proj or "")
        # 【玲珑裁决③】早期终止路径 forced_slot 可能为 None → slot=0（无订阅者通道），
        #   必须打日志三要素（gen / slot / project），便于真机排查是否真走到兜底分支。
        print(f"[Orchestrator] 🧹 收尾兜底推送:gen={task_id} slot={_slot_i} "
              f"project={_proj_s} reason={_reason}", flush=True)
        try:
            push_secondary_event(meta.get("session_id", "default"), "report",
                                 str(_reason or "任务结束"),
                                 slot=_slot_i, project=_proj_s, gen=str(task_id))
        except Exception as _e_cr:
            print(f"[Orchestrator] 收尾事件推送失败（不影响终态落盘）: {_e_cr}")
    # 【2026-12-14】任务链路不再自动探针：配置完整即视为可用，真实调用失败再处理
    pool = build_role_pool(with_probe=False)
    if not pool:
        _close_report(forced_slot, meta.get("project_name", ""), "任务已驳回:无可用角色")
        finalize(task_id, "已驳回", "无可用角色:字段未填全或探针全部失败")
        return

    forced_in_pool = (forced_slot is not None and
                      any(int(it["slot"]) == int(forced_slot) for it in pool))
    forced_available = (forced_in_pool and
                        any(int(it["slot"]) == int(forced_slot) and it.get("available", True) for it in pool))
    if forced_in_pool:
        dev_slot = int(forced_slot)
        if forced_available:
            advance(task_id, STATE_DISPATCH_PENDING, f"主控已选定开发槽位 {dev_slot}", dev_slot=dev_slot)
        else:
            # 显式 @角色 指定槽位时以指定为准:探针失败降级为告警,不驳回
            advance(task_id, STATE_DISPATCH_PENDING,
                    f"主控已选定开发槽位 {dev_slot}（探针未通过,按显式指定继续）", dev_slot=dev_slot)
    else:
        dev_slot = _route_by_main(meta, pool, "开发任务执行", "开发")
        if dev_slot is None:
            _close_report(forced_slot, meta.get("project_name", ""), "任务已驳回:无法确定开发槽位")
            finalize(task_id, "已驳回", "无法确定开发槽位,已前置拦截（未派发）")
            return
        advance(task_id, STATE_DISPATCH_PENDING, f"主控已选定开发槽位 {dev_slot}", dev_slot=dev_slot)

    # 【阶段二 P1】派发即认领：记录负责人，防止同一任务被重复执行
    try:
        import base_tools as _bt_cl
        _role_name = ""
        for _rp in (build_role_pool() or []):
            if int(_rp.get("slot", 0) or 0) == int(dev_slot):
                _role_name = str(_rp.get("persona_name") or "")
                break
        _bt_cl.task_claim(task_id, _role_name or f"slot{dev_slot}")
    except Exception as _cl_e:
        print(f"[Orchestrator] 任务认领失败（不影响派发）: {str(_cl_e)[:120]}")

    while True:
        if is_aborted(task_id):
            _close_report(dev_slot, _proj0, "任务已中止:用户手动中止")
            return
        # 任务没有截止时间：只有用户确认归档才算结束

        # ---- 1 开发中 ----
        advance(task_id, STATE_DEV_RUNNING, f"派发开发（槽位 {dev_slot}）")
        # 【2026-12-04】系统级回报要求:不占提示词字数，但保证每个角色都被明确要求结尾写 @主控。
        #   根因:实测 4 个任务干完活却漏写 @玲珑，被中断判定误伤（验收 3/3 仍标已中止）。
        dev_prompt = _build_dev_prompt(meta) + _REPORT_FOOTER
        # 项目名（物理隔离依据）+ 主控人设名（前缀用），取值失败一律回退，不影响派发
        _proj = str(meta.get("project_name", "") or "")
        _mp = "玲珑"
        try:
            _ms = _main_slot(pool)
            for _it in (pool or []):
                if int(_it.get("slot", 0) or 0) == int(_ms or 0):
                    _p = str(_it.get("persona_name", "") or "").strip()
                    if _p:
                        _mp = _p
                    break
        except Exception:
            pass
        dev_messages = _build_secondary_messages(dev_slot, _proj, dev_prompt)
        # 次级账本与主控 msg_ledger 同构：落盘真实 user/assistant/工具结果消息序列。
        # messages_out 由 _call_model_with_tools 按本次任务新增消息填充；
        # history_out 仅保留给旧格式回退使用。
        _history_parts: List[str] = []
        # 🔴【2026-10-24 中断检测】收集「次级模型任务中断」原因串（无工具且无@主控）。
        #   非空 → 收尾标记「已中止」，且不重复推送报警（_on_secondary_interrupt 已推送）。
        #   不传（旧调用）路径不受影响:默认 None，中断仍会被检测处置，只是不向外回报。
        _interrupts: List[str] = []
        # 记录本次任务真实新增的消息序列（与 msg_ledger 主控口径一致）
        _history_msgs: List[dict] = []
        # 【B3】验收 + 任务内自愈:验收失败带证据重试（最多 2 次），不惊动主控
        _verify_res: Dict[str, Any] = {}
        _max_rework = 2
        _attempt = 0
        # 【T-272】轮次耗尽信息回传（是否耗尽 / 上限轮数 / 最后一段真实输出）
        _exhaust_info: Dict[str, Any] = {}
        _dev_max_rounds = _slot_max_rounds(dev_slot)
        while True:
            try:
                dev_report = _call_model_with_tools(dev_slot, dev_messages, meta.get("session_id", "default"),
                                                    max_rounds=_dev_max_rounds,
                                                    task_id=task_id, kind="dev",
                                                    history_out=_history_parts,
                                                    messages_out=_history_msgs,
                                                    # 【方案C·串台修复】透传项目名 → 内部 5 处推送通道键带项目维度
                                                    project=_proj,
                                                    # 🔴【2026-10-24】中断原因回传（空列表 = 未中断）
                                                    interrupt_out=_interrupts,
                                                    # 【T-272】轮次耗尽信息回传
                                                    exhaust_info=_exhaust_info)
            except Exception as e:
                _close_report(dev_slot, _proj, f"开发调用失败:{str(e)[:150]}")
                finalize(task_id, "已中止", f"开发调用失败:{str(e)[:150]}")
                return

            # 双重保险：任何路径返回空正文都不得被当成“已闭环”。
            if not str(dev_report or "").strip() and not _interrupts:
                _interrupts.append("开发未返回最终回报（空正文）")

            _verify_res = _run_verify_for_task(meta, task_id)
            if not _verify_res or not _verify_res.get("failed"):
                break
            if _attempt >= _max_rework:
                print(f"[Orchestrator] 任务 #{task_id} 验收仍有 {_verify_res.get('failed')} 项未过，"
                      f"已达重试上限 {_max_rework}，交主控决策")
                try:
                    advance(task_id, STATE_DEV_RUNNING,
                            f"验收未过（{_verify_res.get('failed')} 项），已重试 {_attempt} 次",
                            rework=_attempt)
                except Exception:
                    pass
                break

            _attempt += 1
            try:
                advance(task_id, STATE_DEV_RUNNING,
                        f"验收未过，自动重试 {_attempt}/{_max_rework}",
                        rework=_attempt)
            except Exception:
                pass
            print(f"[Orchestrator] 任务 #{task_id} 验收未过（{_verify_res.get('failed')} 项），"
                  f"自动重试 {_attempt}/{_max_rework}")
            try:
                dev_messages = _build_secondary_messages(
                    dev_slot, _proj, verifier.retry_prompt(_verify_res, dev_prompt) + _REPORT_FOOTER)
            except Exception as _rpe:
                print(f"[Orchestrator] 重试提示构造失败，停止重试: {_rpe}")
                break

        # 回报附注:验收结果随报告一起推给主控/写入沉淀（落盘历史仍用原文，避免污染记忆）
        _report_out = str(dev_report or "")
        if _verify_res and _verify_res.get("total"):
            try:
                _report_out = _report_out + "\n\n" + verifier.format_result(_verify_res)
            except Exception:
                pass
        # 【2026-12-06 门禁2】排查卡结论"可行"→ 提醒主控补派实现卡
        try:
            import dispatch_gate as _dg2
            if str((card or {}).get("type") or "") == "排查" and _dg2.report_suggests_impl(_report_out):
                _rem = _dg2.impl_reminder(task_id, (card or {}).get("goal"))
                try:
                    if _MAIN_INJECTOR:
                        _MAIN_INJECTOR(_rem, "系统")
                    print(f"[Gate] 排查可行，已提醒主控补派实现:{task_id}")
                except Exception:
                    pass
        except Exception as _g2e:
            print(f"[Gate] 排查提醒异常（忽略）: {_g2e}")

        # 一次性落盘 1 条（1 轮）:结构/字段/时间戳/条目粒度 与主模型逐字同构。
        # 累积片段优先用 history_out（每轮 AI 正文 + "工具执行结果:…" 段）,
        # 若模型端未产生任何中间轮（_history_parts 为空）则回退到最后一轮原文 dev_report,
        # 保证 content 里的"回答:"段永不为空。
        # 【修复·根因】逐片段净化再拼接（原「先 join 再整体净化」会把尾部内容吞掉）:
        #   _history_parts 每项语义独立（每轮 AI 正文 / 每轮「工具执行结果:…」段），
        #   而 _purify_secondary_text 的 ⑤⑥⑦⑧⑨ 条正则均以 (?=…|\Z) 收尾 ——
        #   若先 "\n".join 再整体净化，最后一段工具结果的 \Z 会一路吃到字符串末尾，
        #   把它之后的所有 AI 正文（含最终总结 dev_report）整体替换成一行摘要，
        #   导致次级记忆落盘只剩第一次交互（本次线上缺陷的根因）。
        #   逐段净化后，每段 \Z 只作用于本段尾部，AI 正文与工具结果互不侵蚀。
        # 【需求1·落盘前净化】与主模型 api_server.py L2955-2996 逐字同构:
        #   只作用于「本次落盘的 content」——剥离工具调用原文块 + 长内容(读文件/编辑/RAG/命令)压成摘要;
        #   当轮流式(ai_output_stream / ai_reasoning)不经过本函数 → 前端实时显示原样不受影响。
        #   当轮不剥离、只落盘剥离 → 完全符合用户口径。
        # 与主控一致：落盘真实消息序列，而不是把多轮 AI/工具结果拼成一条“回答”。
        # 只有这样，下一位开发模型看到的历史才是 user/assistant/工具结果消息流，
        # 不会再把历史中的工具调用骨架当作可模仿的回答格式。
        if _history_msgs:
            try:
                _prev_msgs = _load_secondary_history(dev_slot, _proj)
                _prev_digest = _load_secondary_digest(dev_slot, _proj)
                _save_secondary_state(dev_slot, _proj, list(_prev_msgs) + list(_history_msgs), _prev_digest)
            except Exception as _hist_e:
                print(f"[Orchestrator] 次级真实消息历史保存失败，回退旧格式: {_hist_e}")
                _answer_text = "\n".join([_purify_secondary_text(_p) for _p in _history_parts if _p]) or _purify_secondary_text(str(dev_report or ""))
                _append_secondary_msg(dev_slot, _proj, f"用户问:主控输出（{_mp}）:{dev_prompt}\n回答:{_answer_text}")
            else:
                # 与旧落盘路径保持一致：真实消息落盘后必须立即检查 token 压缩，
                # 否则新链路会绕过 _run_sub_compaction，历史会无限增长。
                try:
                    _win_c, _ratio_c, _retain_c, _sum_cap_c = _secondary_compaction_params(dev_slot)
                    _run_sub_compaction(dev_slot, _proj, _win_c, _ratio_c, _retain_c, _sum_cap_c)
                except Exception as _ce:
                    print(f"[Orchestrator] 次级消息落盘后压缩检查失败（保留原账本）: {_ce}")
        else:
            _answer_text = "\n".join([_purify_secondary_text(_p) for _p in _history_parts if _p]) or _purify_secondary_text(str(dev_report or ""))
            _append_secondary_msg(dev_slot, _proj, f"用户问:主控输出（{_mp}）:{dev_prompt}\n回答:{_answer_text}")
        push_secondary_summary(meta.get("session_id", "default"),
                               f"#{task_id} 开发回报完成:{str(dev_report)[:120]}")
        # 开发回报原样推给开发自己的窗口（不加 [开发回报|任务 #x] 包装）
        # 【方案C·串台修复】透传 _proj → 通道键 sec_{dev_slot}_{项目}，项目A 与 项目B 物理隔离
        # 【2026-10-25 派单代次 + 中断标记】gen=task_id 让 pusher 判定该 report 是否属于当前活跃代次；
        #   terminal 仅为信息标记（interrupted=次级模型任务中断），按玲珑裁决 A **不参与 hide 判定** ——
        #   ① 中断后已重派:活跃代次已是新 task_id → 本条代次不匹配 → 不 hide（新窗口保住）；
        #   ② 中断后未重派:活跃代次仍是本 task_id → 代次匹配 → 正常 hide（窗口不挂住）。
        #   判据用 bool(_interrupts)（本作用域上文已定义），不改动下方 2593 行 _interrupted 的既有语义。
        push_secondary_event(meta.get("session_id", "default"), "report",
                             _report_out, slot=dev_slot, project=_proj,
                             gen=str(task_id),
                             terminal=("interrupted" if bool(_interrupts) else ""))
        # 正常路径已推 report → 置位幂等标记，避免后续兜底重复推一条
        _reported[0] = True
        # 【修复·根因级】sender 不再硬编码 "开发":按真实派发的开发槽位 dev_slot，
        # 从角色池 pool 里取该槽位的 persona_name（人设名）动态传入，
        # 让主对话页 PageO0x2f.vue 显示「来自<真实角色名>的消息」，
        # 而不是不论派给谁都恒为「来自开发的消息」。
        # · 字段名与 build_role_pool() 出参严格一致（slot / display_name / persona_name / available），
        #   取法复用项目内既有写法 _it.get("persona_name")，不新造字段、不硬编码。
        # · 兜底:槽位不在池中 / persona_name 为空 / 取值异常 → 回退 "开发"，
        #   保证 sender 永不为空 —— 前端 m.role || '次级' 不会退化成"来自次级的消息"。
        # · 只读遍历 pool，不修改任何状态，异常全部吞掉，绝不影响主流程闭环。
        _dev_sender = "开发"
        try:
            for _it in (pool or []):
                if int(_it.get("slot", 0) or 0) == int(dev_slot):
                    _pn = str(_it.get("persona_name", "") or "").strip()
                    if _pn:
                        _dev_sender = _pn
                    break
        except Exception:
            _dev_sender = "开发"
        # 【2026-10-13 根因修复·取消静默闭环】
        # 按用户口径:代码不得替模型判「任务已闭环」——闭环只能由模型自己给出总结（无工具调用）体现。
        #   若 dev_report 里仍残留未闭合工具块开始标记，说明模型输出被截断、且重发至轮次上限
        #   仍未能自愈 → 属「异常中止」而非「已完成」:
        #   ① 强制把异常回报推给主控（报文加 @主控 前缀绕过门控），让主控能感知并决策重派;
        #   ② 任务状态标「已中止」，不再伪标「已闭环」，让排查能一眼区分真完成/假完成。
        # 正常路径（模型给出总结、无残留标记）保持原样:@主控 门控 → 唤醒主控 → 已闭环。
        # 🔴【2026-10-24 新增·中断态接入】_interrupts 非空 = 本轮已判定「次级模型任务中断」
        #   （无工具调用 且 无 @主控）。与「输出截断」区分:两者都属异常中止，但中断已由
        #   _on_secondary_interrupt 在检测点完成「次级窗口气泡 + @主控 报警」双推送，
        #   此处**不得重复推送**，否则主控会收到两份报警（噪音）。
        _interrupted = bool(_interrupts)
        # 【T-272】轮次耗尽 = 未完成（模型没给最终回报），即使验收 0 败也不得被 _verified_ok 静默掉
        _exhausted_hit = bool((_exhaust_info or {}).get("exhausted"))
        # 【2026-12-04 修正】有客观验收且全部通过 → 不按「中断」处理:
        #   根因:中断判定是「末轮无工具且无 @主控」，但模型常常干完活只是漏写 @玲珑，
        #   实测 T-3156 验收 3/3 全过却仍被判「已中止」，属误判。
        #   原则:验收器已证明事实成立时，代码不该再据"少写一句话"推翻结论。
        _verified_ok = bool(
            _verify_res and _verify_res.get("total")
            and _verify_res.get("failed", 0) == 0
            and _verify_res.get("passed", 0) > 0
        )
        if _interrupted and _verified_ok and not _exhausted_hit:
            print(f"[Orchestrator] 任务 #{task_id} 被判中断，但验收 "
                  f"{_verify_res.get('passed')}/{_verify_res.get('total')} 全过 → 按已完成处理")
            try:
                _set_task_fields(task_id, interrupt_overridden=True)
            except Exception:
                pass
            _interrupted = False
            _interrupts.clear()  # 报警此时已发出、撤不回；这里只保证终态与真实产出一致
        _abnormal = bool(_TC_OPEN in str(dev_report or "")) or _interrupted
        if _interrupted:
            # 【2026-12-08】重试耗尽仍中断 → 这里才通知主控（唯一一次）
            print(f"[Orchestrator] 任务 #{task_id} 重试后仍中断:{_interrupts[0]}")
            try:
                # 【2026-12-09】中止回报附带最后一段输出:
                #   模型可能已经写出了完整工具块（只是格式不对/正文为空），
                #   主控需要看到这段内容才能判断是重派、接手还是让开发改用别的路径。
                _last_tail = str(dev_report or "").strip()
                if len(_last_tail) > 900:
                    _last_tail = "…" + _last_tail[-900:]
                if _exhausted_hit:
                    # 【T-272】轮次耗尽（未完成）:即使验收 0 败也必须通知主控，不能被 _verified_ok 静默掉
                    _exh_out = str((_exhaust_info or {}).get("last_output") or "").strip()
                    if len(_exh_out) > 900:
                        _exh_out = "…" + _exh_out[-900:]
                    _exh_rounds = int((_exhaust_info or {}).get("rounds") or _dev_max_rounds)
                    _warn2 = ("@主控 " + f"⚠️【任务未完成·工具轮次耗尽】#{task_id}\n"
                              f"类型:次级模型工具调用轮次达到上限（{_exh_rounds} 轮），模型没有输出最终回报\n"
                              f"是否已提交/闭环:{_exhaust_closure_note(task_id, dev_report)}\n"
                              f"最后一段输出:\n{_exh_out or _last_tail or '（空）'}\n"
                              f"请主控重新派发（或评估提高该槽位的 max_reply_rounds）。")
                else:
                    _warn2 = ("@主控 " + f"⚠️【任务已中止】#{task_id}\n"
                              f"类型:次级模型任务中断（已自动重试仍失败）\n"
                              f"原因:{_interrupts[0]}\n"
                              f"最后一段输出:\n{_last_tail or '（空）'}\n"
                              f"请主控决定是否重新派发。")
                push_secondary_to_main(meta.get("session_id", "default"), _dev_sender, _warn2,
                                       task_id, slot=dev_slot)
            except Exception as _we:
                print(f"[Orchestrator] 中止回报失败(忽略): {str(_we)[:120]}")
        elif _abnormal:
            _warn = ("@主控 " + f"⚠️【任务异常中止】#{task_id}\n"
                     f"任务因「模型输出被截断（工具调用块不完整）」未能完成，请重新派发。\n"
                     f"已输出内容（截断处）:\n{str(dev_report or '')[:800]}")
            push_secondary_to_main(meta.get("session_id", "default"), _dev_sender, _warn, task_id,
                                   slot=dev_slot)
        else:
            # 仅当开发输出里出现 @主控/@玲珑 时，才把该段原样送到主对话窗口通知主模型（不自动唤醒、不自动回复）
            # 【B1 快车道】排查/小改没有后续审查与文档环节，回报必须自动回主控，
            #   否则任务停在次级窗口、用户不得不再发一句"怎么样了"，等于凭空多一轮。
            _fast_lane = bool(meta.get("fast_lane"))
            push_secondary_to_main(meta.get("session_id", "default"), _dev_sender, _report_out, task_id,
                                   slot=dev_slot)
            if _fast_lane:
                # 快车道:沉淀直接入箱，不派文档岗（文档岗按批消费 项目根/沉淀箱.jsonl）
                append_digest(task_id, _report_out, _proj,
                              session_id=meta.get("session_id", "default"))

        # ---- 2 派发结束:自动流水线已按用户口径移除（不再转审查/不再主控决策/不再自动续派/不再主控裁决/不再回炉） ----
        # 开发回报已通过 push_secondary_event(slot=dev_slot) 推到开发自己的窗口,本任务到此结束
        # 🔴【2026-10-24 终态保护】中断与截断都标「已中止」，绝不伪标「已闭环」:
        #   - 中断:无工具且无@主控 → 无循环条件、无任务提交，代码不得替模型判闭环；
        #   - 截断:工具块不完整 → 模型输出被截，重发至轮次上限仍未自愈。
        #   注:advance() 无终态保护（meta["state"] 无条件覆盖），故「已中止」只能在此处标，
        #   不能在 _on_secondary_interrupt 里标（否则会被本函数的 finalize 覆盖 → 报警白报）。
        if _interrupted:
            finalize(task_id, "已中止",
                     (f"工具轮次耗尽(未完成):#{task_id}" if _exhausted_hit
                      else f"次级模型任务中断(无工具且无@主控):#{task_id}"))
        elif _abnormal:
            finalize(task_id, "已中止", f"模型输出截断(未完成):#{task_id}")
        else:
            # 【2026-12-05】验收失败要留痕:终态仍是「已闭环」（不改变数值语义），
            #   但 note 与 meta 明确写出"N 项未过"，避免"验收失败看起来像成功"。
            _vf = int((_verify_res or {}).get("failed", 0) or 0)
            _note = f"开发回报完成:#{task_id}" + (f"（验收未过 {_vf} 项）" if _vf else "")
            finalize(task_id, "已闭环", _note)
            if _vf:
                try:
                    _set_task_fields(task_id, verify_ok=False)
                except Exception:
                    pass
        return

# ============================ 任务执行入口（B0 度量包装） ============================

def running_tasks() -> List[Dict[str, Any]]:
    """正在执行的任务快照（供主控上下文注入:哪些角色在忙）。"""
    out: List[Dict[str, Any]] = []
    try:
        with _RUNNING_LOCK:
            ids = list(_RUNNING_TASKS)
    except Exception:
        return out
    for tid in ids:
        try:
            m = get_task(tid) or {}
            slot = m.get("dev_slot")
            persona = ""
            if slot:
                try:
                    from model_registry import get_slot_config
                    persona = str((get_slot_config(int(slot)) or {}).get("persona_name") or "")
                except Exception:
                    persona = ""
            started = float(m.get("metrics_started_at") or m.get("created_at") or 0)
            out.append({
                "task_id": str(tid),
                "slot": slot,
                "persona": persona,
                "project": str(m.get("project_name") or ""),
                "type": str(m.get("type") or ""),
                "elapsed_sec": int(max(0, time.time() - started)) if started else 0,
                "queued": False,
            })
        except Exception:
            continue
    # 排队中的任务也一并列出（供主控上下文显示"排队中"）
    try:
        with _SLOT_LOCK:
            _q_snapshot = [(s, list(q)) for s, q in _SLOT_QUEUES.items() if q]
    except Exception:
        _q_snapshot = []
    for _s, _q in _q_snapshot:
        for _i, _tid in enumerate(_q, 1):
            try:
                m = get_task(_tid) or {}
                persona = ""
                try:
                    from model_registry import get_slot_config
                    persona = str((get_slot_config(int(_s)) or {}).get("persona_name") or "")
                except Exception:
                    persona = ""
                out.append({
                    "task_id": str(_tid), "slot": _s, "persona": persona,
                    "project": str(m.get("project_name") or ""),
                    "type": str(m.get("type") or ""),
                    "elapsed_sec": 0, "queued": True, "position": _i,
                })
            except Exception:
                continue
    return out


def _run_task(task_id: str, forced_slot: Optional[int] = None, project_name: str = "") -> None:
    """执行入口:转调 _run_task_impl，并在 finally 里落一行度量。

    - 度量失败绝不影响任务本身（finally 内独立 try）；
    - 线程目标仍指向本函数，调用方无需改动；
    - project_name（T-273,可选）:任务所属项目 → 本线程内任务目录解析锁定到该项目目录
      （sessions/tasks/<项目>/<任务号>），跨项目同号任务不串目录。
    """
    _t0 = time.time()
    _prev_tdir = getattr(_TASK_DIR_TLS, "dir", "")
    try:
        _TASK_DIR_TLS.dir = _resolve_task_dir(task_id, project_name)
    except Exception:
        _TASK_DIR_TLS.dir = _prev_tdir
    try:
        with _RUNNING_LOCK:
            _RUNNING_TASKS.add(str(task_id))
    except Exception:
        pass
    try:
        _run_task_impl(task_id, forced_slot)
    finally:
        try:
            with _RUNNING_LOCK:
                _RUNNING_TASKS.discard(str(task_id))
        except Exception:
            pass
        if orch_metrics is not None:
            try:
                _m = get_task(task_id) or {}
                orch_metrics.record(
                    task_id,
                    type=_m.get("type", ""),
                    lane=_m.get("lane", ""),
                    fast_lane=bool(_m.get("fast_lane", False)),
                    has_card=bool(_m.get("card")),
                    status=str(_m.get("state_name", "") or ""),
                    rework=int(_m.get("rework", 0) or 0),
                    confirms=int(_m.get("confirms", 0) or 0),
                    main_turns=int(_m.get("main_turns", 0) or 0),
                    verify_total=int(_m.get("verify_total", 0) or 0),
                    verify_passed=int(_m.get("verify_passed", 0) or 0),
                    verify_failed=int(_m.get("verify_failed", 0) or 0),
                    verify_skipped=int(_m.get("verify_skipped", 0) or 0),
                    interrupt_overridden=bool(_m.get("interrupt_overridden", False)),
                    payload_len=int(_m.get("payload_len", 0) or 0),
                    wall_ms=int((time.time() - _t0) * 1000),
                )
            except Exception as _me:
                print(f"[Orchestrator] 度量记录失败（不影响任务）: {_me}")
        # 【2026-12-07】任务结束冲刷 RAG 写队列（后台线程执行）
        try:
            import rag_write_queue as _rq2
            _rq2.flush()
        except Exception:
            pass
        # 【2026-12-06】卡片链标记完成
        try:
            import card_chain as _cc2
            _cc2.mark_done(task_id)
        except Exception as _cce2:
            print(f"[Orchestrator] 卡片链标记失败（不影响任务）: {_cce2}")
        # 【2026-12-04 A 方案】释放槽位并拉起排队任务（可能同时腾出多个槽位）
        try:
            _mm = get_task(task_id) or {}
            _rel_slot = _mm.get("dev_slot")
            _launches = _release_slot(int(_rel_slot) if _rel_slot else None, task_id)
            for _nid, _ns in _launches:
                _launch_queued(_nid, _ns)
        except Exception as _re:
            print(f"[Orchestrator] 槽位释放/出队失败（不影响已完成任务）: {_re}")
        try:
            _TASK_DIR_TLS.dir = _prev_tdir
        except Exception:
            pass


# ============================ 超时守护（硬终止②,兜住线程外挂） ============================

def tick_timeout() -> List[str]:
    """扫描非终态任务,超过 deadline 的强制「超时中止」;返回被中止的 task_id 列表"""
    _ensure_dirs()
    killed: List[str] = []
    if not os.path.isdir(TASKS_DIR):
        return killed
    now = time.time()
    for name, _tdir in _iter_task_dirs():
        meta = SessionWriter.read(os.path.join(_tdir, "meta.json"), default=None)
        if not isinstance(meta, dict):
            continue
        if meta.get("state_name") in TERMINAL_STATES:
            continue
        # 【2026-12-04 A 方案】排队中的任务不计超时（计时从真正开始执行起算）
        if meta.get("queued"):
            continue
        if False and now > float(meta.get("deadline_at", 0) or 0):
            tid = str(meta.get("task_id", name))
            _ABORT_FLAG[tid] = True
            finalize(tid, "超时中止", "守护线程判定总耗时超限")
            killed.append(tid)
    return killed

def start_timeout_guard(interval: int = 30) -> threading.Thread:
    """启动超时守护线程（daemon）"""
    def _loop():
        while True:
            try:
                tick_timeout()
            except Exception as e:
                print(f"[Orchestrator] 超时守护异常: {e}")
            try:
                tick_dependencies()
            except Exception as e:
                print(f"[Orchestrator] 依赖守护异常: {e}")
            time.sleep(max(5, int(interval or 30)))
    t = threading.Thread(target=_loop, daemon=True, name="orch-timeout-guard")
    t.start()
    return t

# ============================ 对外接口（供 api_server 调用） ============================

def _reuse_task(task_id: str, requirement: str, slot: Optional[int],
                assignee: str = "", card: Optional[Dict[str, Any]] = None,
                project_name: str = "") -> Optional[Dict[str, Any]]:
    """复用未完成任务卡:不新建任务，只追加轮次并派发。归档任务拒绝复用。

    【FIX-REUSE-DELTA-001】card = 本轮任务单（parse_card 产物，可为空）。
    本轮增量必须写回 meta 的 requirement/card/type/lane/fast_lane —— 否则
    _run_task_impl 重新 get_task() 后 _build_dev_prompt(meta) 读到的仍是首轮卡。
    """
    tid = str(task_id or "").strip()
    if not tid:
        return None
    meta = get_task(tid, project_name)
    if not meta:
        # 兼容主控预写任务号的常见误用：目标不存在时按新任务创建，
        # 不要在这里直接吞掉派发；真正“已归档/已完成”仍在下文拒绝复用。
        return None
    if str(meta.get("doc_state") or "") == "已完成":
        return {"ok": False, "msg": f"任务已归档，不能复用:{tid}，请新建任务卡"}
    rnd = int(meta.get("round") or 1) + 1
    # 复用只写"本次增量"，压成单行，避免把整张派发卡塞进任务文档
    _delta = " ".join(str(requirement or "").split())
    for _kw in ("【派发】", "【/派发】", "任务:", "任务："):
        _delta = _delta.replace(_kw, " ")
    _delta = " ".join(_delta.split())[:120]
    try:
        import base_tools as _bt_r
        _bt_r.task_append(tid, f"第 {rnd} 轮 [复用/{assignee or '角色'}] {_delta}", role="")
        _bt_r.task_state(tid, "进行中")
    except Exception:
        pass
    # 【FIX-REUSE-DELTA-001】把本轮增量回写 meta:
    #   原实现只把增量写进任务文档(task_append)，meta 里的 requirement/card 仍是首轮，
    #   而 _run_task_impl 是重新 get_task() 后再调 _build_dev_prompt(meta) →
    #   被复用的角色每次唤醒读到的都是首轮卡，本次增量形同未派。
    _req_new = str(requirement or "").strip()
    _reuse_fields: Dict[str, Any] = {}
    if _req_new:
        _reuse_fields["requirement"] = _req_new
    if isinstance(card, dict) and card:
        _new_card = dict(card)
        _reuse_fields["card"] = _new_card
        if _new_card.get("type"):
            _reuse_fields["type"] = str(_new_card.get("type"))
        if _new_card.get("lane"):
            _reuse_fields["lane"] = str(_new_card.get("lane"))
        if "fast_lane" in _new_card:
            _reuse_fields["fast_lane"] = bool(_new_card.get("fast_lane"))
    _st_name = "待审查" if "审查" in str(assignee or "") else "开发中"
    try:
        advance(tid, STATE_DEV_RUNNING, note=f"复用派发（第 {rnd} 轮）",
                state_name=_st_name,
                dev_slot=slot, round=rnd, assignee=assignee,
                deadline_at=0, terminal=False, queued=False, **_reuse_fields)
    except Exception:
        pass
    # 复用派发也要广播 dispatch 信号，否则派单窗口不会唤起
    try:
        push_secondary_event(meta.get("session_id", "default"), "dispatch",
                             f"第 {rnd} 轮复用派发：{_delta}",
                             slot=slot, project=str(meta.get("project_name") or ""),
                             gen=tid)
    except Exception as _de:
        print(f"[Orchestrator] 复用派发信号失败: {_de}")
    threading.Thread(target=_run_task,
                     args=(tid, slot, str(meta.get("project_name") or "")),
                     daemon=True, name=f"orch-{tid}-r{rnd}").start()
    return {"ok": True, "task_id": tid, "reused": True, "round": rnd}

def submit_task(requirement: str, session_id: str = "default",
                project_name: str = "default",
                card: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """提交编排任务:建任务 + 异步派发,立即返回 task_id（不阻塞 HTTP）

    - project_name（新增,可选）:任务归属项目名，透传 create_task，实现次级对话按项目隔离；
      不传 → 视为 default（旧调用零回归）。
    """
    req = str(requirement or "").strip()
    if not req:
        return {"ok": False, "msg": "需求不能为空"}
    pool = build_role_pool()
    if not pool:
        return {"ok": False,
                "msg": "无可用角色:请在模型配置页把 api_url / model_name / api_key / persona_name 填全并保存"}
    _ref = str((card or {}).get("task_ref") or "").strip()
    if _ref:
        _asg = str((card or {}).get("assignee") or "").strip()
        _s = match_role_slot(pool, _asg) if _asg else None
        _r = _reuse_task(_ref, req, _s, _asg, card=card, project_name=project_name)
        if _r is not None:
            return _r
    meta = create_task(req, session_id, project_name, card=card)
    SessionWriter.append(main_session_path(), {
        "role": "user",
        "header": USER_HEADER_TPL.format(session=meta["session_id"], task_id=meta["task_id"]),
        "content": req,
    })
    threading.Thread(target=_run_task,
                     args=(meta["task_id"], None, str(meta.get("project_name") or "")),
                     daemon=True, name=f"orch-{meta['task_id']}").start()
    return {"ok": True, "task_id": meta["task_id"],
            "state": meta["state_name"], "role_pool": pool}

def submit_by_mention(requirement: str, session_id: str = "default",
                      target_keyword: str = "",
                      forced_slot: Optional[int] = None,
                      project_name: str = "default",
                      card: Optional[Dict[str, Any]] = None,
                      main_turns: int = 0,
                      payload_len: int = 0) -> Dict[str, Any]:
    """按 mention 派发（甲-2）:由 @角色 命中槽位直接定槽，跳过 _route_by_main。

    - project_name（新增,可选）:任务归属项目名，透传 create_task，实现次级对话按项目隔离；
      不传 → 视为 default（旧调用零回归）。

    - forced_slot 优先（通常由 extract_dispatch_mentions 直接给出，一次匹配）；
    - 未给 forced_slot 时按 target_keyword 兜底匹配；
    - T5:不向主会话追加 user 消息（派发由主模型回复触发，避免与回复重复）；
    - 异步起线程，立即返回 task_id（不阻塞 HTTP）。
    """
    req = str(requirement or "").strip()
    if not req:
        return {"ok": False, "msg": "需求不能为空"}
    pool = build_role_pool()
    if not pool:
        return {"ok": False, "msg": "无可用角色:请检查模型配置"}
    forced = int(forced_slot) if forced_slot is not None else match_role_slot(pool, target_keyword)
    if forced is None:
        return {"ok": False, "msg": f"未匹配到角色:{target_keyword or forced_slot}"}
    if not any(int(it["slot"]) == forced and it.get("available", True) for it in pool):
        return {"ok": False, "msg": f"目标槽位不可用:{forced}"}
    # 【2026-12-06 提示制】功能卡缺前端/链路验收时，不阻断派发，只提醒主控自行判断补卡
    try:
        import dispatch_gate as _dg
        _advice = _dg.validate(card)
        if _advice:
            print(f"[Gate] 提示:{_advice}")
            try:
                if _MAIN_INJECTOR:
                    _MAIN_INJECTOR(f"【派发提示】{_advice}", "系统")
            except Exception:
                pass
    except Exception as _ge:
        print(f"[Gate] 校验异常（忽略）: {_ge}")

    _ref2 = str((card or {}).get("task_ref") or "").strip()
    if _ref2:
        _asg2 = str((card or {}).get("assignee") or "").strip()
        _r2 = _reuse_task(_ref2, req, forced, _asg2, card=card, project_name=project_name)
        if _r2 is not None:
            return _r2
    meta = create_task(req, session_id, project_name, card=card, main_turns=main_turns)
    # 【2026-12-06】卡片链登记（防"后端做完、前端卡忘了派"）
    try:
        if isinstance(card, dict) and str(card.get("chain") or "").strip():
            import card_chain as _cc
            _cc.register(project_name, str(card.get("chain")),
                         int(card.get("chain_seq") or 1),
                         int(card.get("chain_total") or 1),
                         meta["task_id"])
    except Exception as _cce:
        print(f"[Orchestrator] 卡片链登记失败（不影响任务）: {_cce}")
    # 【2026-12-04】记录实际派发文本长度（按轮挑选后应明显小于整段），供度量对比
    if payload_len:
        try:
            _set_task_fields(meta["task_id"], payload_len=int(payload_len))
        except Exception:
            pass
    # 【2026-12-05 B4-lite】依赖前置:任务单写「依赖:T-xxxx」且前置未闭环 → 等待，不占槽位
    _dep_ids: List[str] = []
    try:
        _dep_ids = extract_dep_ids((card or {}).get("depends") if isinstance(card, dict) else "")
    except Exception:
        _dep_ids = []
    _pending_deps = []
    for _d in _dep_ids:
        _dm = get_task(_d, project_name)
        if _dm and str(_dm.get("state_name") or "") not in TERMINAL_STATES:
            _pending_deps.append(_d)
    if _pending_deps:
        try:
            with _SLOT_LOCK:
                _WAIT_DEPS[str(meta["task_id"])] = {
                    "slot": int(forced), "deps": _pending_deps, "since": time.time()}
        except Exception:
            pass
        advance(meta["task_id"], STATE_DISPATCH_PENDING,
                f"等待依赖:{','.join(_pending_deps)}", state_name="等待依赖", queued=True)
        print(f"[Orchestrator] 任务 {meta['task_id']} 等待依赖 {_pending_deps}（不占槽位）", flush=True)
        return {"ok": True, "task_id": meta["task_id"], "waiting": True,
                "deps": _pending_deps, "forced_slot": forced, "role_pool": pool}
    # 【2026-12-05 B4-lite】同文件冲突提示（只提示，不阻塞）
    _conflicts = find_file_conflicts(meta["task_id"], card)
    if _conflicts:
        print(f"[Orchestrator] ⚠️ 任务 {meta['task_id']} 与运行中任务路径有交集: {_conflicts}", flush=True)
    # 【2026-12-04 A 方案】先占槽位:忙则排队，排队满则拒绝；计时从真正开始时起算。
    _acq = _acquire_slot(meta["task_id"], forced)
    if _acq == "full":
        finalize(meta["task_id"], "已驳回", f"槽位{forced}排队已满（上限{_MAX_SLOT_QUEUE}）")
        return {"ok": False, "task_id": meta["task_id"], "forced_slot": forced,
                "msg": f"槽位{forced}排队已满（上限{_MAX_SLOT_QUEUE}），请稍后或换角色",
                "role_pool": pool}
    if _acq == "queued":
        _pos = _queue_position(forced, meta["task_id"])
        advance(meta["task_id"], STATE_DISPATCH_PENDING,
                f"排队中（槽位 {forced}·第 {_pos} 位）", state_name="排队中", queued=True)
        print(f"[Orchestrator] 槽位{forced} 忙，任务 {meta['task_id']} 排队第 {_pos} 位", flush=True)
        return {"ok": True, "task_id": meta["task_id"], "queued": True, "position": _pos,
                "state": "排队中", "forced_slot": forced, "role_pool": pool,
                "conflicts": _conflicts}
    # 占位成功:刷新超时起点（排队时间不计入任务超时）
    try:
        _now = time.time()
        _set_task_fields(meta["task_id"],
                         deadline_at=_now + _limits()["task_timeout_sec"],
                         metrics_started_at=_now, queued=False,
                         # 【2026-12-04 修正】槽位必须在此刻落库:
                         #   派单窗按 running_tasks() 的 dev_slot 连 SSE 通道，
                         #   若等任务线程走到 _run_task_impl 才写，窗口会拿到 0 → 连 sec_0 空通道 → 卡片永远空白。
                         dev_slot=int(forced))
    except Exception:
        pass
    # 原样派发:把主控回复原文整段送进目标模型窗口（不加系统包装头/槽位号/轮次标记）
    # 【方案C·串台修复】透传 project_name → 通道键 sec_{forced}_{项目}，与前端建连 URL 严格对应
    # 【2026-10-25 派单代次】gen=task_id:每次派单必得新 task_id（_new_task_id 单调递增、永不复用），
    #   下游 main.py 进程内 pusher 用它记录"当前窗口属于哪一代"；
    #   中断后重派 → 新代次覆盖活跃代次 → 旧任务的收尾 report 代次不匹配 → 不得 hide 新窗口（吞窗根治）。
    push_secondary_event(meta.get("session_id", "default"), "dispatch", req, slot=forced,
                         project=project_name, gen=str(meta["task_id"]))
    threading.Thread(target=_run_task,
                     args=(meta["task_id"], forced, str(meta.get("project_name") or "")),
                     daemon=True, name=f"orch-{meta['task_id']}").start()
    return {"ok": True, "task_id": meta["task_id"], "queued": False,
            "state": meta["state_name"], "forced_slot": forced, "role_pool": pool,
            "conflicts": _conflicts}

def query_task(task_id: str) -> Dict[str, Any]:
    """查询单任务:meta 快照 + 开发/审查次级会话全文"""
    meta = get_task(task_id)
    if not meta:
        return {"ok": False, "msg": "任务不存在"}
    return {
        "ok": True,
        "data": meta,
        "dev": SessionWriter.read(task_file(task_id, "dev"), default={"messages": []}),
        "review": SessionWriter.read(task_file(task_id, "review"), default={"messages": []}),
    }

def list_tasks(session_id: Optional[str] = None,
               project_name: Optional[str] = None) -> Dict[str, Any]:
    """列出会话下任务（按 task_id 升序）；project_name 非空时按项目精确过滤"""
    _ensure_dirs()
    sid = _safe_name(session_id) if session_id else None
    items: List[Dict[str, Any]] = []
    if os.path.isdir(TASKS_DIR):
        for name, _tdir in _iter_task_dirs():
            meta = SessionWriter.read(os.path.join(_tdir, "meta.json"), default=None)
            if not isinstance(meta, dict):
                continue
            if sid and meta.get("session_id") != sid:
                continue
            if project_name is not None and str(meta.get("project_name") or "default") != str(project_name):
                continue
            items.append({k: meta.get(k) for k in
                          ("task_id", "state_name", "project_name", "rework_count",
                           "degraded_review", "created_at", "updated_at",
                           "doc_state", "archived_path")})
    items.sort(key=lambda x: (str(x.get("task_id", "")), str(x.get("project_name") or "")))
    return {"ok": True, "data": items}

def get_secondary_history(session_id: str = "default", slot: int = 0,
                          project_name: str = "") -> Dict[str, Any]:
    """B-1:次级对话页历史回读（补 SSE 无回溯缺口）

    - project_name（新增,可选）:非空时多筛一层 meta.project_name（「项目 × 槽位」双维度隔离）；
      不传 → 保持原行为（旧调用零回归）；旧任务 meta 无该字段 → 视为 default。

    - 遍历 TASKS_DIR:筛出「meta.session_id == 本会话」且「dev_slot / review_slot == 目标 slot」的任务；
    - 读对应 task_file(task_id, "dev"|"review") 的 messages，按任务 created_at 升序合并；
    - 每条返回 {task_id, kind, role, header, content, created_at}，前端按 role 渲染 dispatch / report。
    """
    sid = _safe_name(session_id) if session_id else "default"
    want = int(slot or 0)
    items: List[Dict[str, Any]] = []
    if want > 0:
        # 直读单文件（物理隔离:文件名含项目名与角色名），不再遍历任务目录筛 meta
        # 翻译层:新格式（纯数组 + f"用户问:…\n回答:…"）→ 拆回前端认识的
        #   {role, content, created_at} 两条（user=左侧派发 / assistant=右侧回报），
        #   老格式（{role, content, ts, header, msg_type}）→ 原样透传，前端渲染规则零改动。
        for m in _load_secondary_history(want, str(project_name or "")):
            if not isinstance(m, dict):
                continue
            _c = str(m.get("content") or "")
            _ts = m.get("timestamp") or m.get("ts") or 0
            if "\n回答:" in _c:
                _ask_raw, _ans_raw = _c.split("\n回答:", 1)
                _ask = _ask_raw[len("用户问:"):] if _ask_raw.startswith("用户问:") else _ask_raw
                _ans = _ans_raw[len("回答:"):] if _ans_raw.startswith("回答:") else _ans_raw
                # 展示净化（方案A·后端剥离）:回读串里可能含「工具执行结果:…」段（落盘时为上下文完整性保留），
                # 这里在送出给前端之前剥掉，保证前端只拿到 AI 正文；
                # 记忆文件 latest_secondary_history_*.json 的落盘内容不受任何影响（口径:拼接内容只进记忆文件）。
                _ans = strip_tool_result_blocks(_ans)
                items.append({
                    "task_id": "",
                    "kind": "dev",
                    "role": "user",
                    "header": "",
                    "content": _ask,
                    "msg_type": "",
                    "created_at": _ts,
                })
                items.append({
                    "task_id": "",
                    "kind": "dev",
                    "role": "assistant",
                    "header": "",
                    "content": _ans,
                    "msg_type": "",
                    "created_at": _ts,
                })
            else:
                items.append({
                    "task_id": "",
                    "kind": "dev",
                    "role": str(m.get("role") or ""),
                    "header": str(m.get("header") or ""),
                    # 展示净化（方案A·后端剥离）:老格式条目同样剥离「工具执行结果:…」段后再送前端
                    "content": strip_tool_result_blocks(_c),
                    "msg_type": str(m.get("msg_type") or ""),
                    "created_at": _ts,
                })
    items.sort(key=lambda x: (x.get("created_at") or 0))
    return {"ok": True, "data": {"session_id": sid, "slot": want, "messages": items}}

def abort_task(task_id: str) -> Dict[str, Any]:
    """中止任务（对外别名）"""
    return request_abort(task_id)

def get_state_machine_summary() -> Dict[str, Any]:
    """任务状态说明（供前端/配置页展示）"""
    return {
        "states": [{"code": k, "name": v} for k, v in sorted(STATE_NAMES.items())],
        "terminal": list(TERMINAL_STATES),
        "limits": _limits(),
    }

def get_role_pool_brief() -> Dict[str, Any]:
    """当前角色池快照（供前端展示"谁能接活儿"）"""
    pool = build_role_pool(with_probe=False)
    return {"ok": True, "data": pool, "brief": pool_brief(pool)}
