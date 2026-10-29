# -*- coding: utf-8 -*-
"""
语音识别（ASR）模型管理模块（AUDIO-READ-001 阶段 3B）

职责（对齐实施方案第九节阶段 3B 验收标准）:
    1. status()   查询模型是否就位（存在性 / 实际大小 / VAD 配套 / 版本 / 哈希校验结果）
    2. download() 分块下载 + 断点续传 + 哈希校验 + 进度回调；任何失败都返回明确中文原因
    3. remove()   删除模型文件（模型不存在时返回「无模型可删」，不是异常）

铁律:
    - 路径 / 下载 URL / 分块大小 / 超时 / 哈希 全部来自 media_reader.MEDIA_DEFAULTS（禁止硬编码）
    - 任何失败都返回 {"ok": False, "message": "<中文原因>"}，禁止静默失败、禁止裸 except: pass
    - 本模块只做「模型文件管理」，不 import funasr / onnxruntime 等重型依赖（阶段 2 才需要）
    - 与 media_reader 的循环导入规避:所有 media_reader 引用都在函数内部延迟导入
"""
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple
from download_manager import download_one as _download_one, sha256_of_file as _sha256_of_file
# 下载超时/分块默认值统一引用 download_manager 常量（禁止硬编码:原 60s/4MB 在 68KB/s 慢网下
# 单块 4MB 需约 60.2s 必然超时，导致 228MB 主模型反复回退重置；配置中心仍可覆盖）
from download_manager import DEFAULT_DOWNLOAD_TIMEOUT, DEFAULT_CHUNK_BYTES

# ==================== 模块常量（非用户可配置，仅内部约定） ====================
# 主模型文件名:SenseVoiceSmall int8 量化 ONNX（阶段2B-2 从 model.pt 切换为 ONNX 运行时）
MODEL_FILENAME = "model.int8.onnx"
# 词表文件名:tokenizer 必需，与主模型同目录（阶段2B-2 新增）
TOKENS_FILENAME = "tokens.txt"
# VAD 模型文件名:SileroVAD int8 ONNX 端点检测
# 说明:安装版由 setup.iss 随包内置（212,860 字节），源码版已落盘，**不纳入下载清单**
VAD_FILENAME = "silero_vad.int8.onnx"
# 断点续传临时文件后缀:下载中写 <file>.part，校验通过后 os.replace 原子落盘
PART_SUFFIX = ".part"
# 版本文件名（可选；模型仓库未提供时 status 返回 "unknown"）
VERSION_FILENAME = "version.txt"
# 参考体积（仅用于 status 展示对比，不作为校验依据）
EXPECTED_MODEL_MB = 228.2
EXPECTED_TOKENS_BYTES = 315894
EXPECTED_VAD_BYTES = 212860

# ==================== 下载清单（阶段 2B-2 多文件清单） ====================
# 铁律:
#   1. 只列「需要用户下载」的文件；VAD 已随安装包内置，**绝不出现在此清单**
#   2. 228MB 主模型 + 0.3MB 词表 = 用户点下载的全部流量
#   3. URL 优先取配置中心（url_cfg_key），配置缺失时回落 fallback_url，保证首次可用
#   4. expected_size 为实测字节数（2A-2 已核实），用于字节校验与进度百分比
ASR_FILES: List[Dict[str, Any]] = [
    {
        "filename": MODEL_FILENAME,
        "url_cfg_key": "asr_model_url",
        "expected_size": 239233841,
        "fallback_url": "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/model.int8.onnx",
        "description": "主模型 SenseVoiceSmall int8 ONNX（约 228 MB）",
    },
    {
        "filename": TOKENS_FILENAME,
        "url_cfg_key": "asr_tokens_url",
        "expected_size": EXPECTED_TOKENS_BYTES,
        "fallback_url": "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/tokens.txt",
        "description": "词表 tokens.txt（约 0.3 MB）",
    },
]

# 下载重试策略:3 次尝试，指数退避 1s / 2s / 4s（2A-1 实测 GitHub 首连常断、ModelScope 也可能抖）
DOWNLOAD_RETRY_TIMES = 3
DOWNLOAD_RETRY_BACKOFF = [1, 2, 4]
# 字节校验容差:实际字节 < 期望 × 0.99 判失败（2A-1 教训，禁止用 != 严格相等）
SIZE_TOLERANCE_RATIO = 0.99


