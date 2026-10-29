# -*- coding: utf-8 -*-
"""
通用下载组件（PACK-SLIM-001 阶段 B）

职责:
    1. download_one()     单文件分块下载:断点续传 + Range 回退 + 流式写盘 + 原子替换 + 容差校验 + 进度回调
    2. probe_remote_size() HEAD 优先、GET Range 兜底探测远端总大小
    3. sha256_of_file()   分块计算文件 sha256，避免大文件一次性载入内存
    4. download_item()    清单项分发入口:按 item["mode"] 走 file / archive 两种落盘路径

来源说明（纯搬迁，业务逻辑一字未改）:
    download_one / probe_remote_size / sha256_of_file 均原样来自 asr_manager.py
    （AUDIO-READ-001 阶段 2B-2 已真机实测的稳定实现），仅去掉下划线前缀作为公开 API。
    搬迁时一并带上被它们依赖的模块级常量与小工具，保证行为逐字一致；
    日志前缀按模块名更新为 [download_manager]，便于排查时区分来源，不涉及逻辑变更。

铁律:
    - 不引入任何第三方依赖，zipfile / hashlib / os / shutil 均为标准库
    - 任何失败都返回 {"ok": False, "message": "<中文原因>"}，禁止静默失败
    - archive 模式必须按成员名精确提取，禁止 extractall（防 zip 路径穿越）
"""
import hashlib
import os
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from typing import Any, Callable, Dict, Optional

# ==================== 模块常量（与 asr_manager 对齐，供搬迁函数原样使用） ====================
# 断点续传临时文件后缀:下载中写 <file>.part，校验通过后 os.replace 原子落盘
PART_SUFFIX = ".part"
# 字节校验容差:实际字节 < 期望 × 0.99 判失败（禁止用 != 严格相等）
SIZE_TOLERANCE_RATIO = 0.99
# 下载超时与分块:
#   阶段 C-1:原硬编码 timeout=60 / chunk=4MB 在 68KB/s 慢网下单块需约 60.2s，必然超时并反复回退重置；
#             当时改为 1MB 块 + 180s 超时，已真机跑通。
#   阶段 G:1MB 块在 110MB 的 ffmpeg 上意味着约 115 次请求，而原实现每次 urlopen 都新建 TCP/TLS
#           （实测单次握手约 1.09s，开销占大头）→ 分块放大到 8MB（115 次 → 约 15 次）。
#           8MB 块在 34KB/s 极慢网下需约 240s，故超时同步 180s → 300s（留 1.25 倍余量）。
# 禁止硬编码，统一走常量。
DEFAULT_DOWNLOAD_TIMEOUT = 300
DEFAULT_CHUNK_BYTES = 8 * 1024 * 1024
# 以下两个是 asr 业务默认值:download_one 内部按「文件名 == MODEL_FILENAME」判定
# 是否读 asr_model_sha256 做哈希校验、是否写 version.txt。
# 保留它们是为了让 asr_manager 的调用行为逐字不变；阶段 C 引入 ffmpeg / embedding 清单后，
# 再按清单项参数化，不在本轮扩大改动面。
MODEL_FILENAME = "model.int8.onnx"
VERSION_FILENAME = "version.txt"

# ==================== 清单常量（阶段 C 填真实 URL，本轮留空壳） ====================
# 结构约定（写清单时按此填）:
#   key   -> 逻辑标识（如 "ffmpeg" / "embedding"）
#   value -> {
#       "mode": "file" | "archive",
#       "filename": 落盘文件名（file 模式）/ 临时包文件名（archive 模式）,
#       "url": 下载地址,
#       "expected_size": 期望字节数（<=0 表示不校验大小）,
#       # 仅 archive 模式需要（列表，每项 {"zip_path": 包内成员路径, "dest": 落盘文件名}）:
#       "members": [ {"zip_path": "...", "dest": "..."}, ... ],
#   }
#
# 阶段 C-1 已填入实测可访问的真实地址（探测记录见
# 项目文档/打包瘦身/PACK-SLIM-001-阶段C-执行步骤.md）:
#   - ffmpeg:锁定版本 zip，HEAD 200 / 114768076 字节。
#            故意用「版本号写死在 URL 与 members 里」的固定包，不用 ffmpeg-release-essentials.zip:
#            后者是滚动版，上游一升版（如 9.0.2 → 9.1）包内目录名就变，members 立刻失配报「未找到成员」。
#   - gte-small-zh:ModelScope 直链，HEAD 200 / 60535615 字节（与本地真实文件完全一致）。
TOOL_MANIFESTS: Dict[str, Dict[str, Any]] = {
    "ffmpeg": {
        "name": "ffmpeg",
        "mode": "archive",
        "url": "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.0.2-essentials_build.zip",
        "expected_size": 114768076,
        "sha256": None,
        "members": [
            {"zip_path": "ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe", "dest": "ffmpeg.exe"},
            {"zip_path": "ffmpeg-9.0.2-essentials_build/bin/ffprobe.exe", "dest": "ffprobe.exe"},
        ],
    },
    "gte-small-zh": {
        "name": "gte-small-zh",
        "mode": "file",
        "filename": "pytorch_model.bin",
        "url": "https://www.modelscope.cn/api/v1/models/iic/nlp_gte_sentence-embedding_chinese-small/repo?Revision=master&FilePath=pytorch_model.bin",
        "expected_size": 60535615,
        "sha256": None,
    },
}


