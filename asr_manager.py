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
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

# ==================== 模块常量（非用户可配置，仅内部约定） ====================
# 模型主文件名:ModelScope SenseVoiceSmall 官方仓库固定为 model.pt
MODEL_FILENAME = "model.pt"
# VAD 配套模型目录名:fsmn_vad 语音端点检测（防静音段幻觉，必装）
VAD_DIRNAME = "fsmn_vad"
# 断点续传临时文件后缀:下载中写 <model>.part，校验通过后 os.replace 原子落盘
PART_SUFFIX = ".part"
# 版本文件名（可选；模型仓库未提供时 status 返回 "unknown"）
VERSION_FILENAME = "version.txt"
# 方案第五节标注的参考体积（MB），仅用于 status 展示对比，不作为校验依据
EXPECTED_MODEL_MB = 892.9
EXPECTED_VAD_MB = 1.6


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


def _sha256_of_file(path: str, block_bytes: int = 1024 * 1024) -> str:
    """
    计算文件 sha256（分块读，避免大文件一次性载入内存）

    :param path: 文件绝对路径
    :param block_bytes: 每次读取字节数（默认 1MB）
    :return: 小写十六进制哈希串
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(block_bytes)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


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


def status() -> Dict[str, Any]:
    """
    查询模型状态（模型不存在是正常情况，绝不抛异常）

    :return: {
        "installed": bool,            # 主模型 model.pt 是否存在
        "model_dir": str,             # 模型目录绝对路径
        "model_file": str,            # model.pt 绝对路径
        "size_mb": float,             # 实际大小（MB，1 位小数）
        "expected_mb": float,         # 方案标注参考大小（MB）
        "vad_installed": bool,        # fsmn_vad 配套模型是否就位
        "part_mb": float,             # 未完成下载的 .part 大小（MB，0 表示无）
        "version": str,               # 版本（无版本文件时为 "unknown"）
        "sha256_ok": Optional[bool],  # None=未配置哈希（跳过校验）/ True / False
        "message": str                # 人类可读状态说明
    }
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    model_file = os.path.join(model_dir, MODEL_FILENAME)
    part_file = model_file + PART_SUFFIX
    vad_dir = os.path.join(model_dir, VAD_DIRNAME)

    installed = os.path.isfile(model_file)
    size_mb = 0.0
    if installed:
        try:
            size_mb = round(os.path.getsize(model_file) / (1024.0 * 1024.0), 1)
        except Exception as e:
            print(f"⚠️ [asr_manager] 读取模型大小失败: {e}")

    part_mb = 0.0
    if os.path.isfile(part_file):
        try:
            part_mb = round(os.path.getsize(part_file) / (1024.0 * 1024.0), 1)
        except Exception:
            part_mb = 0.0

    vad_installed = False
    if os.path.isdir(vad_dir):
        try:
            vad_installed = bool(os.listdir(vad_dir))
        except Exception:
            vad_installed = False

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
        message = f"模型已就位:{model_file}（{size_mb} MB / 参考 {EXPECTED_MODEL_MB} MB）"
        if not vad_installed:
            message += f"；⚠️ 缺少 {VAD_DIRNAME} 配套模型（防静音幻觉必装）"
        if sha256_ok is False:
            message += "；⚠️ 哈希校验不通过（文件可能损坏，建议删除后重新下载）"
    else:
        dir_state = "目录存在但缺少 model.pt" if os.path.isdir(model_dir) else "目录不存在"
        message = f"未找到语音模型:{dir_state}（{model_dir}）"
        if part_mb > 0:
            message += f"；检测到未完成下载 {part_mb} MB，可续传"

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
        "part_mb": part_mb,
        "version": version,
        "sha256_ok": sha256_ok,
        "message": message,
    }