def _cfg() -> Dict[str, Any]:
    """读取媒体配置（延迟导入 media_reader，规避循环导入）"""
    try:
        import media_reader
        return media_reader.get_media_config()
    except Exception as e:
        print(f"⚠️ [asr_manager] 读取媒体配置失败，使用空配置: {e}")
        return {}


def _resolve_model_dir(cfg: Optional[Dict[str, Any]] = None) -> str:
    """
    解析模型目录（配置优先，禁止硬编码）

    判定顺序:
        1. cfg["asr_model_dir"] 非空 → 直接用（用户手动指定，L3 策略）
        2. 打包环境（sys.frozen）→ <EXE 所在目录>/models/asr/sensevoice-small
        3. 源码环境 → <项目根>/models/asr/sensevoice-small

    :return: 模型目录绝对路径（不保证目录存在）
    """
    cfg = cfg if isinstance(cfg, dict) else _cfg()
    custom = str(cfg.get("asr_model_dir") or "").strip()
    if custom:
        return os.path.abspath(custom)
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "models", "asr", "sensevoice-small")




def _safe_remove(path: str) -> bool:
    """安全删除单文件/目录;失败只打印不抛异常（供校验失败时清理脏文件）"""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
        return True
    except Exception as e:
        print(f"⚠️ [asr_manager] 清理失败 {path}: {e}")
        return False


def _expected_size(filename: str) -> int:
    """
    按下载清单查某文件的期望字节数

    :param filename: 文件名（如 model.int8.onnx / tokens.txt）
    :return: 期望字节数；不在清单中返回 0（表示不校验大小，仅判存在）
    """
    for spec in ASR_FILES:
        if str(spec.get("filename") or "") == filename:
            return int(spec.get("expected_size", 0) or 0)
    return 0


def _check_file(path: str, expected_size: int) -> Tuple[bool, int]:
    """
    校验单文件是否「存在且字节达标」（阶段 2B-2 新增）

    判定:存在 且（expected_size<=0 或 实际字节 >= 期望 × 0.99）
    容差而非严格相等:2A-1 实测实际字节与期望常有几字节偏移，用 != 会误判失败。

    :param path: 文件绝对路径
    :param expected_size: 期望字节数（<=0 表示不校验大小，仅判存在）
    :return: (是否达标, 实际字节数)
    """
    if not os.path.isfile(path):
        return False, 0
    try:
        size = os.path.getsize(path)
    except Exception:
        return False, 0
    if expected_size > 0 and size < int(expected_size * SIZE_TOLERANCE_RATIO):
        return False, size
    return True, size