def sha256_of_file(path: str, block_bytes: int = 1024 * 1024) -> str:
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


def probe_remote_size(url: str, timeout: int) -> int:
    """
    探测远端文件总大小（HEAD 优先，失败退化 GET Range: bytes=0-0）

    :param url: 下载地址
    :param timeout: 超时（秒）
    :return: 总字节数；无法确定时返回 -1（不阻断下载，按流式一次性写完）
    """
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AI-GZT/download_manager"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            length = resp.headers.get("Content-Length")
            if length and str(length).isdigit() and int(length) > 0:
                return int(length)
    except Exception as e:
        print(f"⚠️ [download_manager] HEAD 探测总大小失败，尝试 Range 探测: {e}")
    try:
        req = urllib.request.Request(
            url,
            headers={"Range": "bytes=0-0", "User-Agent": "AI-GZT/download_manager"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_range = resp.headers.get("Content-Range") or ""
            # 形如:bytes 0-0/123456789
            if "/" in content_range:
                tail = content_range.rsplit("/", 1)[-1].strip()
                if tail.isdigit() and int(tail) > 0:
                    return int(tail)
    except Exception as e:
        print(f"⚠️ [download_manager] Range 探测总大小失败，按未知大小处理: {e}")
    return -1


def _safe_remove(path: str) -> bool:
    """安全删除单文件/目录;失败只打印不抛异常（供校验失败时清理脏文件）"""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
        return True
    except Exception as e:
        print(f"⚠️ [download_manager] 清理失败 {path}: {e}")
        return False


def _cfg() -> Dict[str, Any]:
    """
    读取媒体配置（延迟导入 media_reader，规避循环导入）

    说明:download_one 需要从配置中心取 asr_model_sha256（仅主模型哈希校验用）。
    延迟导入是为了避免 media_reader → asr_manager → download_manager 的导入环。
    """
    try:
        import media_reader
        return media_reader.get_media_config()
    except Exception as e:
        print(f"⚠️ [download_manager] 读取媒体配置失败，使用空配置: {e}")
        return {}


# ==================== HTTP 传输层（阶段 G:连接复用 + 自动降级） ====================
# 目的:原实现每块都 urllib.request.urlopen，等于每块重新做一次 TCP/TLS 握手。
#       110MB 按 1MB 分块就是 115 次握手，是「下载慢」的主因之一。
# 做法:用 requests.Session() 复用连接（keep-alive），配合 8MB 分块把请求数降到约 15 次。
# 铁律:
#   1. requests 不可用（未安装 / 导入异常 / Session 创建失败）时必须**自动回落**原 urllib 路径，
#      不允许因引入 requests 导致下载整体不可用；
#   2. 语义必须与原实现完全一致:206 续传 / 200 清空重下 / 流式读取 / 锁心跳 / fsync /
#      容差校验 / sha256 全部保留，error_type 也要映射回原取值（http / network / disk / …）。
# 惰性创建的会话对象（模块级单例）；None 表示 requests 不可用，走 urllib 回落
_SESSION = None
# 是否已尝试过创建会话（保证只探测一次，避免每次请求都走一遍 ImportError）
_SESSION_TRIED = False


def _get_session():
    """惰性创建 requests.Session（连接复用载体）；不可用时返回 None，调用方自动回落 urllib"""
    global _SESSION, _SESSION_TRIED
    if _SESSION_TRIED:
        return _SESSION
    _SESSION_TRIED = True
    try:
        import requests  # 局部导入:未安装时抛 ImportError，由下方捕获后降级
        s = requests.Session()
        s.headers.update({
            "User-Agent": "AI-GZT/download_manager",
            # 关键:禁止传输层压缩。原 urllib 实现从不自动解压，
            # 若 requests 把 gzip 解掉，写盘字节会与远端真实大小不符，
            # 容差校验（SIZE_TOLERANCE_RATIO）与 sha256 会集体失准。
            "Accept-Encoding": "identity",
        })
        _SESSION = s
        print("✅ [download_manager] 已启用连接复用（requests.Session）")
    except Exception as e:
        print(f"⚠️ [download_manager] requests 不可用，回落 urllib（功能不受影响，仅下载稍慢）: {e}")
        _SESSION = None
    return _SESSION


def _describe_requests_error(e: Exception) -> str:
    """把 requests 异常翻译成与原 urllib 分支同口径的中文原因（error_type 语义不丢）"""
    name = type(e).__name__
    if name in ("ConnectTimeout", "ReadTimeout", "Timeout"):
        return f"网络连接超时:{e}"
    if name in ("ConnectionError", "SSLError", "ProxyError", "ChunkedEncodingError"):
        return f"网络连接失败:{e}"
    return f"下载异常:{e}"


class _StreamReader:
    """统一的流式响应读取器:屏蔽 requests / urllib 两种实现的差异

    只暴露下载循环真正需要的能力，保证改造后原循环体可以逐字不动:
        status   —— HTTP 状态码（200 = 服务器忽略 Range 需清空重下 / 206 = 正常续传）
        read(n)  —— 读取至多 n 字节；返回空 bytes 表示流结束
        close()  —— 释放连接
        with ... —— 支持原有 `with resp:` 写法，退出时自动 close
    """
    __slots__ = ("_resp", "_is_requests", "status")

    def __init__(self, resp, is_requests: bool):
        self._resp = resp
        self._is_requests = is_requests
        if is_requests:
            self.status = int(getattr(resp, "status_code", 0) or 0)
        else:
            self.status = int(resp.getcode() or 0)

    def read(self, n: int) -> bytes:
        """按需读取至多 n 字节（流式，绝不一次性载入内存）"""
        if self._is_requests:
            # decode_content=False:保持「远端原始字节」语义，与 urllib 的 read 对齐
            raw = getattr(self._resp, "raw", None)
            if raw is not None:
                return raw.read(n, decode_content=False) or b""
            # 极端兜底:raw 不存在时退回 iter_content（仍为流式，不会爆内存）
            for chunk in self._resp.iter_content(chunk_size=n):
                return chunk or b""
            return b""
        return self._resp.read(n) or b""

    def close(self) -> None:
        """释放响应/连接；任何异常都吞掉，绝不干扰下载主流程"""
        try:
            self._resp.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _open_stream(url: str, range_header: str, timeout: int):
    """发起一次分块下载请求（优先 requests.Session 复用连接，失败自动回落 urllib）

    :param url: 下载地址
    :param range_header: Range 头（如 "bytes=0-8388607"）；空串表示请求全量
    :param timeout: 超时（秒）
    :return: (reader, err_type, err_msg)
             成功 → (reader, "", "")；失败 → (None, "http"/"network", <中文原因>)
    """
    sess = _get_session()
    if sess is not None:
        headers: Dict[str, str] = {}
        if range_header:
            headers["Range"] = range_header
        try:
            resp = sess.get(url, headers=headers, timeout=timeout, stream=True)
            code = int(resp.status_code or 0)
            if code >= 400:
                # 与原 urllib.error.HTTPError 分支保持同一 error_type 与文案口径
                reason = str(getattr(resp, "reason", "") or "")
                try:
                    resp.close()
                except Exception:
                    pass
                return None, "http", f"下载请求被拒绝（HTTP {code}）:{reason}"
            return _StreamReader(resp, True), "", ""
        except Exception as e:
            return None, "network", _describe_requests_error(e)

    # ---- 回落 urllib（阶段 C 已真机验证的原路径，逻辑逐字保留） ----
    hdrs = {"User-Agent": "AI-GZT/download_manager"}
    if range_header:
        hdrs["Range"] = range_header
    try:
        resp = urllib.request.urlopen(urllib.request.Request(url, headers=hdrs), timeout=timeout)
        return _StreamReader(resp, False), "", ""
    except urllib.error.HTTPError as e:
        return None, "http", f"下载请求被拒绝（HTTP {e.code}）:{e.reason}"
    except urllib.error.URLError as e:
        return None, "network", f"网络连接失败:{e.reason}"
    except Exception as e:
        return None, "network", f"下载异常:{e}"


def _download_one_impl(dest_file: str, url: str, expected_size: int, timeout: int,
                     chunk_bytes: int, progress_cb: Optional[Callable[[int, int], None]] = None,
                     base_done: int = 0, total_all: int = 0,
                     lock_path: str = "") -> Dict[str, Any]:
    """
    单文件分块下载（断点续传 + 进度回调 + 字节容差校验）

    ⚠️ 本函数是内部实现，**调用方必须走 download_one()**（外层负责进程级互斥）。
       直接调用本函数会绕过锁，多进程并发写同一 .part 可能互锁。

    实现要点:
        1. 断点续传:先写 <file>.part，每块 flush + fsync；重启时从 .part 现有大小续传
        2. 服务器不支持 Range（返回 200 而非 206）时自动清空 .part 从头下载
        3. 流式写盘（每次 1MB 读响应），即使全量响应也不爆内存
        4. 校验通过后 os.replace 原子落盘；校验失败删除 .part，绝不留脏文件
        5. 任何失败都返回中文原因，禁止静默

    :param dest_file: 落盘目标文件绝对路径
    :param url: 下载地址
    :param expected_size: 期望字节数（<=0 表示不校验大小，回落探测远端大小）
    :param timeout: 超时（秒）
    :param chunk_bytes: 单次请求字节数（断点续传分块粒度）
    :param progress_cb: 进度回调 cb(已下载字节数, 总字节数)；总大小未知时第二参数为 -1
    :param base_done: 跨文件累计基线（多文件下载时前面文件已完成字节数）
    :param total_all: 全部文件总字节数（多文件进度百分比用；0 表示按单文件算）
    :return: {"ok": bool, "message": str, "error_type": str, "model_file": str, "size_mb": float}
    """
    cfg = _cfg()
    model_file = dest_file
    part_file = model_file + PART_SUFFIX

    # 已存在且字节达标 → 不重复下载（按 expected_size 容差判定，不再依赖 cfg 哈希）
    if os.path.isfile(model_file):
        got_bytes = 0
        try:
            got_bytes = os.path.getsize(model_file)
        except Exception:
            got_bytes = 0
        if expected_size <= 0 or got_bytes >= int(expected_size * SIZE_TOLERANCE_RATIO):
            size_mb = round(got_bytes / (1024.0 * 1024.0), 1)
            return {
                "ok": True,
                "error_type": "",
                "message": f"文件已存在，无需重复下载（{size_mb} MB）",
                "model_file": model_file,
                "size_mb": size_mb,
            }

    model_dir = os.path.dirname(model_file) or "."
    try:
        os.makedirs(model_dir, exist_ok=True)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "mkdir",
            "message": f"创建目录失败:{model_dir}，原因:{e}",
            "model_file": model_file,
            "size_mb": 0.0,
        }

    chunk_bytes = max(1024, int(chunk_bytes))
    timeout = max(5, int(timeout))
    # 期望字节优先（清单内置，实测已核实），探测仅作 expected_size 缺失时兜底
    total_bytes = int(expected_size) if int(expected_size) > 0 else probe_remote_size(url, timeout)

    # 锁心跳起点（阶段 C-2）:进入下载循环前记录当前时间，满 30 秒就触发首次 os.utime 刷新锁 mtime
    _last_hb = time.time()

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
        # 阶段 G:统一算出 Range 头（空串 = 请求全量），由 _open_stream 决定用
        # requests.Session 复用连接还是回落 urllib，下载循环本身不再关心传输实现。
        range_header = ""
        if total_bytes > 0:
            end = downloaded + chunk_bytes - 1
            if end > total_bytes - 1:
                end = total_bytes - 1
            range_header = f"bytes={downloaded}-{end}"
        # 总大小未知（服务器既不给 Content-Length 也不给 Content-Range）时必须不带 Range:
        # chunk_bytes 有上限，带 Range 只会拿回一块（如 8MB），拼出来必然是残缺文件，
        # 且未配置校验哈希时无哈希兜底，会把坏文件当成完整文件落盘。
        # 改为不带 Range 直接要全量，响应仍按 1MB 流式写盘，不会爆内存。
        resp, _err_type, _err_msg = _open_stream(url, range_header, timeout)
        if resp is None:
            return {
                "ok": False,
                "error_type": _err_type or "network",
                "message": f"{_err_msg}；已下载 {round(downloaded / 1048576.0, 1)} MB 已保留，可稍后重试续传",
                "model_file": model_file,
                "size_mb": round(downloaded / 1048576.0, 1),
            }

        try:
            with resp:
                # 阶段 G:统一走 _StreamReader.status（requests / urllib 两种实现均已归一）
                code = resp.status
                # 服务器忽略 Range 直接回全量:清空 .part 从头写，避免拼接出损坏文件
                if code == 200 and downloaded > 0:
                    print("⚠️ [download_manager] 服务器不支持断点续传（返回 200），清空临时文件后从头下载")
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
                        # 锁心跳（阶段 C-2）:慢网大文件下载时长可能远超 LOCK_STALE_SECONDS(1800s)，
                        # 不定期刷新锁 mtime 会被其他进程误判僵尸锁并删除 → 两进程并写同一 .part 互锁。
                        # 每 30 秒刷一次（远小于阈值，留 60 倍余量）；失败静默忽略，绝不中断下载。
                        if lock_path:
                            _now_hb = time.time()
                            if _now_hb - _last_hb >= LOCK_HEARTBEAT_SECONDS:
                                try:
                                    os.utime(lock_path, None)
                                except Exception:
                                    pass
                                _last_hb = _now_hb
                        if progress_cb:
                            try:
                                # 上报全局累计进度（跨文件连续），total_all 为全部文件总字节
                                progress_cb(base_done + written,
                                            total_all if total_all > 0 else total_bytes)
                            except Exception as cb_err:
                                print(f"⚠️ [download_manager] 进度回调异常（已忽略，不影响下载）: {cb_err}")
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
            "message": "下载完成但文件为空，请检查下载源是否为有效的文件地址",
            "model_file": model_file,
            "size_mb": 0.0,
        }
    # 容差校验（实际 < 期望 × 0.99 才判失败），禁止用 != 严格相等（2A-1 教训）
    if expected_size > 0 and part_size < int(int(expected_size) * SIZE_TOLERANCE_RATIO):
        return {
            "ok": False,
            "error_type": "incomplete",
            "message": f"下载不完整:已获取 {part_size} 字节，期望约 {expected_size} 字节；临时文件已保留，可重试续传",
            "model_file": model_file,
            "size_mb": round(part_size / 1048576.0, 1),
        }

    # 哈希校验:仅对主模型（MODEL_FILENAME）生效。
    # 关键原因:asr_model_sha256 是**主模型**的哈希，若对 tokens.txt 也套用必然失败，
    #          会导致词表永远下载失败、installed 恒为 False。
    #          故非主模型一律跳过哈希，只做上面的字节容差校验。
    sha_expected = ""
    if os.path.basename(model_file) == MODEL_FILENAME:
        sha_expected = str(cfg.get("asr_model_sha256") or "").strip().lower()
    try:
        sha_actual = sha256_of_file(part_file).lower()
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

    # 原子落盘:.part → 正式文件
    try:
        os.replace(part_file, model_file)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "rename",
            "message": f"重命名文件失败:{e}（临时文件 {part_file} 已保留）",
            "model_file": model_file,
            "size_mb": 0.0,
        }

    # 写入 version 文件（记录实际 sha256，供 status() 展示，也便于回填 asr_model_sha256）
    # 仅主模型写 version.txt，其他文件不覆盖，避免互相冲掉
    if os.path.basename(model_file) == MODEL_FILENAME:
        try:
            _ver_path = os.path.join(os.path.dirname(model_file), VERSION_FILENAME)
            with open(_ver_path, "w", encoding="utf-8") as vf:
                vf.write(sha_actual)
        except Exception as e:
            print(f"⚠️ [download_manager] 写入版本文件失败（不影响文件可用）: {e}")

    size_mb = round(os.path.getsize(model_file) / (1024.0 * 1024.0), 1)
    _done_msg = f"下载完成:{model_file}（{size_mb} MB）"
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