def _probe_remote_size(url: str, timeout: int) -> int:
    """
    探测远端文件总大小（HEAD 优先，失败退化 GET Range: bytes=0-0）

    :param url: 下载地址
    :param timeout: 超时（秒）
    :return: 总字节数；无法确定时返回 -1（不阻断下载，按流式一次性写完）
    """
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AI-GZT/asr_manager"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            length = resp.headers.get("Content-Length")
            if length and str(length).isdigit() and int(length) > 0:
                return int(length)
    except Exception as e:
        print(f"⚠️ [asr_manager] HEAD 探测总大小失败，尝试 Range 探测: {e}")
    try:
        req = urllib.request.Request(
            url,
            headers={"Range": "bytes=0-0", "User-Agent": "AI-GZT/asr_manager"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_range = resp.headers.get("Content-Range") or ""
            # 形如:bytes 0-0/123456789
            if "/" in content_range:
                tail = content_range.rsplit("/", 1)[-1].strip()
                if tail.isdigit() and int(tail) > 0:
                    return int(tail)
    except Exception as e:
        print(f"⚠️ [asr_manager] Range 探测总大小失败，按未知大小处理: {e}")
    return -1


def download(progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """
    分块下载模型（断点续传 + 哈希校验 + 进度回调）

    实现要点:
        1. 断点续传:先写 <model>.part，每块 flush + fsync；重启时从 .part 现有大小续传
        2. 服务器不支持 Range（返回 200 而非 206）时自动清空 .part 从头下载
        3. 流式写盘（每次 1MB 读响应），即使全量响应也不爆内存
        4. 校验通过后 os.replace 原子落盘；校验失败删除 .part，绝不留脏文件
        5. 任何失败都返回中文原因，禁止静默

    :param progress_cb: 进度回调 cb(已下载字节数, 总字节数)；总大小未知时第二参数为 -1
    :return: {"ok": bool, "message": str, "error_type": str, "model_file": str, "size_mb": float}
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    model_file = os.path.join(model_dir, MODEL_FILENAME)
    part_file = model_file + PART_SUFFIX

    url = str(cfg.get("asr_model_url") or "").strip()
    if not url:
        return {
            "ok": False,
            "error_type": "config",
            "message": "未配置模型下载地址（asr_model_url 为空），请先在配置中心填写下载源 URL",
            "model_file": model_file,
            "size_mb": 0.0,
        }

    # 已存在且哈希校验通过 → 不重复下载
    if os.path.isfile(model_file):
        sha_expected = str(cfg.get("asr_model_sha256") or "").strip().lower()
        if not sha_expected or _sha256_of_file(model_file).lower() == sha_expected:
            size_mb = round(os.path.getsize(model_file) / (1024.0 * 1024.0), 1)
            return {
                "ok": True,
                "error_type": "",
                "message": f"模型已存在，无需重复下载（{size_mb} MB）",
                "model_file": model_file,
                "size_mb": size_mb,
            }

    try:
        os.makedirs(model_dir, exist_ok=True)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "mkdir",
            "message": f"创建模型目录失败:{model_dir}，原因:{e}",
            "model_file": model_file,
            "size_mb": 0.0,
        }

    # 兜底值与 media_reader.MEDIA_DEFAULTS["asr_chunk_size_mb"] 保持一致（4），避免配置缺键时两处口径不一
    chunk_mb = max(1, int(cfg.get("asr_chunk_size_mb", 4) or 4))
    chunk_bytes = chunk_mb * 1024 * 1024
    timeout = max(5, int(cfg.get("asr_download_timeout", 60) or 60))
    total_bytes = _probe_remote_size(url, timeout)

    guard = 0
    while True:
        guard += 1
        if guard > 200000:
            return {
                "ok": False,
                "error_type": "loop",
                "message": "下载循环异常中止（分块次数超上限），请检查下载源是否持续返回异常响应",
                "model_file": model_file,
                "size_mb": 0.0,
            }
        downloaded = os.path.getsize(part_file) if os.path.isfile(part_file) else 0
        if total_bytes > 0 and downloaded >= total_bytes:
            break
        if total_bytes > 0:
            end = downloaded + chunk_bytes - 1
            if end > total_bytes - 1:
                end = total_bytes - 1
            req = urllib.request.Request(
                url,
                headers={
                    "Range": f"bytes={downloaded}-{end}",
                    "User-Agent": "AI-GZT/asr_manager",
                },
            )
        else:
            # 总大小未知（服务器既不给 Content-Length 也不给 Content-Range）时必须不带 Range:
            # chunk_bytes 有上限，带 Range 只会拿回一块（如 8MB），拼出来必然是残缺文件，
            # 且未配置 asr_model_sha256 时无哈希兜底，会把坏文件当成完整模型落盘。
            # 改为不带 Range 直接要全量，响应仍按 1MB 流式写盘，不会爆内存。
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "AI-GZT/asr_manager"},
            )
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            return {
                "ok": False,
                "error_type": "http",
                "message": f"下载请求被拒绝（HTTP {e.code}）:{e.reason}；已下载 {round(downloaded / 1048576.0, 1)} MB 已保留，可稍后重试续传",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }
        except urllib.error.URLError as e:
            return {
                "ok": False,
                "error_type": "network",
                "message": f"网络连接失败:{e.reason}；已下载 {round(downloaded / 1048576.0, 1)} MB 已保留，可稍后重试续传",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }
        except Exception as e:
            return {
                "ok": False,
                "error_type": "network",
                "message": f"下载异常:{e}；已下载 {round(downloaded / 1048576.0, 1)} MB 已保留，可稍后重试续传",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }

        try:
            with resp:
                code = resp.getcode()
                # 服务器忽略 Range 直接回全量:清空 .part 从头写，避免拼接出损坏文件
                if code == 200 and downloaded > 0:
                    print("⚠️ [asr_manager] 服务器不支持断点续传（返回 200），清空临时文件后从头下载")
                    _safe_remove(part_file)
                    continue
                mode = "ab" if downloaded > 0 else "wb"
                written = downloaded
                with open(part_file, mode) as f:
                    while True:
                        block = resp.read(1024 * 1024)
                        if not block:
                            break
                        f.write(block)
                        written += len(block)
                        if progress_cb:
                            try:
                                progress_cb(written, total_bytes)
                            except Exception as cb_err:
                                print(f"⚠️ [asr_manager] 进度回调异常（已忽略，不影响下载）: {cb_err}")
                    f.flush()
                    os.fsync(f.fileno())
        except OSError as e:
            return {
                "ok": False,
                "error_type": "disk",
                "message": f"写入磁盘失败:{e}（常见原因为磁盘空间不足或无写入权限）",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }
        except Exception as e:
            return {
                "ok": False,
                "error_type": "write",
                "message": f"下载写入异常:{e}；已下载 {round(downloaded / 1048576.0, 1)} MB 已保留，可稍后重试续传",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }

        # 总大小未知:上面已改为不带 Range 的全量请求，本轮响应写完即文件完整，
        # 此时 break 不会落残缺文件（若 .part 有残留，上面的 code==200 分支会先清空重下）。
        if total_bytes <= 0:
            break

    part_size = os.path.getsize(part_file) if os.path.isfile(part_file) else 0
    if part_size <= 0:
        return {
            "ok": False,
            "error_type": "empty",
            "message": "下载完成但文件为空，请检查下载源是否为有效的模型文件地址",
            "model_file": model_file,
            "size_mb": 0.0,
        }
    if total_bytes > 0 and part_size != total_bytes:
        return {
            "ok": False,
            "error_type": "incomplete",
            "message": f"下载不完整:已获取 {part_size} 字节，期望 {total_bytes} 字节；临时文件已保留，可重试续传",
            "model_file": model_file,
            "size_mb": round(part_size / 1048576.0, 1),
        }

    # 哈希校验（配置了期望哈希才校验；未配置则计算实际值写入 version 文件并提示回填）
    sha_expected = str(cfg.get("asr_model_sha256") or "").strip().lower()
    try:
        sha_actual = _sha256_of_file(part_file).lower()
    except Exception as e:
        _safe_remove(part_file)
        return {
            "ok": False,
            "error_type": "checksum",
            "message": f"计算文件哈希失败:{e}；已删除临时文件，请重试",
            "model_file": model_file,
            "size_mb": 0.0,
        }
    sha_note = ""
    if sha_expected:
        if sha_actual != sha_expected:
            _safe_remove(part_file)
            return {
                "ok": False,
                "error_type": "checksum",
                "message": f"哈希校验不通过:期望 {sha_expected[:16]}…，实际 {sha_actual[:16]}…；已删除损坏文件，请重新下载（若下载源稳定仍失败，请核对 asr_model_sha256 配置）",
                "model_file": model_file,
                "size_mb": 0.0,
            }
    else:
        sha_note = f"未配置校验哈希，已计算实际值 {sha_actual}，建议回填 asr_model_sha256"

    # 原子落盘:.part → model.pt
    try:
        os.replace(part_file, model_file)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "rename",
            "message": f"重命名模型文件失败:{e}（临时文件 {part_file} 已保留）",
            "model_file": model_file,
            "size_mb": 0.0,
        }

    # 写入 version 文件（记录实际 sha256，供 status() 展示，也便于回填 asr_model_sha256）
    try:
        _ver_path = os.path.join(os.path.dirname(model_file), VERSION_FILENAME)
        with open(_ver_path, "w", encoding="utf-8") as vf:
            vf.write(sha_actual)
    except Exception as e:
        print(f"⚠️ [asr_manager] 写入版本文件失败（不影响模型可用）: {e}")

    size_mb = round(os.path.getsize(model_file) / (1024.0 * 1024.0), 1)
    _done_msg = f"模型下载完成:{model_file}（{size_mb} MB）"
    if sha_note:
        _done_msg = f"{_done_msg}；{sha_note}"
    return {
        "ok": True,
        "error_type": "",
        "message": _done_msg,
        "model_file": model_file,
        "size_mb": size_mb,
        "sha256_actual": sha_actual,
    }


def remove() -> Dict[str, Any]:
    """
    删除模型文件（模型不存在时返回「无模型可删」，不是异常）

    :return: {"ok": bool, "removed": list[str], "failed": list[str], "message": str}
    """
    cfg = _cfg()
    model_dir = _resolve_model_dir(cfg)
    model_file = os.path.join(model_dir, MODEL_FILENAME)
    part_file = model_file + PART_SUFFIX
    vad_dir = os.path.join(model_dir, VAD_DIRNAME)

    targets = [model_file, part_file, vad_dir]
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