def status() -> Dict[str, Any]:
    """
    查询模型状态（模型不存在是正常情况，绝不抛异常）

    :return: {
        "installed": bool,            # 主模型 model.int8.onnx + tokens.txt 是否都在且字节达标
        "model_dir": str,             # 模型目录绝对路径
        "model_file": str,            # 主模型 model.int8.onnx 绝对路径
        "size_mb": float,             # 主模型实际大小（MB，1 位小数）
        "expected_mb": float,         # 参考大小（MB）
        "vad_installed": bool,        # silero_vad.int8.onnx 是否存在（内置文件，不参与 installed 判定）
        "part_mb": float,             # 未完成下载的 .part 总大小（MB，含主模型与词表；0=全部已落盘）
        "downloading": bool,          # 是否有任一 .part 存在（前端可直接读该字段判下载态）
        "downloaded_bytes": int,      # 已下载字节（已落盘文件大小 + 全部 .part 字节）
        "total_bytes": int,           # 清单总字节（各 expected_size 之和，进度基数）
        "progress_percent": float,    # 进度百分比（0~100 钳制，防除零；全部就位自然为 100）
        "version": str,               # 版本（无版本文件时为 "unknown"）
        "sha256_ok": Optional[bool],  # None=未配置哈希（跳过校验）/ True / False
        "message": str                # 人类可读状态说明
    }
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    model_file = os.path.join(model_dir, MODEL_FILENAME)
    part_file = model_file + PART_SUFFIX
    tokens_file = os.path.join(model_dir, TOKENS_FILENAME)
    vad_file = os.path.join(model_dir, VAD_FILENAME)

    # 阶段 2B-2:installed = 主模型 + 词表都存在且字节达标（VAD 不再参与 installed 判定）
    model_ok, model_size = _check_file(model_file, _expected_size(MODEL_FILENAME))
    tokens_ok, tokens_size = _check_file(tokens_file, EXPECTED_TOKENS_BYTES)
    installed = bool(model_ok and tokens_ok)
    size_mb = round(model_size / (1024.0 * 1024.0), 1) if model_size > 0 else 0.0

    # 阶段 2B-2 补丁:part_mb 汇总「清单全部文件的 .part」，不再只算主模型。
    # 修复「主模型落盘后 part_mb 归 0、installed 仍 False（tokens 未完成）
    # → 前端 downloading 判定为 False → 停止轮询 → UI 卡在未下载」的实际缺陷。
    part_bytes_total = 0
    for _spec in ASR_FILES:
        _part_path = os.path.join(model_dir, str(_spec.get("filename") or "") + PART_SUFFIX)
        if os.path.isfile(_part_path):
            try:
                part_bytes_total += os.path.getsize(_part_path)
            except Exception:
                pass
    part_mb = round(part_bytes_total / (1024.0 * 1024.0), 1)

    # 全局进度（阶段 2B-2 补丁新增）:
    #   downloaded_bytes = 已落盘文件字节 + 全部 .part 字节
    #   total_bytes     = 清单各 expected_size 之和（下载进度基数）
    #   progress_percent= downloaded_bytes / total_bytes * 100，防除零 + 钳制 0~100
    #   downloading     = 任一 .part 存在（让前端不必靠 part_mb 猜下载态）
    total_bytes = sum(int(_s.get("expected_size") or 0) for _s in ASR_FILES)
    downloaded_bytes = part_bytes_total
    for _spec in ASR_FILES:
        _done_path = os.path.join(model_dir, str(_spec.get("filename") or ""))
        if os.path.isfile(_done_path):
            try:
                downloaded_bytes += os.path.getsize(_done_path)
            except Exception:
                pass
    if total_bytes > 0:
        progress_percent = round(min(100.0, max(0.0, downloaded_bytes * 100.0 / total_bytes)), 2)
    else:
        progress_percent = 0.0
    downloading = part_bytes_total > 0

    # 阶段 2B-2:VAD 为随包内置的独立文件，存在且字节达标即 True，不再阻塞 installed
    vad_ok, vad_size = _check_file(vad_file, EXPECTED_VAD_BYTES)
    vad_installed = bool(vad_ok)

    version = "unknown"
    ver_file = os.path.join(model_dir, VERSION_FILENAME)
    if os.path.isfile(ver_file):
        try:
            with open(ver_file, "r", encoding="utf-8", errors="ignore") as f:
                version = (f.read().strip() or "unknown")[:64]
        except Exception:
            version = "unknown"

    # 哈希校验:仅当已安装且配置了期望哈希时才计算（大文件计算耗时，避免无谓开销）
    sha256_ok: Optional[bool] = None
    sha_expected = str(cfg.get("asr_model_sha256") or "").strip().lower()
    if installed and sha_expected:
        try:
            sha256_ok = _sha256_of_file(model_file).lower() == sha_expected
        except Exception as e:
            print(f"⚠️ [asr_manager] 哈希校验失败: {e}")
            sha256_ok = False

    if installed:
        message = f"模型已就位:{model_dir}（主模型 {size_mb} MB，词表 {tokens_size} 字节）"
        if not vad_installed:
            message += f"；⚠️ 缺少 {VAD_FILENAME}（端点检测），可降级为整段识别，不影响基本可用性"
        if sha256_ok is False:
            message += "；⚠️ 哈希校验不通过（文件可能损坏，建议删除后重新下载）"
    else:
        if not os.path.isdir(model_dir):
            dir_state = "目录不存在"
        else:
            _missing = []
            if not model_ok:
                _missing.append(MODEL_FILENAME)
            if not tokens_ok:
                _missing.append(TOKENS_FILENAME)
            dir_state = "目录存在但缺少 " + "、".join(_missing)
        message = f"未找到语音模型:{dir_state}（{model_dir}）"
        if part_mb > 0:
            message += f"；检测到未完成下载 {part_mb} MB，可续传"

    # 阶段 2B-5:依赖可用性探测（供前端卡片显示「语音识别组件已就绪 / 未就绪」）
    # 说明:
    #   1. import 放在函数体内而非模块顶部——status() 被前端每 1 秒轮询一次，但 Python 的
    #      sys.modules 缓存使后续调用降为微秒级字典查找，不会重复加载约 17MB 的原生 DLL；
    #   2. 必须捕获 Exception 而非只捕 ImportError:sherpa_onnx 的 C 扩展在依赖 .dll 缺失时
    #      抛的是 OSError（不在 ImportError 继承链上），只捕 ImportError 会让 status() 整体崩溃，
    #      前端连卡片都渲染不出来；
    #   3. 探测失败绝不阻断其它字段返回——installed / model_dir / 进度等仍照常可用。
    dep_installed = False
    dep_version = ""
    try:
        import sherpa_onnx as _sherpa_probe
        dep_installed = True
        dep_version = str(getattr(_sherpa_probe, "__version__", "") or "")
    except Exception as _dep_err:
        print(f"⚠️ [asr_manager] 语音识别依赖探测失败（不影响状态查询）: {_dep_err}")

    return {
        # ok 表示"查询动作本身成功"，与 installed 无关:未安装也是正常状态，不是失败。
        # 必须带 ok，否则 api_server 的 _ok = bool(_data.get("ok")) 会判 False → 返回 code:500，
        # 前端 request.ts 对 code!==200 抛业务错误，卡片将永远拿不到状态。
        "ok": True,
        "installed": installed,
        "model_dir": model_dir,
        "model_file": model_file,
        "size_mb": size_mb,
        "expected_mb": EXPECTED_MODEL_MB,
        "vad_installed": vad_installed,
        "vad_file": vad_file,
        "vad_size": vad_size,
        "tokens_file": tokens_file,
        "tokens_size": tokens_size,
        "part_mb": part_mb,
        "downloading": downloading,
        "downloaded_bytes": downloaded_bytes,
        "total_bytes": total_bytes,
        "progress_percent": progress_percent,
        # 阶段 2B-5:依赖检测（前端据此显示「语音识别组件已就绪 / 未就绪」；
        # 旧后端无这两个字段时前端按 undefined 处理，整块不渲染，零影响）
        "dep_installed": dep_installed,
        "dep_version": dep_version,
        "version": version,
        "sha256_ok": sha256_ok,
        "message": message,
    }






def remove() -> Dict[str, Any]:
    """
    删除模型文件（模型不存在时返回「无模型可删」，不是异常）

    :return: {"ok": bool, "removed": list[str], "failed": list[str], "message": str}
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    model_file = os.path.join(model_dir, MODEL_FILENAME)
    tokens_file = os.path.join(model_dir, TOKENS_FILENAME)
    vad_file = os.path.join(model_dir, VAD_FILENAME)
    part_file = model_file + PART_SUFFIX
    tokens_part = tokens_file + PART_SUFFIX

    # 阶段 2B-2:三件套全删（主模型 + 词表 + VAD），.part 残留一并清理
    targets = [model_file, tokens_file, vad_file, part_file, tokens_part]
    existing = [p for p in targets if os.path.exists(p)]
    if not existing:
        return {
            "ok": True,
            "removed": [],
            "failed": [],
            "message": f"无模型可删（{model_dir} 下未找到模型文件）",
        }

    removed: List[str] = []
    failed: List[str] = []
    for p in existing:
        try:
            if os.path.isdir(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            removed.append(p)
        except Exception as e:
            failed.append(f"{p}（{e}）")

    if failed:
        return {
            "ok": False,
            "removed": removed,
            "failed": failed,
            "message": f"部分文件删除失败（{len(failed)} 项），成功删除 {len(removed)} 项；失败项可能被其他进程占用，请关闭占用后重试",
        }
    return {
        "ok": True,
        "removed": removed,
        "failed": [],
        "message": f"已删除模型文件 {len(removed)} 项（{model_dir}）",
    }


def download(progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """
    多文件下载调度器（阶段 2B-2 重写）

    清单来源:ASR_FILES（主模型 + 词表；VAD 已随安装包内置，不在此列，用户点下载只下 228MB + 0.3MB）
    每个文件:
        1. 最多尝试 DOWNLOAD_RETRY_TIMES(3) 次，指数退避 1s / 2s / 4s（2A-1 实测首连常断）
        2. 下载完按「实际字节 >= 期望字节 × 0.99」校验（2A-1 教训，不用 != 严格相等）
        3. 失败只清理该文件的 .part；已成功的正式文件保留，可重试续传
    全部成功 → ok=True；任一失败 → ok=False，message 汇总失败文件与各自原因

    :param progress_cb: 进度回调 cb(全局已下载字节, 全部文件总字节)；跨文件连续，前端百分比不跳回 0
    :return: {"ok": bool, "message": str, "error_type": str, "files": list, "model_file": str, "size_mb": float}
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    try:
        os.makedirs(model_dir, exist_ok=True)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "mkdir",
            "message": f"创建模型目录失败:{model_dir}，原因:{e}",
            "files": [],
            "model_file": "",
            "size_mb": 0.0,
        }

    # 默认值引用 download_manager 常量（禁止硬编码）；配置中心 asr_download_timeout / asr_chunk_size_mb 仍可覆盖
    _def_chunk_mb = max(1, DEFAULT_CHUNK_BYTES // (1024 * 1024))
    timeout = max(5, int(cfg.get("asr_download_timeout", DEFAULT_DOWNLOAD_TIMEOUT) or DEFAULT_DOWNLOAD_TIMEOUT))
    chunk_bytes = max(1, int(cfg.get("asr_chunk_size_mb", _def_chunk_mb) or _def_chunk_mb)) * 1024 * 1024
    total_all = sum(int(f.get("expected_size", 0) or 0) for f in ASR_FILES)

    results: List[Dict[str, Any]] = []
    done_bytes = 0
    for spec in ASR_FILES:
        filename = str(spec.get("filename") or "")
        expected = int(spec.get("expected_size", 0) or 0)
        desc = str(spec.get("description") or filename)
        dest = os.path.join(model_dir, filename)
        # URL 优先取配置中心（url_cfg_key），缺省回落清单内置 fallback_url，保证首次可用
        url = str(cfg.get(str(spec.get("url_cfg_key") or "")) or "").strip() \
            or str(spec.get("fallback_url") or "")

        last_err = ""
        ok_one = False
        for attempt in range(DOWNLOAD_RETRY_TIMES):
            if attempt > 0:
                wait_s = DOWNLOAD_RETRY_BACKOFF[min(attempt - 1, len(DOWNLOAD_RETRY_BACKOFF) - 1)]
                print(f"⚠️ [asr_manager] {desc} 第 {attempt} 次重试前等待 {wait_s}s")
                time.sleep(wait_s)
            r = _download_one(dest, url, expected, timeout, chunk_bytes,
                              progress_cb, done_bytes, total_all)
            if r.get("ok"):
                ok_one = True
                break
            last_err = str(r.get("message") or "未知原因")
            # 配置类错误重试无意义，直接跳出重试循环（交给下方失败汇总）
            if r.get("error_type") == "config":
                break

        try:
            done_bytes += os.path.getsize(dest) if os.path.isfile(dest) else 0
        except Exception:
            pass
        results.append({"filename": filename, "ok": ok_one,
                        "expected_size": expected,
                        "message": "下载成功" if ok_one else last_err})
        if not ok_one:
            failed_txt = "；".join([f"{x['filename']}（{x['message']}）"
                                   for x in results if not x.get("ok")])
            return {
                "ok": False,
                "error_type": "partial",
                "message": f"模型下载未完成:{failed_txt}",
                "files": results,
                "model_file": "",
                "size_mb": round(done_bytes / (1024.0 * 1024.0), 1),
            }

    model_file = os.path.join(model_dir, MODEL_FILENAME)
    size_mb = 0.0
    try:
        size_mb = round(os.path.getsize(model_file) / (1024.0 * 1024.0), 1)
    except Exception:
        size_mb = 0.0
    return {
        "ok": True,
        "error_type": "",
        "message": f"模型下载完成:{model_dir}（主模型 {size_mb} MB，共 {len(ASR_FILES)} 个文件）",
        "files": results,
        "model_file": model_file,
        "size_mb": size_mb,
    }