# ==================== 进程级互斥包装（防止多进程并发写同一 .part 互锁） ====================
# 背景（阶段 C-1 实测暴露）:后台任务机制曾把同一条下载命令启动成两个 python 进程，
#   两进程同写一份 <file>.part，因无互斥而抢同一文件句柄，卡死在 3MB 不再增长。
#   阶段 D 前端下载卡片上线后，用户连点两次「下载」会重演同一卡死。
# 方案:以 <file>.part.lock 作为进程级锁（O_CREAT|O_EXCL 原子抢占），
#   抢不到立即返回明确失败（不阻塞等待）；锁超 30 分钟视为僵尸锁，清理后重抢一次。
LOCK_SUFFIX = ".lock"
LOCK_STALE_SECONDS = 1800  # 锁文件超过 30 分钟视为僵尸锁（114MB 慢网可能超 10 分钟，避免误清活锁）
# 锁心跳间隔（阶段 C-2）:慢网大文件（如 228MB ASR 模型）下载时长可能远超 LOCK_STALE_SECONDS(1800s)，
# 期间若不适时刷新锁 mtime，其他进程会误判僵尸锁并删除 → 两进程并写同一 .part 互锁。
# 30 秒刷一次远小于阈值（留 60 倍余量）；心跳失败静默忽略，绝不中断下载。
LOCK_HEARTBEAT_SECONDS = 30


def _try_acquire_lock(lock_path: str) -> bool:
    """
    尝试以原子方式抢占锁文件（O_CREAT|O_EXCL 保证并发下只有一个进程能成功）

    抢不到时做一次僵尸锁判定:mtime 超过 LOCK_STALE_SECONDS 视为持有者已死，
    删除后重抢一次；仍抢不到则放弃（不阻塞等待）。

    :param lock_path: 锁文件绝对路径
    :return: True=拿到锁 / False=已有其他进程持有或异常
    """
    def _create() -> None:
        # O_EXCL:文件已存在则抛 FileExistsError，这是抢锁失败的唯一信号
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            # 写入持有者 pid + 时间戳，便于人工排查是哪个进程占着锁
            os.write(fd, f"{os.getpid()} {time.time()}".encode("utf-8"))
        finally:
            os.close(fd)

    try:
        _create()
        return True
    except FileExistsError:
        pass
    except Exception as e:
        print(f"⚠️ [download_manager] 创建锁文件异常（按抢锁失败处理）: {e}")
        return False

    # 僵尸锁判定:持有者可能已崩溃/被强杀，锁文件却留在盘上
    try:
        age = time.time() - os.path.getmtime(lock_path)
    except Exception as e:
        print(f"⚠️ [download_manager] 僵尸锁判定异常（按抢锁失败处理）: {e}")
        return False
    if age <= LOCK_STALE_SECONDS:
        return False
    print(f"⚠️ [download_manager] 发现僵尸锁（已 {int(age)} 秒未释放），清理后重试: {lock_path}")
    _safe_remove(lock_path)
    try:
        _create()
        return True
    except Exception as e:
        print(f"⚠️ [download_manager] 僵尸锁清理后仍无法抢锁: {e}")
        return False


def download_one(dest_file: str, url: str, expected_size: int, timeout: int,
                 chunk_bytes: int, progress_cb: Optional[Callable[[int, int], None]] = None,
                 base_done: int = 0, total_all: int = 0) -> Dict[str, Any]:
    """
    单文件分块下载（公开 API）:进程级互斥 + 转调 _download_one_impl

    互斥目的（防止多进程并发写同一 .part 互锁）:
        实测曾有同一命令被启动成两个进程，同写一份 <file>.part 抢同一文件句柄，
        卡死在 3MB 不再增长。本层以 <file>.part.lock 独占，保证同一目标文件
        同一时刻只有一个下载者。

    行为约定:
        1. 抢锁失败立即返回 ok=False，**不阻塞等待**（前端提示稍后再试即可）
        2. 无论成功/失败/异常，finally 必删锁文件，绝不留僵尸锁
        3. 参数与 _download_one_impl 完全一致，调用方无需任何改动
    """
    try:
        # 锁文件与目标文件同目录，必须先确保目录存在（impl 内部才 makedirs）
        os.makedirs(os.path.dirname(os.path.abspath(dest_file)) or ".", exist_ok=True)
    except Exception as e:
        return {
            "ok": False,
            "error_type": "mkdir",
            "message": f"创建目录失败:{dest_file}，原因:{e}",
            "model_file": dest_file,
            "size_mb": 0.0,
        }

    # 锁路径用 abspath 归一化，避免不同相对写法算出不同锁而互斥失效
    lock_path = os.path.abspath(dest_file) + PART_SUFFIX + LOCK_SUFFIX
    if not _try_acquire_lock(lock_path):
        return {
            "ok": False,
            "error_type": "locked",
            "message": "已有下载进程在运行，请稍后再试",
            "model_file": dest_file,
            "size_mb": 0.0,
        }
    try:
        # 阶段 C-2:把锁路径透传进 impl，供下载循环内定期 os.utime 刷新锁 mtime（心跳）
        return _download_one_impl(dest_file, url, expected_size, timeout, chunk_bytes,
                                  progress_cb, base_done, total_all, lock_path)
    finally:
        # 释放锁:成功、失败、抛异常都必须清理，否则后续下载被永久挡住
        _safe_remove(lock_path)


# ==================== 清单项分发入口（file / archive 两种模式） ====================
_BSLASH = chr(92)


def _safe_member_path(name) -> Optional[str]:
    """校验 zip 成员路径 / 目标落盘路径是否安全（防 zip slip 路径穿越）

    拒绝情形（任一命中即返回 None）:
        1. 空值或纯空白
        2. 绝对路径（以 / 或反斜杠开头、X: 盘符形式）
        3. 规范化后含 .. 段（路径穿越）
        4. 规范化后含空段或 . 段（连续分隔符 / 冗余点段）
    :param name: 待校验路径
    :return: 规范化后的相对路径（统一 / 分隔）；不安全返回 None
    """
    if name is None:
        return None
    raw = str(name).strip()
    if not raw:
        return None
    # 第 1 层:统一分隔符（单反斜杠也必须规范化——历史缺陷根源就在此）
    s = raw.replace(_BSLASH, "/")
    if s.startswith("/"):
        return None
    # Windows 盘符形式（C:/xxx、C:xxx）同样视为绝对路径
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        return None
    # 第 2 层:段级拒绝（不过滤，直接拦）
    parts = s.split("/")
    for p in parts:
        if p == "" or p == "." or p == "..":
            return None
    return "/".join(parts)


def download_item(item: Dict[str, Any], dest_dir: str,
                  progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """
    清单项分发入口:按 item["mode"] 走 file / archive 两种落盘路径

    :param item: 清单项字典（结构见本文件顶部 TOOL_MANIFESTS 注释）
    :param dest_dir: 目标目录（不存在会自动创建）
    :param progress_cb: 进度回调 cb(已下载字节, 总字节)
    :return: {"ok": bool, "message": str, "files": list[str]}
    """
    try:
        if not isinstance(item, dict):
            return {"ok": False, "message": "清单项格式错误（必须是字典）", "files": []}
        mode = str(item.get("mode") or "").strip().lower()
        name = str(item.get("name") or item.get("filename") or "未命名项")
        if mode not in ("file", "archive"):
            return {"ok": False,
                    "message": f"{name}:未知 mode {mode!r}（仅支持 file / archive）",
                    "files": []}
        dest_dir = os.path.abspath(dest_dir)
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except Exception as e:
            return {"ok": False, "message": f"{name}:创建目标目录失败 {dest_dir}，原因:{e}", "files": []}
        if mode == "file":
            return _download_item_file(item, dest_dir, name, progress_cb)
        return _download_item_archive(item, dest_dir, name, progress_cb)
    except Exception as e:
        # 兜底:任何未预期异常都转成明确失败结果，绝不向上抛
        return {"ok": False, "message": f"清单项处理异常:{e}", "files": []}


def _download_item_file(item: Dict[str, Any], dest_dir: str, name: str,
                        progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """file 模式:单文件直接落到 dest_dir/filename，可选 sha256 校验"""
    filename = str(item.get("filename") or "").strip()
    if not filename:
        return {"ok": False, "message": f"{name}:file 模式缺少 filename 字段", "files": []}
    safe_name = _safe_member_path(filename)
    if safe_name is None or "/" in safe_name:
        return {"ok": False,
                "message": f"{name}:filename 不合法（不允许路径分隔符或 ..）:{filename}",
                "files": []}
    url = str(item.get("url") or "").strip()
    if not url:
        return {"ok": False, "message": f"{name}:缺少 url 字段", "files": []}

    dest = os.path.join(dest_dir, safe_name)
    expected = int(item.get("expected_size") or 0)
    # 超时/分块统一走模块常量，禁止硬编码（慢网下单块 4MB 会必然超时）
    r = download_one(dest, url, expected, DEFAULT_DOWNLOAD_TIMEOUT, DEFAULT_CHUNK_BYTES, progress_cb)
    if not r.get("ok"):
        return {"ok": False, "message": f"{name}:{r.get('message') or '下载失败'}", "files": []}

    sha_expected = str(item.get("sha256") or "").strip().lower()
    if sha_expected:
        try:
            sha_actual = sha256_of_file(dest).lower()
        except Exception as e:
            return {"ok": False, "message": f"{name}:计算文件哈希失败:{e}", "files": []}
        if sha_actual != sha_expected:
            _safe_remove(dest)
            return {"ok": False,
                    "message": f"{name}:哈希校验不通过（期望 {sha_expected[:16]}…，实际 {sha_actual[:16]}…），已删除文件",
                    "files": []}
    return {"ok": True, "message": f"{name}:已落盘 {dest}", "files": [dest]}


def _download_item_archive(item: Dict[str, Any], dest_dir: str, name: str,
                           progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """
    archive 模式:下载 zip 临时包 → 按 members 精确提取成员 → 清理临时包

    安全要点（防 zip slip 路径穿越）:
        1. 成员 zip_path 必须经 _safe_member_path 校验（拒 .. / 绝对路径 / 盘符）
        2. 目标 dest 同样校验，且不允许再带子目录（只落 dest_dir 平铺）
        3. 禁止 extractall —— 只按清单指定成员逐个 read + write
        4. 临时包在 finally 中删除，无论成功失败都不留垃圾
    """
    url = str(item.get("url") or "").strip()
    if not url:
        return {"ok": False, "message": f"{name}:缺少 url 字段", "files": []}

    members = item.get("members") or []
    if not isinstance(members, list) or not members:
        return {"ok": False, "message": f"{name}:archive 模式缺少 members 列表", "files": []}

    # 先全部校验，任何一项不合法就整体拒绝（不留半成品）
    plan = []
    for m in members:
        if not isinstance(m, dict):
            return {"ok": False, "message": f"{name}:members 项格式错误（必须是字典）", "files": []}
        zip_path = _safe_member_path(m.get("zip_path"))
        dest_name = _safe_member_path(m.get("dest"))
        if zip_path is None:
            return {"ok": False,
                    "message": f"{name}:成员 zip_path 不安全（含 .. 或绝对路径）:{m.get('zip_path')!r}",
                    "files": []}
        if dest_name is None or "/" in dest_name:
            return {"ok": False,
                    "message": f"{name}:成员 dest 不安全或含路径分隔符:{m.get('dest')!r}",
                    "files": []}
        plan.append((zip_path, dest_name))

    tmp_zip = os.path.join(dest_dir, f"_tmp_{name}.zip")
    expected = int(item.get("expected_size") or 0)
    try:
        # 超时/分块统一走模块常量，禁止硬编码（慢网下单块 4MB 会必然超时）
        r = download_one(tmp_zip, url, expected, DEFAULT_DOWNLOAD_TIMEOUT, DEFAULT_CHUNK_BYTES, progress_cb)
        if not r.get("ok"):
            return {"ok": False, "message": f"{name}:{r.get('message') or '压缩包下载失败'}", "files": []}

        written = []
        try:
            with zipfile.ZipFile(tmp_zip) as zf:
                names = set(zf.namelist())
                for zip_path, dest_name in plan:
                    if zip_path not in names:
                        return {"ok": False,
                                "message": f"{name}:压缩包内未找到成员 {zip_path}",
                                "files": written}
                    dest_path = os.path.join(dest_dir, dest_name)
                    # 第 3 层:落盘前二次校验（normpath 后必须仍在 dest_dir 内）
                    base_abs = os.path.abspath(dest_dir)
                    final_abs = os.path.abspath(os.path.normpath(dest_path))
                    if not (final_abs == base_abs or final_abs.startswith(base_abs + os.sep)):
                        return {"ok": False,
                                "message": f"{name}:成员 {zip_path} 解析后越出目标目录，已拒绝",
                                "files": written}
                    try:
                        with zf.open(zip_path) as src, open(dest_path, "wb") as out:
                            shutil.copyfileobj(src, out, 1024 * 1024)
                    except Exception as e:
                        _safe_remove(dest_path)
                        return {"ok": False,
                                "message": f"{name}:提取成员 {zip_path} 失败:{e}",
                                "files": written}
                    written.append(dest_path)
        except zipfile.BadZipFile as e:
            return {"ok": False, "message": f"{name}:压缩包损坏或格式不正确:{e}", "files": []}

        return {"ok": True,
                "message": f"{name}:已提取 {len(written)} 个文件到 {dest_dir}",
                "files": written}
    except Exception as e:
        return {"ok": False, "message": f"{name}:解压过程异常:{e}", "files": []}
    finally:
        # 无论成功、失败、异常，临时包都必须清理
        _safe_remove(tmp_zip)