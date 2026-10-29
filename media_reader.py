# -*- coding: utf-8 -*-
"""
媒体读取核心模块（read_media 工具的后端底座）

职责:
    1. 媒体参数读取:统一从 config.json 的 tool_output 节读取媒体参数，缺键用本模块默认值兜底
    2. 图片三级降级转码:像素级缩放 → 质量级降档 → 兜底只返元信息（永不截断像素、永不 OOM）
    3. 请求级媒体登记表:工具层登记像素，消息构造层取用后清空（供补插 user 多模态消息）
    4. 视频探测与抽帧接口（阶段B 实现，本阶段仅占位；ffmpeg 缺失时返回明确文字，绝不静默失败）

依赖:
    - PIL(Pillow):图片解码与缩放（项目已有依赖）
    - numpy:阶段B 帧差计算（向量化，比纯 PIL 快 10 倍以上）
    - ffmpeg/ffprobe:阶段B 视频抽帧（随包内置，缺失时明确提示）

铁律:
    - 纯新增文件，不修改 llm_client.image_to_base64（保护 chat 附件直传链路零回归）
    - 所有阈值来自配置，禁止硬编码魔法数字
    - 任何失败都必须抛出可读异常或返回带原因的结果，禁止静默失败
"""
import base64
import io
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

# 配置路径解析:与 llm_client.py / api_server.py 完全对齐（打包环境=EXE同级，开发环境=脚本所在目录）
if getattr(sys, "frozen", False):
    CONFIG_PATH = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

# 媒体参数默认值（config.json 的 tool_output 节缺键时兜底，与执行步骤文件第四章一致）
MEDIA_DEFAULTS: Dict[str, Any] = {
    # 图片参数（阶段A 使用）
    "media_image_max_edge": 1568,                   # 长边像素上限，超了等比缩放
    "media_image_max_size_mb": 1.0,                 # 单图体积上限（MB）
    "media_image_quality_steps": [85, 75, 60, 45],  # JPEG 质量逐档，达标即停
    "media_total_max_mb": 12.0,                     # 单次读取附件总体积红线（MB，011:与 video_total_max_mb 对齐为 12.0，避免高分辨率视频帧被二次裁剪）
    # 视频抽帧参数（阶段B 使用·五道闸门）
    "video_window_seconds": 30,                     # 默认时间窗（秒，FIX-VIDEO-DENSITY-010:60→30）
    "video_frames_per_second": 1.0,                 # 每秒抽帧数（FIX-VIDEO-DENSITY-010 新增，取代固定 interval 语义）
    "video_frame_interval": 10,                     # 抽帧间隔（秒，保留兼容旧调用）
    "video_max_frames": 30,                         # 最大帧数硬顶（FIX-VIDEO-DENSITY-010:8→30）
    "video_min_frames": 3,                          # 短窗口保底帧数（FIX-VIDEO-DENSITY-009）
    "video_start_tolerance": 0.5,                   # 起点超限容差（秒，FIX-VIDEO-DENSITY-009）
    "video_frame_max_edge": 1568,                   # 单帧长边上限（FIX-VIDEO-DENSITY-010:1024→1568，对齐截图）
    "video_frame_quality": 85,                      # JPEG 质量档（FIX-VIDEO-DENSITY-010 新增，对齐截图）
    "video_frame_max_kb": 350,                      # 单帧体积上限（KB，FIX-VIDEO-DENSITY-010:200→350）
    "video_total_max_mb": 12.0,                     # 帧附件总体积红线（MB，FIX-VIDEO-DENSITY-010:2.0→12.0）
    "video_token_budget": 100000,                   # token 预算（FIX-VIDEO-DENSITY-010 新增，帧数动态上限）
    "video_token_pixels_per_token": 750,            # 图片 token 估算:每 token 覆盖像素数（FIX-VIDEO-DENSITY-010-D 新增）
    "video_token_bytes_per_token": 200,             # 图片 token 估算:宽高缺失时的退化字节/token 系数（FIX-VIDEO-DENSITY-010-D 新增）
    "video_quality_floor_edge": 640,                # 质量下限:长边像素（FIX-VIDEO-DENSITY-010 新增，用户定档）
    "video_quality_floor_quality": 60,              # 质量下限:质量档（FIX-VIDEO-DENSITY-010 新增，用户定档）
    "video_black_frame_pix_th": 0.10,               # 坏帧（黑帧）亮度阈值（FIX-VIDEO-DENSITY-010 新增）
    "video_black_frame_min_dur": 0.1,               # 黑帧最短持续（秒，FIX-VIDEO-DENSITY-010 新增）
    # 停滞段分析参数（阶段B 使用）
    "static_scan_fps": 1.0,                         # 停滞扫描采样频率（每秒取帧数）
    "static_mad_threshold": 2.0,                    # 静止判定阈值（MAD）
    "static_min_duration": 3.0,                     # 最短静止时长（秒）
    "smart_sampling": True,                         # 抽帧是否跳过静止段
    "static_dominant_ratio": 0.95,                  # 静止占比超此值→降级文字+1帧代表帧
    # 音轨读取参数（AUDIO-READ-001 阶段 1 新增·零新增依赖，全部走统一配置中心）
    # 说明:这 6 项是全新键，用户 config.json 里不存在旧值，故不纳入 _LEGACY_MEDIA_MIGRATION
    "audio_enabled": True,                          # 音轨读取总开关（false → 退化为只按画面判断）
    "audio_sample_rate": 16000,                     # 采样率（ASR 硬要求 16kHz，现在就定好）
    "audio_channels": 1,                            # 声道（单声道足够语音识别，体积最小）
    "audio_silence_threshold": -30,                 # 静音判定阈值（dB，越接近 0 越严格）
    "audio_silence_min_duration": 0.5,              # 最短静音时长（秒，短于此不算静音段）
    "audio_keep_temp": False,                       # 是否保留临时音频（默认删，避免占盘）
    # 静止+有声段抽帧间隔（AUDIO-READ-001 阶段1 补充，用户定档 2 秒 1 帧）
    # 说明:静止画面本身无变化，1 秒 1 帧过密（50 秒视频 26 帧里 15 帧在静止区，token 约 5 万）；
    #      放宽到 2 秒 1 帧可降到 18 帧左右、token 约 3.5 万，信息不丢。
    #      设为 1.0 退化为旧行为；设为 <=0 表示不特殊处理，跟随 video_frames_per_second。
    #      全新键，用户 config.json 无旧值，故**不纳入 _LEGACY_MEDIA_MIGRATION**（加了会误迁移自定义值）。
    "audio_static_frame_interval": 2.0,             # 静止+有声段抽帧间隔（秒）
    # ===== 语音识别（ASR）模型管理参数（AUDIO-READ-001 阶段 3B 新增 / 阶段 2B-2 切换 ONNX）=====
    # 说明:以下各项均为全新键，用户 config.json 里不存在旧值，故不纳入 _LEGACY_MEDIA_MIGRATION。
    #      模型文件不随安装包分发，由 asr_manager 按需下载（主包体积不涨）；VAD 小文件已随安装包内置。
    # ✅ 可达性已实测（阶段 2B-2，Range: bytes=0-0 探测）:
    #      model.int8.onnx → HTTP 206，Content-Range: bytes 0-0/239233841
    #      tokens.txt      → HTTP 200，Content-Range: bytes 0-0/315894
    #    两源均能拿到总大小，断点续传与总量探测（HEAD → Range 降级）均可用，无需人工再确认。
    "asr_model_dir": "",                            # 模型目录（留空=自动解析；安装版<EXE目录>/models/asr/sensevoice-small，源码版<项目根>/models/asr/sensevoice-small）
    "asr_model_url": "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/model.int8.onnx",  # 主模型下载地址（int8 ONNX，实测 206 / 239,233,841 字节）
    "asr_tokens_url": "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/tokens.txt",  # 词表下载地址（实测 200 / 315,894 字节）
    "asr_model_sha256": "",                         # 期望的主模型 SHA256（留空=跳过校验；仅对主模型生效，词表不参与比对）
    "asr_chunk_size_mb": 4,                         # 分块下载大小（MB，每块 flush+fsync，断点续传以块为粒度）
    "asr_download_timeout": 60,                     # 单块下载超时（秒）
    "asr_auto_download": False,                     # 模型缺失时是否自动下载（默认关，由用户显式确认后再下）
    # 识别线程数（AUDIO-READ-001 阶段 2D 新增）
    # 说明:asr_engine.DEFAULT_NUM_THREADS 当前硬编码为 2，**尚不支持外部传参**；
    #      本轮先落配置键，待阶段 2E 给 asr_engine 加 num_threads 形参后接入，避免配置与实现脱节。
    "asr_num_threads": 2,
}


# 旧默认值软迁移表（FIX-VIDEO-DENSITY-010-F）:旧默认值 -> 新默认值
# 理由:老用户 config.json 里残留旧默认值时，其优先级高于 MEDIA_DEFAULTS，会把软件新默认值整批盖住
#      （升级覆盖安装不会替换已有 config.json）。仅迁移"当前生效值恰好等于旧默认值"的项，
#      用户自定义过的值一律不动；且只在内存中替换，**不写回 config.json**（零副作用、不改用户文件）。
#      数值比较统一转 float，兼容 2 与 2.0、字符串 "60" 与整数 60。
_LEGACY_MEDIA_MIGRATION: Dict[str, Tuple[Any, Any]] = {
    "video_window_seconds": (60, 30),
    "video_max_frames": (8, 30),
    "video_frame_max_edge": (1024, 1568),
    "video_frame_max_kb": (200, 350),
    "video_total_max_mb": (2, 12.0),
    "media_total_max_mb": (2.0, 12.0),
}


def _load_raw_config() -> Dict[str, Any]:
    """读取 config.json 原始内容;任何异常都返回空字典，不阻断主流程"""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception as e:
        print(f"⚠️ [media_reader] 读取配置失败，使用默认值: {e}")
        return {}


def get_media_config() -> Dict[str, Any]:
    """
    媒体参数统一读取入口

    数据来源优先级:config.json 的 tool_output 节 > 本模块 MEDIA_DEFAULTS 兜底
    :return: 已补全全部默认键的媒体参数字典
    """
    cfg = dict(MEDIA_DEFAULTS)
    raw = _load_raw_config()
    tool_output = raw.get("tool_output") or {}
    for key in MEDIA_DEFAULTS.keys():
        value = tool_output.get(key)
        if value is not None and value != "":
            cfg[key] = value

    # 旧默认值软迁移（FIX-VIDEO-DENSITY-010-F）
    # 覆盖升级场景:llm_client 只在 config.json 不存在时才用 example 生成，老用户旧文件原样保留，
    # 不迁移则 30 帧 / 1568 长边 / 350KB / 12MB / 30s 窗口全部被旧值压住（等于白改）。
    # 只改写"等于旧默认值"的键，用户改过的值（如 video_max_frames=25）原样保留。
    for _mig_key, (_old_val, _new_val) in _LEGACY_MEDIA_MIGRATION.items():
        try:
            if _mig_key in cfg and float(cfg[_mig_key]) == float(_old_val):
                cfg[_mig_key] = _new_val
        except (TypeError, ValueError):
            # 非数值（用户写成字符串描述等）不参与迁移，保持原样
            continue
    return cfg


# ==================== 请求级媒体登记表 ====================
# 用途:工具层读图/抽帧成功后登记像素，消息构造层一次性取用后清空（避免跨轮泄漏）
# 结构:[{"kind": "image" | "video_frame", "path": 文件路径, "b64": base64像素, "meta": 元信息}, ...]
_MEDIA_REGISTRY: List[Dict[str, Any]] = []


def register_media(kind: str, path: str, b64: str, meta: Optional[Dict[str, Any]] = None) -> bool:
    """
    登记一个媒体项（图片 / 视频帧）

    :param kind: 类型，"image" 或 "video_frame"
    :param path: 媒体文件路径（用于文字说明）
    :param b64: base64 像素数据;为空表示只拿到元信息（第三级兜底），不登记
    :param meta: 元信息字典（尺寸/格式/是否压缩等）
    :return: 是否登记成功
    """
    if not b64:
        return False
    _MEDIA_REGISTRY.append({
        "kind": kind,
        "path": path,
        "b64": b64,
        "meta": meta or {},
    })
    return True


def take_media() -> List[Dict[str, Any]]:
    """
    取出当前请求登记的全部媒体项，并清空登记表

    :return: 媒体项列表（可能为空列表，调用方需判空跳过）
    """
    global _MEDIA_REGISTRY
    items = list(_MEDIA_REGISTRY)
    _MEDIA_REGISTRY = []
    return items


def clear_media() -> None:
    """强制清空登记表（异常兜底使用;正常流程由 take_media 完成清空）"""
    global _MEDIA_REGISTRY
    _MEDIA_REGISTRY = []


def peek_media_count() -> int:
    """只读查询当前登记数量，供测试与日志使用（不改变登记表状态）"""
    return len(_MEDIA_REGISTRY)


# ==================== 图片三级降级转码 ====================

# PIL 打不开的真实缺口:heic/heif（需 pillow-heif）、avif（需 pillow-avif-plugin）、svg（无解码器）、相机 RAW（需 rawpy）
UNSUPPORTED_HINT = (
    "该图片格式 PIL 无法解码（常见于 heic/heif、avif、svg、相机 RAW），"
    "建议先转换为 PNG/JPG 后再读取"
)


def _prepare_image(image_path: str, max_edge: int) -> Tuple[Image.Image, Dict[str, Any]]:
    """
    图片预处理:解码 + 第一级像素级缩放（永不截断像素，只做等比缩放）

    :param image_path: 图片文件路径
    :param max_edge: 长边像素上限
    :return: (缩放后的图像副本, 元信息字典)
    :raises FileNotFoundError: 文件不存在
    :raises ValueError: 解码失败（格式不支持或文件损坏）
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"图片文件不存在: {image_path}")

    orig_bytes = os.path.getsize(image_path)
    meta: Dict[str, Any] = {
        "path": image_path,
        "original_size_mb": round(orig_bytes / (1024 * 1024), 3),
        "compressed": False,
        "degrade_level": 0,   # 0=未降级 1=像素级 2=质量级 3=兜底只返元信息
        "degrade_reason": "",
    }

    try:
        with Image.open(image_path) as img:
            img.load()
            src_format = (img.format or "JPEG").upper()
            src_width, src_height = img.size
            meta["format"] = src_format.lower()
            meta["width"], meta["height"] = src_width, src_height
            work = img.copy()
    except Exception as e:
        raise ValueError(f"图片解码失败:{UNSUPPORTED_HINT}｜路径: {image_path}｜原因: {e}")

    # 第一级:像素级缩放（仅长边超限时触发，按像素比例等比，绝不拉伸变形）
    long_edge = max(src_width, src_height)
    if long_edge > max_edge:
        scale = max_edge / float(long_edge)
        new_size = (max(1, int(src_width * scale)), max(1, int(src_height * scale)))
        work = work.resize(new_size, Image.Resampling.LANCZOS)
        meta["compressed"] = True
        meta["degrade_level"] = 1
        meta["resized_to"] = f"{new_size[0]}x{new_size[1]}"

    return work, meta


def media_image_to_base64(
    image_path: str,
    max_edge: Optional[int] = None,
    max_size_mb: Optional[float] = None,
    quality_steps: Optional[List[int]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    图片三级降级转码（read_media 图片分支的唯一入口）

    第一级（像素级）:长边超 media_image_max_edge 时等比缩放（见 _prepare_image）
    第二级（质量级）:缩放后体积仍超 media_image_max_size_mb 时，按 quality_steps 逐档降质，卡进上限即停
    第三级（兜底）:仍超限则返回空像素 + 元信息与超限原因（不载入像素，永不 OOM、永不爆 token）

    :param image_path: 图片文件路径
    :param max_edge: 长边上限，默认取配置 media_image_max_edge
    :param max_size_mb: 单图体积上限（MB），默认取配置 media_image_max_size_mb
    :param quality_steps: JPEG 质量档位列表，默认取配置 media_image_quality_steps
    :return: (base64 字符串或空串, 元信息字典;空串表示已降级为纯元信息)
    :raises FileNotFoundError: 文件不存在
    :raises ValueError: 解码或编码失败（格式不支持）
    """
    cfg = get_media_config()
    if max_edge is None:
        max_edge = int(cfg.get("media_image_max_edge", 1568))
    if max_size_mb is None:
        max_size_mb = float(cfg.get("media_image_max_size_mb", 1.0))
    if not quality_steps:
        quality_steps = list(cfg.get("media_image_quality_steps") or [85, 75, 60, 45])

    work, meta = _prepare_image(image_path, max_edge)
    limit_bytes = int(max_size_mb * 1024 * 1024)
    has_alpha = work.mode in ("RGBA", "LA", "P")

    def _encode(fmt: str, quality: Optional[int] = None) -> bytes:
        """按指定格式编码到内存;JPEG 走有损质量档，PNG 走无损优化"""
        buf = io.BytesIO()
        if fmt == "png":
            work.save(buf, format="PNG", optimize=True)
        else:
            work.convert("RGB").save(buf, format="JPEG", quality=int(quality or 85), optimize=True)
        return buf.getvalue()

    # 初始尝试:带透明通道保留 PNG 无损;其余走 JPEG 首档质量
    try:
        if has_alpha:
            best_bytes, best_format = _encode("png"), "png"
        else:
            best_bytes, best_format = _encode("jpeg", quality_steps[0]), "jpeg"
    except Exception as e:
        raise ValueError(f"图片编码失败:{UNSUPPORTED_HINT}｜路径: {image_path}｜原因: {e}")

    # 第二级:体积超限 → 转 JPEG 按质量档逐档降，达标即停
    if len(best_bytes) > limit_bytes:
        for q in quality_steps:
            candidate = _encode("jpeg", q)
            best_bytes, best_format = candidate, "jpeg"
            meta["compressed"] = True
            meta["degrade_level"] = max(int(meta.get("degrade_level", 0)), 2)
            if len(candidate) <= limit_bytes:
                meta["degrade_reason"] = f"体积超限，JPEG 质量降至 {q}"
                break
        else:
            meta["degrade_reason"] = f"体积超限，已降至最低质量档 {quality_steps[-1]}"

    # 第三级:兜底——仍超限则只返元信息，不载入像素
    if len(best_bytes) > limit_bytes:
        meta["final_size_mb"] = round(len(best_bytes) / (1024 * 1024), 3)
        meta["degrade_level"] = 3
        meta["degrade_reason"] = (
            f"图片过大:缩放+降质后仍 {meta['final_size_mb']}MB，"
            f"超过单图上限 {max_size_mb}MB；已仅返回元信息，可先压缩或裁剪后再读取"
        )
        return "", meta

    meta["final_size_mb"] = round(len(best_bytes) / (1024 * 1024), 3)
    meta["mime"] = "image/png" if best_format == "png" else "image/jpeg"
    return base64.b64encode(best_bytes).decode("utf-8"), meta


# ==================== 视频接口（阶段B 实现，本阶段仅占位） ====================

# 视频扩展名集合（一级粗分流，仅做路由用途;真实判定以 ffprobe 探测成功为准）
VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".flv", ".wmv", ".webm", ".m4v",
    ".ts", ".m2ts", ".mpg", ".mpeg", ".3gp", ".vob", ".asf", ".ogv", ".rmvb",
}

# ffmpeg/ffprobe 探测缓存（None=尚未探测;空串=探测失败;其他=可执行文件绝对路径）
_FFMPEG_CACHED: Optional[str] = None
_FFPROBE_CACHED: Optional[str] = None
# 最近一次 find_ffmpeg 实际尝试过的全部候选路径（供报错文案动态列出，避免用户不知"去哪找"）
_LAST_SEARCHED: List[str] = []


def find_ffmpeg(binary: str = "ffmpeg") -> Optional[str]:
    """
    探测 ffmpeg / ffprobe 可执行文件（结果进程内缓存，避免重复探测）

    探测顺序（5 级候选，逐个 os.path.isfile 校验，命中即返回）:
        1. sys._MEIPASS\\bin\\<exe>          PyInstaller onedir（_MEIPASS 指向 _internal）
        2. EXE同级\\bin\\<exe>                用户手动放在 EXE 旁边
        3. EXE同级\\_internal\\bin\\<exe>     onedir 显式兜底（双保险）
        4. BASE_DIR\\bin\\<exe>               源码环境（__file__ 推算）
        5. shutil.which(<exe>)              系统 PATH 兜底

    零硬编码:全部路径由 sys._MEIPASS / sys.executable / __file__ 动态推算，不含任何盘符。

    :param binary: "ffmpeg" 或 "ffprobe"
    :return: 可执行文件绝对路径;未找到返回 None（调用方必须给出明确文字提示，禁止静默失败）
    """
    global _FFMPEG_CACHED, _FFPROBE_CACHED, _LAST_SEARCHED
    cached = _FFMPEG_CACHED if binary == "ffmpeg" else _FFPROBE_CACHED
    if cached is not None:
        return cached or None

    import shutil as _shutil
    exe_name = binary + (".exe" if os.name == "nt" else "")
    frozen = bool(getattr(sys, "frozen", False))
    searched: List[str] = []
    result = ""

    # 候选 1:PyInstaller onedir，_MEIPASS 自动指向 _internal（源码环境无此属性，自然跳过）
    _meipass = getattr(sys, "_MEIPASS", None)
    if _meipass:
        _p1 = os.path.join(_meipass, "bin", exe_name)
        searched.append(_p1)
        if os.path.isfile(_p1):
            result = _p1

    # 候选 2 / 3:frozen 环境下 EXE 同级 bin 与 _internal\\bin（源码环境整块跳过，不影响候选 4）
    if not result and frozen:
        _exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        _p2 = os.path.join(_exe_dir, "bin", exe_name)
        searched.append(_p2)
        if os.path.isfile(_p2):
            result = _p2
        else:
            _p3 = os.path.join(_exe_dir, "_internal", "bin", exe_name)
            searched.append(_p3)
            if os.path.isfile(_p3):
                result = _p3

    # 候选 4:源码环境项目根 bin（BASE_DIR 仅非 frozen 分支定义，故按 frozen 条件保护，避免 NameError）
    if not result and not frozen:
        _p4 = os.path.join(BASE_DIR, "bin", exe_name)
        searched.append(_p4)
        if os.path.isfile(_p4):
            result = _p4

    # 候选 5:系统 PATH 兜底（记录字样供报错文案列出）
    if not result:
        _which = _shutil.which(binary) or ""
        if _which:
            result = _which
    searched.append("系统 PATH")

    _LAST_SEARCHED = searched

    if binary == "ffmpeg":
        _FFMPEG_CACHED = result
    else:
        _FFPROBE_CACHED = result
    return result or None


def _format_searched_paths() -> str:
    """把最近一次 find_ffmpeg 尝试过的候选路径格式化成多行报错文案（① ② ③ …，运行时真实拼出）"""
    if not _LAST_SEARCHED:
        return "  （本次探测未记录候选路径）"
    lines: List[str] = []
    for i, p in enumerate(_LAST_SEARCHED):
        mark = chr(0x2460 + i) if i < 20 else f"{i + 1}."
        lines.append(f"  {mark} {p}")
    return "\n".join(lines)


def _get_cmd_timeout() -> int:
    """复用 tool_output.exec_cmd_timeout 作为 ffmpeg/ffprobe 调用超时（秒）；兜底 60"""
    raw = _load_raw_config()
    to = raw.get("tool_output") or {}
    try:
        t = int(to.get("exec_cmd_timeout") or 0)
    except (TypeError, ValueError):
        t = 0
    return t if t > 0 else 60


def _parse_time_spec(spec: Any) -> Tuple[float, str]:
    """
    解析时间参数:支持纯秒数（"90" / 90）、分:秒（"01:30"）、时:分:秒（"1:30:00"）

    :return: (秒数 float, 错误信息;成功时错误信息为空串)
    """
    if spec is None or spec == "":
        return 0.0, ""
    if isinstance(spec, bool):
        return 0.0, f"时间参数非法:{spec}"
    if isinstance(spec, (int, float)):
        if spec < 0:
            return 0.0, f"时间参数不能为负数:{spec}"
        return float(spec), ""
    s = str(spec).strip()
    if not s:
        return 0.0, ""
    # 纯秒数
    try:
        val = float(s)
        if val < 0:
            return 0.0, f"时间参数不能为负数:{s}"
        return val, ""
    except ValueError:
        pass
    # 分:秒 或 时:分:秒
    parts = s.split(":")
    if len(parts) not in (2, 3):
        return 0.0, f"时间参数格式不支持:{s}（应为 90 或 01:30 或 1:30:00）"
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return 0.0, f"时间参数格式不支持:{s}（应为 90 或 01:30 或 1:30:00）"
    if any(n < 0 for n in nums):
        return 0.0, f"时间参数不能为负数:{s}"
    total = nums[0] * 60 + nums[1] if len(nums) == 2 else nums[0] * 3600 + nums[1] * 60 + nums[2]
    return total, ""


def _run_ffprobe(ffprobe_path: str, video_path: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    调用 ffprobe 探测视频元信息（时长 / 分辨率 / 帧率 / 编码）

    :return: (信息字典 或 None, 错误文字;成功时错误文字为空串)
    """
    import subprocess as _sp
    cmd = [
        ffprobe_path, "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,duration,codec_name",
        "-show_entries", "format=duration,size,format_name",
        "-of", "json",
        video_path,
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_get_cmd_timeout())
    except _sp.TimeoutExpired:
        return None, "ffprobe 探测超时（视频可能过大或损坏）"
    except Exception as e:
        return None, f"ffprobe 调用失败:{e}"
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:200]
        return None, f"ffprobe 探测失败:{err or '未知原因'}"
    try:
        data = json.loads((proc.stdout or b"").decode("utf-8", "replace") or "{}")
    except Exception as e:
        return None, f"ffprobe 输出解析失败:{e}"
    streams = data.get("streams") or []
    if not streams:
        return None, "未找到视频流（可能不是视频文件或文件损坏）"
    st = streams[0] or {}
    fmt = data.get("format") or {}

    def _f(v: Any) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    duration = _f(st.get("duration")) or _f(fmt.get("duration"))
    fps_raw = str(st.get("r_frame_rate") or "0/1")
    try:
        n_s, d_s = fps_raw.split("/")
        fps = float(n_s) / float(d_s) if float(d_s) else 0.0
    except Exception:
        fps = 0.0
    meta = {
        "width": int(st.get("width") or 0),
        "height": int(st.get("height") or 0),
        "fps": round(fps, 3),
        "duration": round(duration, 3),
        "codec": str(st.get("codec_name") or ""),
        "format": str(fmt.get("format_name") or ""),
        "size_mb": round(_f(fmt.get("size")) / (1024 * 1024), 3),
    }
    return meta, ""


def _scan_static_segments(ffmpeg_path: str, video_path: str, start_sec: float, duration_sec: float) -> Dict[str, Any]:
    """
    停滞段扫描:每秒取 1 帧、缩至 64×64 灰度、numpy 向量化 MAD 帧差判静止

    :return: {"ok","message","static_segments","active_segments","static_ratio","scanned_seconds","frame_count"}
    """
    empty = {"ok": False, "message": "", "static_segments": [], "active_segments": [],
             "static_ratio": 0.0, "scanned_seconds": 0.0, "frame_count": 0}
    try:
        import numpy as _np
    except ImportError:
        r = dict(empty)
        r["message"] = "numpy 未安装，停滞段分析不可用（可 pip install numpy 后重试）"
        return r

    import subprocess as _sp
    cfg = get_media_config()
    scan_fps = float(cfg.get("static_scan_fps", 1.0)) or 1.0
    mad_threshold = float(cfg.get("static_mad_threshold", 2.0))
    min_duration = float(cfg.get("static_min_duration", 3.0))

    # -ss / -t 前置到 -i 之前:只解目标段，绝不全片解码
    cmd = [
        ffmpeg_path, "-v", "error", "-nostdin",
        "-ss", f"{max(0.0, start_sec):.3f}",
        "-t", f"{max(0.01, duration_sec):.3f}",
        "-i", video_path,
        "-vf", f"fps={scan_fps},scale=64:64,format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray",
        "-",
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_get_cmd_timeout())
    except _sp.TimeoutExpired:
        r = dict(empty)
        r["message"] = "停滞段扫描超时"
        return r
    except Exception as e:
        r = dict(empty)
        r["message"] = f"停滞段扫描调用失败:{e}"
        return r
    if proc.returncode != 0:
        r = dict(empty)
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:200]
        r["message"] = f"ffmpeg 扫描失败:{err or '未知原因'}"
        return r

    raw = proc.stdout or b""
    frame_size = 64 * 64
    n = len(raw) // frame_size
    if n < 2:
        return {"ok": True, "message": "", "static_segments": [],
                "active_segments": [{"start": 0.0, "end": round(duration_sec, 3)}],
                "static_ratio": 0.0, "scanned_seconds": round(duration_sec, 3),
                "frame_count": int(n)}

    arr = _np.frombuffer(raw[: n * frame_size], dtype=_np.uint8).reshape(n, frame_size).astype(_np.float32)
    diffs = _np.abs(arr[1:] - arr[:-1]).mean(axis=1)

    step = 1.0 / scan_fps
    static_segs: List[Dict[str, Any]] = []
    active_segs: List[Dict[str, Any]] = []

    # 静止判定:相似边 → 连续区间法
    # 逐帧判定（第 i 帧与前帧相似即算静止）会丢掉区间首帧，1fps 采样下 3s 静止段被削成 2s，
    # 恰好被 min_duration 过滤 → 实测静止段全部漏报。改为把"相似的相邻帧对"聚成连续区间，
    # 帧索引区间 [a, b] 对应时间 [a*step, (b+1)*step]，首尾帧不再丢失。
    similar = (diffs < mad_threshold).astype(_np.int8) if len(diffs) else _np.zeros(0, dtype=_np.int8)
    pad = _np.concatenate([_np.zeros(1, dtype=_np.int8), similar, _np.zeros(1, dtype=_np.int8)])
    edges = _np.where(_np.diff(pad) != 0)[0]
    static_ranges: List[Tuple[float, float]] = []
    for k in range(0, max(0, len(edges) - 1), 2):
        s = int(edges[k]) * step
        e = min((int(edges[k + 1]) + 1) * step, duration_sec)
        if e - s >= min_duration:
            static_ranges.append((s, e))

    # 静止区间之外的部分归入活动段（抽帧落点只取活动段，避开静止画面）
    cursor = 0.0
    for s, e in static_ranges:
        if s - cursor > 1e-6:
            active_segs.append({"start": round(cursor, 2), "end": round(s, 2)})
        static_segs.append({"start": round(s, 2), "end": round(e, 2), "duration": round(e - s, 2)})
        cursor = e
    if duration_sec - cursor > 1e-6:
        active_segs.append({"start": round(cursor, 2), "end": round(duration_sec, 2)})

    static_total = sum(x["duration"] for x in static_segs)
    ratio = (static_total / duration_sec) if duration_sec > 0 else 0.0
    return {
        "ok": True, "message": "",
        "static_segments": static_segs,
        "active_segments": active_segs,
        "static_ratio": round(min(1.0, ratio), 3),
        "scanned_seconds": round(duration_sec, 3),
        "frame_count": int(n),
    }


def _extract_frame_b64(ffmpeg_path: str, video_path: str, timestamp: float,
                       max_edge: int, max_kb: int, quality_steps: List[int]) -> Tuple[str, Dict[str, Any]]:
    """
    抽取单帧 → 三级降级（缩放 → 降质 → 兜底）；临时文件用后即删

    :return: (base64 或空串, 元信息字典;空串表示该帧不可用)
    """
    import subprocess as _sp
    import tempfile as _tf
    tmp_fd, tmp_path = _tf.mkstemp(suffix=".png", prefix="vframe_")
    os.close(tmp_fd)
    try:
        # -ss 前置到 -i 之前:快速定位，只解该帧附近
        cmd = [
            ffmpeg_path, "-v", "error", "-nostdin", "-y",
            "-ss", f"{max(0.0, timestamp):.3f}",
            "-i", video_path,
            "-frames:v", "1",
            tmp_path,
        ]
        try:
            proc = _sp.run(cmd, capture_output=True, timeout=_get_cmd_timeout())
        except _sp.TimeoutExpired:
            return "", {"ok": False, "reason": f"抽帧超时 @ {timestamp:.2f}s"}
        if proc.returncode != 0 or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:150]
            return "", {"ok": False, "reason": f"抽帧失败 @ {timestamp:.2f}s: {err or '空输出'}"}
        # 复用图片三级降级（video_frame_max_kb 折算为 MB）
        b64, meta = media_image_to_base64(
            tmp_path,
            max_edge=max_edge,
            max_size_mb=max_kb / 1024.0,
            quality_steps=quality_steps,
        )
        meta["timestamp"] = round(timestamp, 2)
        if not b64:
            meta["ok"] = False
            meta["reason"] = meta.get("degrade_reason") or "单帧降级后仍超限"
        else:
            meta["ok"] = True
        return b64, meta
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _sample_from_active(active_segments: List[Dict[str, Any]], start_sec: float,
                        window_sec: float, interval: float, max_frames: int) -> List[float]:
    """在活动段内按 interval 抽样，每段至少 1 帧，总帧数 ≤ max_frames（保留首尾）"""
    picks: List[float] = []
    for seg in active_segments:
        s = float(seg.get("start", 0.0))
        e = float(seg.get("end", window_sec))
        if e <= s:
            continue
        seg_len = e - s
        n_in = max(1, int(seg_len // interval))
        # 按 n_in 等分该段、每份中点取样:段内分布均匀，n_in=1 时正好落段中点。
        # 原实现 rel = s + i*interval + interval/2 在 interval > seg_len 时首帧会越界贴段尾，
        # 代表性弱（实测活动段 3-7s、interval=10 时落点 6.95 贴尾，非段中点 5.0）。
        slot = seg_len / float(n_in)
        for i in range(n_in):
            rel = s + (i + 0.5) * slot
            if rel >= e:
                rel = max(s, e - 0.05)
            picks.append(start_sec + rel)
    picks = sorted({round(p, 3) for p in picks})
    if len(picks) > max_frames:
        if max_frames <= 1:
            picks = [picks[len(picks) // 2]]
        else:
            step = (len(picks) - 1) / float(max_frames - 1)
            idxs = sorted({int(round(i * step)) for i in range(max_frames)})
            picks = [picks[k] for k in idxs if 0 <= k < len(picks)]
    return picks


def _frame_long_edge(meta: Dict[str, Any]) -> int:
    """
    从帧元信息取实际长边像素（FIX-VIDEO-DENSITY-010 质量下限校验用）

    优先取 resized_to（形如 "1176x1568"）的 max，缺则退回 width/height 的 max。
    :return: 长边像素;取不到返回 0
    """
    resized = str(meta.get("resized_to") or "")
    if "x" in resized.lower():
        try:
            w_txt, h_txt = resized.lower().split("x", 1)
            return max(int(float(w_txt)), int(float(h_txt)))
        except Exception:
            pass
    try:
        return max(int(meta.get("width") or 0), int(meta.get("height") or 0))
    except Exception:
        return 0


def _frame_quality(meta: Dict[str, Any], quality_steps: List[int]) -> int:
    """
    从帧元信息取实际采用的质量档（FIX-VIDEO-DENSITY-010 质量下限校验用）

    media_image_to_base64 未单列质量字段，只能从 degrade_reason 文本解析
    （形如「体积超限，JPEG 质量降至 60」/「体积超限，已降至最低质量档 45」）；
    解析不到说明未触发降质，实际用的是首档 quality_steps[0]。
    :return: 质量档整数
    """
    import re as _re
    reason = str(meta.get("degrade_reason") or "")
    m = _re.search(r"质量降至\s*(\d+)", reason)
    if m:
        return int(m.group(1))
    m2 = _re.search(r"最低质量档\s*(\d+)", reason)
    if m2:
        return int(m2.group(1))
    return int(quality_steps[0]) if quality_steps else 85


def _check_quality_floor(meta: Dict[str, Any], floor_edge: int, floor_quality: int,
                         quality_steps: Optional[List[int]] = None) -> Tuple[bool, str]:
    """
    质量下限校验（FIX-VIDEO-DENSITY-010-F 抽成独立函数，便于单测与复用）

    判定规则（FIX-VIDEO-DENSITY-010-C P0-② 定的口径，此处只做封装，不改口径）:
      1. 该帧**没有任何降质标记**（无 resized_to / degrade_level<=0 / 无 degrade_reason）
         → 视为原始帧，**直接放行**，不参与下限比较
         （320x240 这类原生小视频的原始帧本来就是 320 长边，不是被压糊的，不能当不合格丢掉）;
      2. 该帧**经过缩放或降质** → 才检查长边 ≥ floor_edge 且质量档 ≥ floor_quality，
         任一不达标即判为不可用。

    :param meta: 帧元信息（来自 media_image_to_base64）
    :param floor_edge: 长边下限（配置 video_quality_floor_edge，用户定档 640）
    :param floor_quality: 质量档下限（配置 video_quality_floor_quality，用户定档 60）
    :param quality_steps: 质量档阶列表，用于未降质时反推实际用的首档
    :return: (是否低于下限需拦截, 拦截原因文本; 不拦截时原因为空串)
    """
    steps = list(quality_steps or [85, 75, 60, 45])
    # 降质标记三条件:resized_to 非空 / degrade_level>0 / degrade_reason 非空，任一成立即视为已降质
    degraded = (
        bool(meta.get("resized_to"))
        or int(meta.get("degrade_level") or 0) > 0
        or bool(str(meta.get("degrade_reason") or "").strip())
    )
    if not degraded:
        return False, ""
    act_edge = _frame_long_edge(meta)
    act_quality = _frame_quality(meta, steps)
    if act_edge < floor_edge or act_quality < floor_quality:
        return True, (
            f"降质后低于质量下限:长边 {act_edge}px（下限 {floor_edge}px）、"
            f"质量档 {act_quality}（下限 {floor_quality}），已不采用该帧"
        )
    return False, ""


def _is_below_quality_floor(meta: Dict[str, Any], floor_edge: int, floor_quality: int,
                            quality_steps: Optional[List[int]] = None) -> bool:
    """
    质量下限判定的布尔薄封装（FIX-VIDEO-DENSITY-010-F 单测入口）

    :return: True=该帧应被拦截; False=可正常采用
    """
    return _check_quality_floor(meta, floor_edge, floor_quality, quality_steps)[0]


def _frame_wh(meta: Dict[str, Any]) -> Tuple[int, int]:
    """
    从帧元信息取实际宽高（FIX-VIDEO-DENSITY-010-D token 面积估算用）

    优先取 resized_to（形如 "1176x1568"），缺则退回原始 width/height。
    :return: (宽, 高);取不到返回 (0, 0)
    """
    resized = str(meta.get("resized_to") or "")
    if "x" in resized.lower():
        try:
            w_txt, h_txt = resized.lower().split("x", 1)
            return int(float(w_txt)), int(float(h_txt))
        except Exception:
            pass
    try:
        return int(meta.get("width") or 0), int(meta.get("height") or 0)
    except Exception:
        return 0, 0


def _estimate_frame_tokens(meta: Dict[str, Any], b64_len: int,
                           pixels_per_token: int = 750,
                           bytes_per_token: int = 200) -> int:
    """
    单帧 token 粗估（FIX-VIDEO-DENSITY-010 token 预算削减用;010-D 重写）

    图片 token 按**像素面积**计，与文本按字符计不同:
    多模态视觉编码把图切成 patch，消耗量近似 (宽 × 高) / pixels_per_token，
    与 base64 文本长度无线性关系。旧实现 int(b64_len / 4) 套用文本公式，
    对 1568 长边单帧高估约 60 倍（算约 11.6 万，实际约 1800），导致预算恒被撞线。

    :param meta: 帧元信息（含 resized_to / width / height）
    :param b64_len: base64 字符数，仅在宽高缺失时参与退化粗估
    :param pixels_per_token: 像素/token 系数（配置 video_token_pixels_per_token）
    :param bytes_per_token: 退化时字节/token 系数（配置 video_token_bytes_per_token）
    :return: 估算 token 数
    """
    w, h = _frame_wh(meta)
    if w > 0 and h > 0 and pixels_per_token > 0:
        return int(w * h / float(pixels_per_token))
    # 退化:宽高缺失时按原始字节粗估（base64 → 字节约 ×3/4），绝不回落到文本 b64_len/4 公式
    raw_bytes = int(b64_len * 3 / 4) if b64_len > 0 else 0
    if raw_bytes <= 0 or bytes_per_token <= 0:
        return 0
    return int(raw_bytes / float(bytes_per_token))


def _detect_black_segments(ffmpeg_path: str, video_path: str, start_sec: float,
                           duration_sec: float, pix_th: float, min_dur: float) -> Dict[str, Any]:
    """
    坏帧（黑帧）检测:调用 ffmpeg blackdetect 滤镜，只检测不修复（FIX-VIDEO-DENSITY-010）

    :return: {"ok": bool, "message": str, "segments": [{"start","end"}]}
             失败只回 ok=False + message，绝不抛异常阻断主流程
    """
    import re as _re
    import subprocess as _sp
    empty = {"ok": False, "message": "", "segments": []}
    cmd = [
        ffmpeg_path, "-v", "info", "-nostdin",
        "-ss", f"{max(0.0, start_sec):.3f}",
        "-t", f"{max(0.01, duration_sec):.3f}",
        "-i", video_path,
        "-vf", f"blackdetect=d={max(0.01, min_dur):.3f}:pix_th={max(0.0, pix_th):.3f}",
        "-an", "-f", "null", "-",
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_get_cmd_timeout())
    except _sp.TimeoutExpired:
        r = dict(empty)
        r["message"] = "坏帧检测超时"
        return r
    except Exception as e:
        r = dict(empty)
        r["message"] = f"坏帧检测调用失败:{e}"
        return r

    text = (proc.stderr or b"").decode("utf-8", "replace")
    segs: List[Dict[str, Any]] = []
    for m in _re.finditer(r"black_start:\s*([0-9.]+)\s+black_end:\s*([0-9.]+)", text):
        try:
            s = float(m.group(1))
            e = float(m.group(2))
        except Exception:
            continue
        segs.append({"start": round(start_sec + s, 2), "end": round(start_sec + e, 2)})
    return {"ok": True, "message": "", "segments": segs}


# ==================== 音轨路（AUDIO-READ-001 阶段 1:L1 提取 + L2 静音检测） ====================
# 设计铁律:
#   1. 零新增依赖——只用已打包的 ffmpeg/ffprobe，不 import 任何第三方音频库；
#   2. 失败绝不外溢——任何异常都在本函数组内吞掉并降级，画面抽帧链路完全不受影响；
#   3. 坐标口径统一——静音段/有声段一律用「窗口内相对秒」（0 ~ window_sec），
#      与 static_segments / active_segments 完全同口径，交叉判断无需再做换算；
#   4. 临时文件必删——mkstemp 生成，_analyze_audio_route 的 finally 兜底清理。

def _audio_timeout() -> int:
    """
    音轨路专用超时（秒）

    音轨提取与静音检测都要完整解一遍音频，比单帧抽取慢得多，
    固定给 120 秒（不占用 tool_output.exec_cmd_timeout，避免用户把命令超时调小后音轨路天天超时）。
    """
    return 120


def _probe_audio_stream(ffprobe_path: str, video_path: str) -> Dict[str, Any]:
    """
    L1 前置探测:用 ffprobe 判断视频是否含音频流（codec_type=audio）

    :return: {"has_audio": bool, "codec": str, "channels": int, "sample_rate": int,
              "duration": float, "message": str}
             无音轨时 has_audio=False 且 message 为空串（「无音轨」是正常情况，不是错误）
    """
    import subprocess as _sp
    empty = {"has_audio": False, "codec": "", "channels": 0,
             "sample_rate": 0, "duration": 0.0, "message": ""}
    cmd = [
        ffprobe_path, "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,channels,sample_rate,duration",
        "-show_entries", "format=duration",
        "-of", "json",
        video_path,
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_get_cmd_timeout())
    except _sp.TimeoutExpired:
        r = dict(empty)
        r["message"] = "音轨探测超时"
        return r
    except Exception as e:
        r = dict(empty)
        r["message"] = f"音轨探测调用失败:{e}"
        return r
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:200]
        r = dict(empty)
        r["message"] = f"音轨探测失败:{err or '未知原因'}"
        return r
    try:
        data = json.loads((proc.stdout or b"").decode("utf-8", "replace") or "{}")
    except Exception as e:
        r = dict(empty)
        r["message"] = f"音轨探测输出解析失败:{e}"
        return r

    streams = data.get("streams") or []
    if not streams:
        # 无音频流:正常情况，直接返回 has_audio=False，不视为错误
        return empty
    st = streams[0] or {}
    fmt = data.get("format") or {}

    def _f(v: Any) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    return {
        "has_audio": True,
        "codec": str(st.get("codec_name") or ""),
        "channels": int(_f(st.get("channels"))),
        "sample_rate": int(_f(st.get("sample_rate"))),
        "duration": round(_f(st.get("duration")) or _f(fmt.get("duration")), 3),
        "message": "",
    }


def _extract_audio_wav(ffmpeg_path: str, video_path: str, start_sec: float, duration_sec: float,
                       sample_rate: int, channels: int) -> Tuple[str, str]:
    """
    L1 音轨提取:把窗口内音轨转成 16kHz 单声道 wav（ASR 硬要求，现在就定好）

    -ss / -t 前置到 -i 之前:只解目标窗口，绝不全片解码（与抽帧/停滞扫描同一优化手法）
    临时文件用 mkstemp 生成，由调用方 finally 清理（本函数不删除，失败时返回空串前先删）

    :return: (临时 wav 绝对路径 或 空串, 错误文字;成功时错误文字为空串)
    """
    import subprocess as _sp
    import tempfile as _tf
    try:
        tmp_fd, tmp_path = _tf.mkstemp(suffix=".wav", prefix="vaudio_")
        os.close(tmp_fd)
    except Exception as e:
        return "", f"临时文件创建失败:{e}"

    cmd = [
        ffmpeg_path, "-v", "error", "-nostdin", "-y",
        "-ss", f"{max(0.0, start_sec):.3f}",
        "-t", f"{max(0.01, duration_sec):.3f}",
        "-i", video_path,
        "-vn",
        "-ar", str(max(8000, int(sample_rate))),
        "-ac", str(max(1, int(channels))),
        "-f", "wav",
        tmp_path,
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_audio_timeout())
    except _sp.TimeoutExpired:
        _safe_remove(tmp_path)
        return "", "音轨提取超时"
    except Exception as e:
        _safe_remove(tmp_path)
        return "", f"音轨提取调用失败:{e}"

    # wav 头固定 44 字节，小于等于 44 说明没有任何采样数据
    if proc.returncode != 0 or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) <= 44:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:200]
        _safe_remove(tmp_path)
        return "", f"音轨提取失败:{err or '音频为空'}"
    return tmp_path, ""


def _detect_silence(ffmpeg_path: str, wav_path: str, window_sec: float,
                    threshold_db: float, min_duration: float) -> Dict[str, Any]:
    """
    L2 静音检测:ffmpeg silencedetect 滤镜，从 stderr 解析静音段

    输入 wav 已经是「窗口内」音频，因此 silencedetect 输出的时间天然就是窗口内相对秒，
    无需再加 start_sec 折算（与 static_segments / active_segments 同口径）。

    :return: {"ok": bool, "message": str, "segments": [{"start","end","duration"}]}
             坐标为窗口内相对秒;失败只回 ok=False + message，绝不抛异常
    """
    import re as _re
    import subprocess as _sp
    empty = {"ok": False, "message": "", "segments": []}
    cmd = [
        ffmpeg_path, "-v", "info", "-nostdin",
        "-i", wav_path,
        "-af", f"silencedetect=noise={threshold_db}dB:d={min_duration}",
        "-f", "null", "-",
    ]
    try:
        proc = _sp.run(cmd, capture_output=True, timeout=_audio_timeout())
    except _sp.TimeoutExpired:
        r = dict(empty)
        r["message"] = "静音检测超时"
        return r
    except Exception as e:
        r = dict(empty)
        r["message"] = f"静音检测调用失败:{e}"
        return r

    text = (proc.stderr or b"").decode("utf-8", "replace")
    # 按出现顺序配对 silence_start / silence_end（末条只有 start 时用窗口长度补齐）
    pairs: List[Tuple[float, float]] = []
    cur_start: Optional[float] = None
    for m in _re.finditer(r"silence_(start|end):\s*(-?[0-9.]+)", text):
        kind = m.group(1)
        try:
            val = float(m.group(2))
        except (TypeError, ValueError):
            continue
        if kind == "start":
            cur_start = max(0.0, val)
        else:
            if cur_start is not None:
                pairs.append((cur_start, max(cur_start, val)))
                cur_start = None
    if cur_start is not None:
        pairs.append((cur_start, max(0.0, window_sec)))

    segs: List[Dict[str, Any]] = []
    win_end = max(0.0, window_sec)
    for s, e in pairs:
        gs = max(0.0, s)
        ge = min(win_end, e)
        if ge - gs <= 0.01:
            continue
        segs.append({"start": round(gs, 2), "end": round(ge, 2), "duration": round(ge - gs, 2)})
    return {"ok": True, "message": "", "segments": segs}


def _speech_from_silence(silence_segments: List[Dict[str, Any]], window_sec: float) -> List[Dict[str, Any]]:
    """
    由静音段反推有声段（全窗口减去静音段）

    :param silence_segments: 窗口内静音段（相对秒，需按 start 升序语义处理）
    :param window_sec: 窗口时长
    :return: [{"start","end","duration"}] 窗口内有声段（相对秒）
    """
    win_end = max(0.0, float(window_sec))
    if win_end <= 0:
        return []
    if not silence_segments:
        # 整段没有静音 → 全窗口都是有声
        return [{"start": 0.0, "end": round(win_end, 2), "duration": round(win_end, 2)}]

    speech: List[Dict[str, Any]] = []
    cursor = 0.0
    for seg in sorted(silence_segments, key=lambda x: float(x.get("start", 0.0))):
        s = max(0.0, float(seg.get("start", 0.0)))
        e = min(win_end, float(seg.get("end", 0.0)))
        if e <= s:
            continue
        if s - cursor > 0.02:
            speech.append({"start": round(cursor, 2), "end": round(s, 2),
                           "duration": round(s - cursor, 2)})
        cursor = max(cursor, e)
    if win_end - cursor > 0.02:
        speech.append({"start": round(cursor, 2), "end": round(win_end, 2),
                       "duration": round(win_end - cursor, 2)})
    return speech


def _is_segment_audible(seg_start: float, seg_end: float,
                        speech_segments: List[Dict[str, Any]],
                        min_overlap: float = 0.5) -> bool:
    """
    判断某段时间内「是否有人在讲」:与有声段的重叠累计 > min_overlap 秒即算有声

    :param seg_start: 待判段时间起点（窗口内相对秒）
    :param seg_end: 待判段时间终点（窗口内相对秒）
    :param speech_segments: 有声段列表（窗口内相对秒）
    :param min_overlap: 重叠阈值（秒，默认 0.5，方案定的口径）
    :return: True=该段有声; False=该段无声
    """
    if seg_end <= seg_start or not speech_segments:
        return False
    total = 0.0
    for sp in speech_segments:
        try:
            s = float(sp.get("start", 0.0))
            e = float(sp.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        overlap = min(seg_end, e) - max(seg_start, s)
        if overlap > 0:
            total += overlap
    return total > float(min_overlap)


def _merge_segments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    合并重叠/相邻段（容差 0.05 秒）

    用途:活动段 + 有声静止段可能需要合并成干净采样池，避免同一时刻被重复取样。
    :return: [{"start","end","duration"}]
    """
    if not segments:
        return []
    ordered: List[Tuple[float, float]] = []
    for seg in segments:
        try:
            s = float(seg.get("start", 0.0))
            e = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if e > s:
            ordered.append((s, e))
    if not ordered:
        return []
    ordered.sort(key=lambda x: x[0])
    merged: List[List[float]] = []
    for s, e in ordered:
        if merged and s - merged[-1][1] <= 0.05:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [{"start": round(x[0], 2), "end": round(x[1], 2), "duration": round(x[1] - x[0], 2)}
            for x in merged]


def _format_audio_line(audio_info: Dict[str, Any]) -> str:
    """
    报告用「音轨」行（严格对齐现有报告风格:视频总时长 / 读取窗口 / 坏帧检测 …）

    三态（AUDIO-READ-001 阶段1 补充，避免"关掉开关就说没音轨"误导用户）:
      1) 有音轨且已读取        → 音轨: 有（aac，50.10s，单声道 16000Hz）
      2) 有音轨但开关关闭      → 音轨: 未读取（已关闭 audio_enabled，未探测）
      3) 视频确实没有音轨      → 音轨: 无

    注意:声道与采样率显示的是**提取后**的目标规格（配置值），不是原始流规格；
         因为下游 ASR 拿到的就是这份 16k 单声道音频。
    """
    # 开关关闭:视频可能有音轨，只是我们没读、也没探测 —— 必须如实说明，不许写「无」
    if audio_info.get("disabled"):
        return "音轨: 未读取（已关闭 audio_enabled，未探测）"
    if not audio_info.get("has_audio"):
        return "音轨: 无"
    codec = str(audio_info.get("codec") or "未知")
    dur = float(audio_info.get("duration") or 0.0)
    ch = int(audio_info.get("channels") or 0)
    sr = int(audio_info.get("sample_rate") or 0)
    if ch == 1:
        ch_txt = "单声道"
    elif ch > 1:
        ch_txt = f"{ch}声道"
    else:
        ch_txt = "声道未知"
    return f"音轨: 有（{codec}，{dur:.2f}s，{ch_txt} {sr}Hz）"


def _format_silence_line(silence_segments: List[Dict[str, Any]], window_sec: float,
                         detected: bool = True) -> str:
    """
    报告用「静音段」行（口径与「停顿段」一致:只统计本次读取窗口内）

    三态（AUDIO-READ-001 阶段1 补充，避免"未检测"被误读成"整段都有人讲"）:
      1) 检测了且有静音        → 静音段: 12.0-20.0s、…（合计 12.0s，占 23.9%）
      2) 检测了且无静音        → 静音段: 无
      3) 未检测（开关关闭/无音轨/检测失败）→ 静音段: 未检测

    :param silence_segments: 静音段列表（窗口内相对秒）
    :param window_sec: 本次读取窗口长度（秒，用于算占比）
    :param detected: 是否真的做过静音检测（False=未检测，绝不输出「无」）
    """
    if not detected:
        return "静音段: 未检测"
    if not silence_segments:
        return "静音段: 无"
    total = sum(float(x.get("duration") or 0.0) for x in silence_segments)
    pct = (total / float(window_sec) * 100.0) if float(window_sec) > 0 else 0.0
    segs_txt = "、".join([f"{x.get('start')}-{x.get('end')}s" for x in silence_segments])
    return f"静音段: {segs_txt}（合计 {total:.1f}s，占 {pct:.1f}%）"


def _resolve_static_interval(cfg: Dict[str, Any], active_interval: float) -> float:
    """
    解析「静止+有声段」抽帧间隔（AUDIO-READ-001 阶段1 补充）

    - audio_static_frame_interval > 0  → 用它（默认 2.0 = 2 秒 1 帧）
    - <= 0 / 非数值 / 缺失             → 跟随活动段间隔（1/fps），退化为改造前行为

    :param cfg: 媒体配置
    :param active_interval: 活动段间隔（秒）
    :return: 静止段应使用的间隔（秒）
    """
    try:
        v = float(cfg.get("audio_static_frame_interval", 2.0))
    except (TypeError, ValueError):
        return active_interval
    return v if v > 0 else active_interval


def _cap_timestamps(picks: List[float], max_frames: int) -> List[float]:
    """
    把候选帧时间点截断到 max_frames（保留首尾 + 均匀中间帧）

    与 `_sample_from_active` 尾部的截断口径完全一致（同一算法），
    单独抽出来是因为「活动段 + 有声静止段」两路分别采样后需要合并再统一截断，
    避免两路各自截断导致总数翻倍超限。

    :param picks: 候选时间点（秒）
    :param max_frames: 最大帧数
    :return: 去重排序后的时间点列表
    """
    picks = sorted({round(p, 3) for p in picks})
    if len(picks) <= max_frames:
        return picks
    if max_frames <= 1:
        return [picks[len(picks) // 2]]
    step = (len(picks) - 1) / float(max_frames - 1)
    idxs = sorted({int(round(i * step)) for i in range(max_frames)})
    return [picks[k] for k in idxs if 0 <= k < len(picks)]


def _safe_remove(path: str) -> None:
    """静默删除文件（临时音频兜底清理;任何失败都不抛）"""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _build_asr_hint(cfg: Dict[str, Any]) -> str:
    """
    构造语音识别缺失引导文案（AUDIO-READ-001 阶段 3B）

    文案严格对齐实施方案第三节「引导式降级」原文，不做自由发挥。
    返回空串的情形（不污染正常报告）:
        - audio_enabled=false（用户主动关闭音轨读取，不该提示下载）
        - 主模型 model.int8.onnx + 词表 tokens.txt 已就位，且 silero_vad.int8.onnx 也在位

    阶段 2B-2 补丁口径（VAD 不阻塞，修口径矛盾）:
        - installed=True 且 VAD 在位 → 返回空串
        - installed=True 但 VAD 缺失 → 返回一句轻提示（可整段识别，绝不说「未启用/无法识别」）
        - installed=False → 返回完整下载引导（「未启用」文案只在此情形出现）

    依据:2A-1 已实测无 VAD 能整段识别，原文案把 VAD 缺失也说成「未启用/无法识别」是误解导。

    :param cfg: 媒体配置字典（来自 get_media_config）
    :return: 多行引导文案；无需提示时为空串
    """
    if not bool(cfg.get("audio_enabled", True)):
        return ""
    # 延迟导入:asr_manager 只做文件管理，不引入 funasr 等重型依赖
    try:
        import asr_manager
        st = asr_manager.status()
    except Exception as e:
        return f"语音识别: ⚠️ 模型状态检查失败（{e}），请到设置页查看"

    installed = bool(st.get("installed"))
    vad_ok = bool(st.get("vad_installed"))
    if installed and vad_ok:
        return ""

    model_dir = str(st.get("model_dir") or "")
    if installed:
        # 主模型 + 词表已就位，仅 VAD 缺失:轻提示，不阻断，不说「未启用/无法识别」
        return "\n".join([
            "语音识别: ✅ 主模型与词表已就位，可正常识别音频内容",
            "  ⚠️ 端点检测 silero_vad.int8.onnx 缺失:将采用整段识别（无自动分段，长音频处理稍慢），不影响基本可用性",
            f"  安装位置: {model_dir}",
            "  → 安装版已随包内置该文件；源码版可从 models/asr/sensevoice-small/ 复制，或忽略此提示",
        ])
    # 主模型或词表缺失 → 如实列出缺哪个（不再笼统说缺 model.pt）
    _miss = []
    if not os.path.isfile(str(st.get("model_file") or "")):
        _miss.append("model.int8.onnx")
    if not os.path.isfile(str(st.get("tokens_file") or "")):
        _miss.append("tokens.txt")
    if not os.path.isdir(model_dir):
        cur_state = "目录不存在"
    else:
        cur_state = "目录存在但缺少 " + ("、".join(_miss) if _miss else "模型文件")
    # 下载链接:优先取配置中心 asr_model_url；未配置时给出明确占位说明（不静默留空）
    download_url = str(cfg.get("asr_model_url") or "").strip() or "（未配置下载地址，请在配置中心填写 asr_model_url）"
    lines = [
        "语音识别: ⚠️ 未启用 — 请向用户说明:当前未安装音频模型，无法识别音频内容",
        "  模型名: SenseVoiceSmall int8 ONNX（约 228 MB，中文优化）",
        "  配套文件: tokens.txt 词表（约 0.3 MB，与主模型同目录，缺一不可）",
        "  端点检测: silero_vad.int8.onnx（0.2 MB，安装版已随包内置，无需下载）",
        "  依赖包: sherpa-onnx（已含 ONNX Runtime 静态库，无需另装 onnxruntime）",
        f"  下载链接: {download_url}",
        f"  安装位置: {model_dir}",
        f"  当前状态: {cur_state}",
        "  → 请在系统配置页面中的「工具配置」页面点击「下载」按钮下载相应的模型文件",
        "本次仅提供画面帧，未包含语音内容。",
    ]
    return "\n".join(lines)


def _format_asr_lines(tr: Dict[str, Any]) -> str:
    """
    把 asr_engine.transcribe 的成功返回体渲染成「报告用文字块」（阶段 2E 抽取的公共渲染）

    调用方（两处共用，保证输出逐字一致，避免双份维护漂移）:
        - _transcribe_audio   → 写进 report 的报告行
        - render_asr_block    → 工具结果兜底块

    :param tr: transcribe 成功返回体（ok=True，含 segments/full_text/duration/elapsed）
    :return: 多行文本；首行为 🎤 标题，其后每段一行 [i] 起 ~ 止 : 文本
    """
    segments = list(tr.get("segments") or [])
    try:
        elapsed = float(tr.get("elapsed") or 0.0)
        duration = float(tr.get("duration") or 0.0)
    except (TypeError, ValueError):
        elapsed = duration = 0.0

    if not str(tr.get("full_text") or ""):
        # 静音/纯音乐是正常现象，不是失败；如实说明，不伪造内容
        return "语音转写: 完成，但未识别到语音内容（可能是纯音乐/静音）"

    lines = [f"🎤 语音转写（共 {len(segments)} 段，{duration:.2f}s，耗时 {elapsed:.2f}s）"]
    for i, seg in enumerate(segments, 1):
        try:
            s = float(seg.get("start", 0.0))
            e = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            s = e = 0.0
        lines.append(f"[{i}] {s:.2f}s ~ {e:.2f}s : {str(seg.get('text') or '')}")
    # 首次慢提示（阈值 2 秒）:模型加载约 2.4 秒，命中即提示，避免用户误判卡死
    if elapsed > 2.0:
        lines.append("  （首次转写较慢:含 239MB 模型加载，后续会明显加快）")
    return "\n".join(lines)


def _transcribe_audio(wav_path: str, num_threads: Optional[int] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    语音转写调度（AUDIO-READ-001 阶段 2D 唯一接入点）

    铁律（审查明确提醒）:
        1. 任何异常都在本函数内吞掉并转成文字说明，绝不向上抛 —— 画面帧必须照常返回；
        2. 禁止静默 —— 只要调用了本函数，必返回一行说明（成功 / 未就绪 / 失败）；
        3. 未就绪只查文件（asr_engine.is_ready 不加载模型，2C 实测 2.151ms/次）；
        4. 首次慢提示 —— elapsed > 2 秒时追加说明，避免用户误判卡死。

    :param wav_path: 已提取的 16k 单声道 wav 临时文件路径
    :param num_threads: 识别线程数（阶段 2E 接通 asr_num_threads 配置）；
                        None / 非法值 → 由 asr_engine 回落 DEFAULT_NUM_THREADS，
                        绝不因配置问题导致转写失败。
    :return: (transcript 快照 或 None, 报告用文字;文字永不为空串)
    """
    # 延迟导入:asr_engine 内部只在函数体 import sherpa_onnx，此处 import 很轻；
    # 但放模块顶层会让「只读图片」也背上 ASR 依赖链，违背按需加载原则。
    try:
        import asr_engine
    except Exception as e:
        return None, f"语音转写: 未执行（推理模块不可用:{type(e).__name__}: {e}）"

    # ---- 1) 就绪判定:只查文件字节，不加载 239MB 模型 ----
    try:
        ready = bool(asr_engine.is_ready())
    except Exception as e:
        return None, f"语音转写: 未执行（模型状态检查失败:{type(e).__name__}: {e}）"
    if not ready:
        return None, (
            "语音转写: 未执行（语音识别模型未就绪，音轨已探测但未转写；"
            "请到设置页「语音识别模型」卡片点击下载）"
        )

    # ---- 2) 真正转写（asr_engine 内部已全程 try/except，此处再兜一层防未来变更破坏契约）----
    # 线程数:配置非法（None / 非数字 / <=0）一律传 None，交由 asr_engine 回落默认值，
    # 绝不因配置错误把异常带进转写链路（配置问题不应导致功能不可用）。
    try:
        _nt = int(num_threads) if num_threads is not None else 0
        if _nt < 1:
            _nt = None
    except (TypeError, ValueError):
        _nt = None
    try:
        tr = asr_engine.transcribe(wav_path, num_threads=_nt)
    except Exception as e:
        return None, f"语音转写: 失败（{type(e).__name__}: {e}）"
    if not isinstance(tr, dict):
        return None, f"语音转写: 失败（返回体类型异常:{type(tr).__name__}）"

    # ---- 3) 失败分支:如实回显原因，交给报告行（画面帧不受影响）----
    if not tr.get("ok"):
        return tr, f"语音转写: 失败 — {str(tr.get('message') or '未知原因')}"

    # ---- 4) 成功分支:渲染段级时间戳 + 文本 ----
    # 阶段 2E:渲染逻辑统一到 _format_asr_lines，与 render_asr_block 共用同一实现，
    # 保证「报告行」与「工具结果兜底块」两处输出逐字一致。
    return tr, _format_asr_lines(tr)


def _analyze_audio_route(ffmpeg_path: str, ffprobe_path: str, video_path: str,
                         start_sec: float, window_sec: float,
                         cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    音轨路统一调度（L1 提取 + L2 静音检测 + 反推有声段）

    铁律:任何失败都只回标记位，绝不抛异常、绝不影响画面抽帧。

    :return: {
        "has_audio": bool,          # 是否有音轨
        "audio_line": str,          # 报告用「音轨」行
        "silence_segments": list,   # 静音段（窗口内相对秒）
        "speech_segments": list,    # 有声段（窗口内相对秒，供静止降级交叉判断）
        "silence_ok": bool,         # 静音检测是否成功
        "extract_ok": bool,         # 音轨提取是否成功
        "error": str,               # 失败原因（成功时为空串）
        "kept_temp": str,           # audio_keep_temp=true 时保留的临时 wav 路径
        "codec": str, "channels": int, "sample_rate": int, "duration": float
    }
    """
    result: Dict[str, Any] = {
        "has_audio": False,
        "audio_line": "音轨: 无",
        "silence_segments": [],
        "speech_segments": [],
        "silence_ok": False,
        "extract_ok": False,
        "error": "",
        "kept_temp": "",
        "codec": "",
        "channels": 0,
        "sample_rate": 0,
        "duration": 0.0,
        # 语音识别缺失引导文案（AUDIO-READ-001 阶段 3B）:模型就位时为空串，不污染报告
        "asr_hint": "",
        # 语音转写结果快照 + 报告行（AUDIO-READ-001 阶段 2D）:
        # 未转写（开关关闭 / 无音轨 / 模型未就绪）时 transcript=None，
        # 但 asr_lines 一定有说明文字（禁止静默，见执行步骤文件第六章降级矩阵）
        "asr_transcript": None,
        "asr_lines": "",
    }

    # 总开关关闭 → 直接返回（不探测、不提取、不检测），画面抽帧行为与改造前完全一致
    # AUDIO-READ-001 阶段1 补充:文案必须写「未读取」而不是「无」——视频其实有音轨，只是没读，
    # 写成「无」会让用户误判视频没有声音。此处如实标注"未探测"。
    if not bool(cfg.get("audio_enabled", True)):
        result["disabled"] = True
        result["audio_line"] = _format_audio_line(result)
        # 禁止静默:开关关闭时也要有一句说明，避免用户以为做了转写只是没结果
        result["asr_lines"] = "语音转写: 未执行（音轨分析已关闭，audio_enabled=false）"
        return result

    # ---- 步骤 1:探测有无音轨 ----
    try:
        info = _probe_audio_stream(ffprobe_path, video_path)
    except Exception as e:
        info = {"has_audio": False, "message": f"音轨探测异常:{e}"}
    if not info.get("has_audio"):
        # 无音轨是正常情况:不报错、不留 error（除非探测本身失败）
        result["error"] = str(info.get("message") or "")
        result["audio_line"] = "音轨: 无"
        # 禁止静默:无音轨时明说没得转，不让人猜是不是模型问题
        result["asr_lines"] = "语音转写: 未执行（视频无音轨）"
        return result

    # ---- 步骤 2:填充音轨基础信息（声道/采样率用「提取后」的配置值） ----
    result["has_audio"] = True
    result["codec"] = str(info.get("codec") or "")
    result["duration"] = float(info.get("duration") or 0.0)
    result["channels"] = max(1, int(cfg.get("audio_channels", 1)) or 1)
    result["sample_rate"] = max(8000, int(cfg.get("audio_sample_rate", 16000)) or 16000)
    result["audio_line"] = _format_audio_line(result)
    # 步骤 2.5 已移至步骤 3 提取成功之后（AUDIO-READ-001 阶段 3B 收尾补丁）:
    # asr_hint 原本在提取前生成，音轨提取失败提前 return 时仍会输出「模型未下载，建议下载」，
    # 把用户引向错误方向（真正原因是提取失败，不是缺模型）。移到提取成功之后再生成，提取失败即不带该引导。

    # ---- 步骤 3:提取窗口内音轨 ----
    keep_temp = bool(cfg.get("audio_keep_temp", False))
    # 阶段 2E:识别线程数（配置缺失/非法 → None，由 asr_engine 回落 DEFAULT_NUM_THREADS）
    # 读取失败绝不影响转写可用性，只影响线程数取值。
    try:
        _asr_nt = int(cfg.get("asr_num_threads")) if cfg.get("asr_num_threads") is not None else None
        if _asr_nt is not None and _asr_nt < 1:
            _asr_nt = None
    except (TypeError, ValueError):
        _asr_nt = None
    tmp_wav = ""
    try:
        tmp_wav, err = _extract_audio_wav(
            ffmpeg_path, video_path, start_sec, window_sec,
            result["sample_rate"], result["channels"],
        )
        if not tmp_wav:
            result["error"] = err or "音轨提取失败"
            # 禁止静默:提取失败与「模型未就绪」是两回事，必须区分开，否则用户会被引向错误方向
            result["asr_lines"] = "语音转写: 未执行（音轨提取失败，无法转写）"
            return result
        result["extract_ok"] = True
        # 步骤 3.5:语音识别模型状态（AUDIO-READ-001 阶段 3B 收尾补丁）
        # 放在提取成功之后:提取失败已在上方提前 return，不会带出误导性的「模型未下载」引导。
        # 铁律:只查状态 + 生成引导文案，绝不在此下载（下载必须用户显式确认）。
        result["asr_hint"] = _build_asr_hint(cfg)

        # ---- 步骤 4:静音检测（失败只标 silence_ok=False，不影响其它字段） ----
        threshold = float(cfg.get("audio_silence_threshold", -30))
        min_dur = float(cfg.get("audio_silence_min_duration", 0.5))
        try:
            sil = _detect_silence(ffmpeg_path, tmp_wav, window_sec, threshold, min_dur)
        except Exception as e:
            sil = {"ok": False, "message": f"静音检测异常:{e}", "segments": []}

        result["silence_ok"] = bool(sil.get("ok"))
        if sil.get("ok"):
            result["silence_segments"] = list(sil.get("segments") or [])
            result["speech_segments"] = _speech_from_silence(result["silence_segments"], window_sec)
        else:
            result["error"] = str(sil.get("message") or "静音检测失败")

        # ---- 步骤 5:语音转写（AUDIO-READ-001 阶段 2D）----
        # 位置约束:必须在 finally 删除 tmp_wav 之前完成，否则临时音频已不存在。
        # 铁律:转写任何失败都由 _transcribe_audio 内部吞掉并转成文字说明，
        #      绝不让异常溢出到这里（审查明确提醒:转写失败绝不阻塞画面帧返回）。
        try:
            # 阶段 2E:透传 asr_num_threads（配置缺失/非法时由 _transcribe_audio 回落默认，不影响转写）
            tr_obj, tr_text = _transcribe_audio(tmp_wav, _asr_nt)
        except Exception as e:
            # 双保险:即使 _transcribe_audio 的内部契约被未来改动破坏，也不让异常逃逸
            tr_obj, tr_text = None, f"语音转写: 失败（{type(e).__name__}: {e}）"
        result["asr_transcript"] = tr_obj
        result["asr_lines"] = tr_text
    finally:
        # 临时音频兜底清理:默认删除；audio_keep_temp=true 时保留并回传路径（便于用户排查）
        if tmp_wav and os.path.exists(tmp_wav):
            if keep_temp:
                result["kept_temp"] = tmp_wav
            else:
                _safe_remove(tmp_wav)
    return result


def render_asr_block(vres: Dict[str, Any]) -> str:
    """
    生成「语音转写透出块」供工具结果拼接（AUDIO-READ-001 阶段 2E 公共入口）

    背景（本轮核实结论）:
        extract_video_frames 的 report 已内嵌完整转写文字（含段落实体），
        正常路径下调用方直接拼 report 即可 → 本函数返回空串，绝不重复拼接，
        否则同一段转写会在工具结果里出现两遍。

    兜底:
        若 report 生成逻辑将来变更导致转写文字未进 report（例如只给标题行），
        本函数按 _format_asr_lines 同一格式就地补齐，保证
        「只要转写了，模型一定能读到段落实体」这条底线不被破坏。

    调用方（阶段 2E，三条链路）:
        - api_server.py   read_media 视频分支
        - orchestrator.py read_media 视频分支（tool_name 分支）

    :param vres: extract_video_frames 返回体
    :return: 待追加到工具结果的文本块；无需追加时返回空串
    """
    if not isinstance(vres, dict):
        return ""
    report = vres.get("report") or vres.get("message") or ""
    # 成功/失败/未就绪任一状态都会带「语音转写」字样 → 说明已透出，不重复拼
    if isinstance(report, str) and "语音转写" in report:
        return ""
    tr = vres.get("asr_transcript")
    if isinstance(tr, dict):
        if tr.get("ok"):
            return _format_asr_lines(tr)
        return f"语音转写: 失败 — {str(tr.get('message') or '未知原因')}"
    return ""


def probe_video(video_path: str) -> Dict[str, Any]:
    """
    视频探测（阶段B 填实;本阶段为占位实现，返回明确文字，不做任何 ffmpeg 调用）

    :param video_path: 视频文件路径
    :return: {"ok": bool, "message": str, "meta": dict}
    """
    if not os.path.exists(video_path):
        return {"ok": False, "message": f"视频文件不存在: {video_path}", "meta": {}}

    ffprobe = find_ffmpeg("ffprobe")
    if ffprobe is None:
        return {
            "ok": False,
            "message": (
                "未检测到 ffprobe，视频信息读取不可用。已查找位置:\n"
                f"{_format_searched_paths()}\n"
                "请将 ffmpeg.exe / ffprobe.exe 放入上述任一目录后重启程序重试"
            ),
            "meta": {},
        }

    meta, err = _run_ffprobe(ffprobe, video_path)
    if meta is None:
        return {"ok": False, "message": err or "ffprobe 探测失败", "meta": {}}
    return {"ok": True, "message": "", "meta": meta}


def extract_video_frames(
    video_path: str,
    start: Optional[str] = None,
    duration: Optional[float] = None,
) -> Dict[str, Any]:
    """
    视频抽帧（阶段B 填实;本阶段为占位实现，返回明确文字，不做任何 ffmpeg 调用）

    阶段B 实现要点（详见执行步骤文件第六章 B4）:
        - 五道闸门:时间窗 → 抽帧间隔 → 最大帧数硬顶8 → 单帧上限 → 总量2MB
        - 停滞段分析:每秒取1帧缩至64x64灰度，帧差 MAD<阈值 且持续≥N秒 → 判为静止段
        - 智能抽帧:帧落点只取活动段，每段至少1帧;静止占比超阈值 → 降级为文字报告+1帧
        - 定位参数前置（-ss 放在 -i 之前）只解目标段，绝不全片解码

    :param video_path: 视频文件路径
    :param start: 起始时间，支持 "90" / "01:30" / "1:30:00"
    :param duration: 读取时长（秒），为空则用配置 video_window_seconds
    :return: {"ok": bool, "message": str, "frames": list, "report": str}
    """
    if not os.path.exists(video_path):
        return {"ok": False, "message": f"视频文件不存在: {video_path}", "frames": [], "report": ""}

    ffmpeg = find_ffmpeg("ffmpeg")
    if ffmpeg is None:
        return {
            "ok": False,
            "message": (
                "未检测到 ffmpeg，视频帧读取不可用。已查找位置:\n"
                f"{_format_searched_paths()}\n"
                "请将 ffmpeg.exe / ffprobe.exe 放入上述任一目录后重启程序重试"
            ),
            "frames": [],
            "report": "",
        }
    ffprobe = find_ffmpeg("ffprobe")
    if ffprobe is None:
        return {
            "ok": False,
            "message": (
                "未检测到 ffprobe，视频信息读取不可用。已查找位置:\n"
                f"{_format_searched_paths()}\n"
                "请将 ffmpeg.exe / ffprobe.exe 放入上述任一目录后重启程序重试"
            ),
            "frames": [],
            "report": "",
        }

    cfg = get_media_config()

    # 1. 探测视频元信息
    meta, err = _run_ffprobe(ffprobe, video_path)
    if meta is None:
        return {"ok": False, "message": err or "ffprobe 探测失败", "frames": [], "report": ""}

    video_dur = float(meta.get("duration") or 0.0)

    # 2. 时间窗解析（纯秒 / 分:秒 / 时:分:秒）
    start_sec, e1 = _parse_time_spec(start)
    if e1:
        return {"ok": False, "message": e1, "frames": [], "report": ""}
    dur_val, e2 = _parse_time_spec(duration)
    if e2:
        return {"ok": False, "message": e2, "frames": [], "report": ""}
    default_window = float(cfg.get("video_window_seconds", 30))
    window_sec = dur_val if (duration not in (None, "") and dur_val > 0) else default_window
    requested_window_sec = window_sec   # 用户请求的窗口时长，跳帧失败回显用（FIX-VIDEO-DENSITY-009）
    # 起点超限判断:加容差，避免 start 与片尾只差零点几秒时未命中判断、却被裁成极小窗口后抽帧失败
    tolerance = float(cfg.get("video_start_tolerance", 0.5))
    if video_dur > 0 and start_sec > 0 and start_sec >= video_dur - tolerance:
        return {"ok": False,
                "message": (
                    f"起始时间 {start_sec:.2f}s 超出或接近视频总时长 {video_dur:.2f}s"
                    f"（容差 {tolerance:.2f}s），无法抽帧"
                ),
                "frames": [], "report": ""}
    if video_dur > 0:
        window_sec = min(window_sec, max(0.0, video_dur - start_sec))
    if window_sec <= 0:
        window_sec = default_window

    # 2.5 音轨路（AUDIO-READ-001 阶段 1）:L1 音轨提取 + L2 静音检测，零新增依赖
    # 铁律:音轨路任何失败都不得影响画面抽帧；临时音频在 _analyze_audio_route 的 finally 内清理
    # 退化路径:audio_enabled=false / 无音轨 / 提取失败 / 静音检测失败 → speech_segments 为空，
    #          后续静止降级判断自动退回「只按画面判断」，与改造前完全一致
    audio_info = _analyze_audio_route(ffmpeg, ffprobe, video_path, start_sec, window_sec, cfg)
    silence_segments: List[Dict[str, Any]] = list(audio_info.get("silence_segments") or [])
    speech_segments: List[Dict[str, Any]] = list(audio_info.get("speech_segments") or [])
    # 对外返回的 audio 子键（AUDIO-READ-001 阶段 1 新增，纯增字段，对既有调用方零破坏）
    # 无音轨时 has_audio=False 且 error 为空串（「没有音轨」是正常情况，不是错误）
    audio_public: Dict[str, Any] = {
        "has_audio": bool(audio_info.get("has_audio")),
        "extract_ok": bool(audio_info.get("extract_ok")),
        "silence_ok": bool(audio_info.get("silence_ok")),
        "codec": str(audio_info.get("codec") or ""),
        "channels": int(audio_info.get("channels") or 0),
        "sample_rate": int(audio_info.get("sample_rate") or 0),
        "duration": float(audio_info.get("duration") or 0.0),
        "silence_segments": silence_segments,
        "speech_segments": speech_segments,
        "error": str(audio_info.get("error") or ""),
        "kept_temp": str(audio_info.get("kept_temp") or ""),
        # 语音识别缺失引导文案（阶段 3B）:模型就位时为空串，调用方可据此判断是否需要提示用户
        "asr_hint": str(audio_info.get("asr_hint") or ""),
        # 语音转写结果（阶段 2D）:未转写为 None，结构照 asr_engine.transcribe() 契约
        "asr_transcript": audio_info.get("asr_transcript"),
    }

    # 3. 停滞段扫描（失败不阻断，退化全窗口活动）
    scan = _scan_static_segments(ffmpeg, video_path, start_sec, window_sec)
    if scan.get("ok"):
        static_ratio = float(scan.get("static_ratio", 0.0))
        static_segments = scan.get("static_segments", []) or []
        active_segments = scan.get("active_segments", []) or [{"start": 0.0, "end": window_sec}]
        scan_message = ""
    else:
        static_ratio = 0.0
        static_segments = []
        active_segments = [{"start": 0.0, "end": window_sec}]
        scan_message = str(scan.get("message") or "")

    # 4. 五道闸门 + 抽帧落点选择
    smart = bool(cfg.get("smart_sampling", True))
    max_frames = int(cfg.get("video_max_frames", 30)) or 30
    interval = float(cfg.get("video_frame_interval", 10)) or 10.0
    dominant = float(cfg.get("static_dominant_ratio", 0.95))

    # FIX-VIDEO-DENSITY-010:抽帧密度改为「每秒 fps 帧」，并用 max(min_frames, 计算值) 统一保底
    # （原式 int(window_sec/interval) or 1 在 window_sec < interval 时恒得 1，造成 9.9s 得 3 帧、10.0s 得 1 帧的断崖）
    fps = float(cfg.get("video_frames_per_second", 1.0)) or 1.0
    min_frames = int(cfg.get("video_min_frames", 3)) or 3
    target_n = max(1, int(round(window_sec * fps)))
    n = max(1, min(max_frames, max(min_frames, target_n)))

    is_static_content = smart and static_ratio >= dominant

    # 【AUDIO-READ-001 阶段 1 · 核心修正】静止降级交叉音轨判断
    # 缺陷:原逻辑「画面静止 → 直接跳过不抽帧」，把"界面不动但人在讲"的段落整段丢弃
    #      （50 秒安装视频静止占比 63.3%，其中相当一部分是讲解静止界面）。
    # 修正:静止段若与有声段重叠 > 0.5 秒，判为"讲解中的静态画面"，**必须保留抽帧**。
    # 退化:audio_enabled=false / 无音轨 / 音轨提取失败 / 静音检测失败 → speech_segments 为空
    #      → audible_static 必为空 → 三个分支与原实现逐字一致，零回归。
    # 开关:smart_sampling=false 时不做交叉判断（沿用原全窗口等距逻辑）。
    audible_static: List[Dict[str, Any]] = []
    if smart and speech_segments and static_segments:
        for _sg in static_segments:
            try:
                _s = float(_sg.get("start", 0.0))
                _e = float(_sg.get("end", 0.0))
            except (TypeError, ValueError):
                continue
            # 同一坐标系（窗口内相对秒）直接比对，无需换算
            if _e > _s and _is_segment_audible(_s, _e, speech_segments):
                audible_static.append({"start": _s, "end": _e, "duration": round(_e - _s, 2)})

    if audible_static:
        # 存在「静止但有人讲」的段落:不再整体降级，有声静止段按独立间隔采样
        # AUDIO-READ-001 阶段1 补充（用户定档）:静止区改「2 秒 1 帧」
        #   原实现把有声静止段并入活动池统一用 1/fps（1 秒 1 帧），50 秒视频实测 26 帧里 15 帧在静止区，
        #   token 约 5 万。静止画面本身无变化，放宽到 2 秒 1 帧不丢信息，帧数降到 18 左右、token 约 3.5 万。
        # 关键约束:活动段仍按 1/fps 抽（不动，零回归）;audio_static_frame_interval<=0 时跟随 fps 退化。
        is_static_content = False
        active_interval = (1.0 / fps) if fps > 0 else interval
        static_interval = _resolve_static_interval(cfg, active_interval)
        # 两路分别采样（各自间隔不同），合并去重后统一按 max_frames 截断
        _picks_active = _sample_from_active(active_segments, start_sec, window_sec,
                                            active_interval, max_frames)
        _picks_static = _sample_from_active(audible_static, start_sec, window_sec,
                                            static_interval, max_frames)
        timestamps = _cap_timestamps(list(_picks_active) + list(_picks_static), max_frames)
        if not timestamps:
            # 兜底:两路都空时退回全窗口等距采样（不允许空时间表）
            timestamps = _sample_from_active(
                [{"start": 0.0, "end": round(window_sec, 2)}],
                start_sec, window_sec, active_interval, max_frames)
    elif is_static_content:
        # 静态内容（且确认无人讲）:降级为文字报告，但仍抽 min_frames 帧（FIX-VIDEO-DENSITY-010:1 帧 → 3 帧）
        n = max(1, min(max_frames, min_frames))
        step = window_sec / n
        timestamps = [start_sec + step * (i + 0.5) for i in range(n)]
    elif smart and static_segments:
        # 智能抽帧:活动段按每秒 fps 帧取（FIX-VIDEO-DENSITY-010:不再按 10 秒间隔）
        inner_interval = (1.0 / fps) if fps > 0 else interval
        timestamps = _sample_from_active(active_segments, start_sec, window_sec, inner_interval, max_frames)
    else:
        # 全窗口等距:step 等距结构不变，timestamps 仍是 float 列表
        step = window_sec / n
        timestamps = [start_sec + step * (i + 0.5) for i in range(n)]
    if not timestamps:
        timestamps = [start_sec + min(window_sec / 2.0, 1.0)]

    # 5. 逐帧抽取 + 三级降级 + 总量红线
    frame_max_edge = int(cfg.get("video_frame_max_edge", 1568))
    frame_max_kb = int(cfg.get("video_frame_max_kb", 350))
    quality_steps = list(cfg.get("media_image_quality_steps") or [85, 75, 60, 45])
    total_max_mb = float(cfg.get("video_total_max_mb", 12.0))
    total_limit = int(total_max_mb * 1024 * 1024)

    frames: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    total_bytes = 0
    # 质量下限（FIX-VIDEO-DENSITY-010，用户定档 640/60）:仅拦"被缩放/降质过的帧"，原始帧直接放行
    # FIX-VIDEO-DENSITY-010-C（P0-②）:原先对所有帧无条件校验，导致 320x240 等原始小帧被整体判死（一帧都读不出）
    floor_edge = int(cfg.get("video_quality_floor_edge", 640))
    floor_quality = int(cfg.get("video_quality_floor_quality", 60))
    for ts in timestamps:
        b64, fmeta = _extract_frame_b64(ffmpeg, video_path, ts, frame_max_edge, frame_max_kb, quality_steps)
        if not b64:
            skipped.append({"timestamp": round(ts, 2), "reason": fmeta.get("reason", "抽帧失败")})
            continue
        # 质量下限校验（FIX-VIDEO-DENSITY-010-F:判定逻辑抽到 _check_quality_floor，便于单测）
        # 仅拦"被缩放/降质过的帧"，原始帧直接放行（320x240 原始小视频不再被整体判死）
        below_floor, floor_reason = _check_quality_floor(fmeta, floor_edge, floor_quality, quality_steps)
        if below_floor:
            skipped.append({"timestamp": round(ts, 2), "reason": floor_reason})
            continue
        est = len(b64) * 3 // 4  # base64 → 原始字节估算
        if frames and total_bytes + est > total_limit:
            skipped.append({"timestamp": round(ts, 2), "reason": "帧总量超红线，已丢弃后续帧"})
            continue
        total_bytes += est
        frames.append({"b64": b64, "meta": fmeta, "timestamp": round(ts, 2)})

    # token 预算削减（FIX-VIDEO-DENSITY-010）:超预算时保留首尾帧 + 均匀削减中间帧
    token_budget = int(cfg.get("video_token_budget", 100000)) or 100000
    tokens_pixels = int(cfg.get("video_token_pixels_per_token", 750)) or 750
    tokens_bytes = int(cfg.get("video_token_bytes_per_token", 200)) or 200
    budget_cut = 0
    if frames:
        est_tokens = sum(
            _estimate_frame_tokens(f.get("meta") or {}, len(f["b64"]), tokens_pixels, tokens_bytes)
            for f in frames
        )
        if est_tokens > token_budget and len(frames) > 2:
            keep = int(len(frames) * token_budget / float(est_tokens))
            keep = max(2, min(keep, len(frames)))
            if keep < len(frames):
                budget_cut = len(frames) - keep
                step_i = (len(frames) - 1) / float(keep - 1)
                idxs = sorted({int(round(i * step_i)) for i in range(keep)})
                frames = [frames[k] for k in idxs if 0 <= k < len(frames)]
                total_bytes = sum(len(f["b64"]) * 3 // 4 for f in frames)

    if not frames:
        # 回显请求窗口（FIX-VIDEO-DENSITY-009）:便于判断是窗口过短、起点接近片尾还是抽帧本身失败
        _dur_txt = f"{video_dur:.2f}s" if video_dur > 0 else "未知"
        msg = (
            f"抽帧全部失败或超限，未获得可用帧"
            f"（请求起点 {start_sec:.2f}s，请求时长 {requested_window_sec:.2f}s，"
            f"实际窗口 {window_sec:.2f}s，视频总时长 {_dur_txt}）"
        )
        if scan_message:
            msg += f"；{scan_message}"
        # 跳过原因透出（FIX-VIDEO-DENSITY-010-F）
        # 原实现此处直接 return，"跳过帧: {skipped}" 明细写在正常返回路径（if skipped 之后），
        # 导致全帧被拦时用户只看到"抽帧全部失败"，看不到任何一条原因。
        # 现把明细拼进失败 message:最多列前 5 条，超出写「…等共 N 条」，避免长视频刷屏。
        if skipped:
            _shown = skipped[:5]
            _detail = "；".join(
                f"{s.get('timestamp')}s（{s.get('reason')}）" for s in _shown
            )
            msg += f"；跳过帧共 {len(skipped)} 帧: {_detail}"
            if len(skipped) > 5:
                msg += f"…等共 {len(skipped)} 条"
        return {"ok": False, "message": msg, "frames": [], "report": "",
                "audio": audio_public, "asr_transcript": audio_public.get("asr_transcript")}

    # 6. 登记为「视频帧」类型（供消息构造层补插 user 多模态消息）
    for fr in frames:
        register_media("video_frame", video_path, fr["b64"],
                       {**fr["meta"], "timestamp": fr["timestamp"]})

    # 7. 生成文字报告（含静止段、停顿段、坏帧检测、总时长与占比）
    # 坏帧检测（FIX-VIDEO-DENSITY-010）:只检测不修复，失败不阻断主流程
    black_pix_th = float(cfg.get("video_black_frame_pix_th", 0.10))
    black_min_dur = float(cfg.get("video_black_frame_min_dur", 0.1))
    black_res = _detect_black_segments(ffmpeg, video_path, start_sec, window_sec, black_pix_th, black_min_dur)
    black_segs = black_res.get("segments", []) if black_res.get("ok") else []

    cover_pct = (window_sec / video_dur * 100.0) if video_dur > 0 else 0.0
    lines = [
        f"视频: {os.path.basename(video_path)}",
        f"分辨率: {meta.get('width')}x{meta.get('height')}｜帧率: {meta.get('fps')}｜时长: {meta.get('duration')}s",
        f"视频总时长: {video_dur:.2f}s" if video_dur > 0 else "视频总时长: 未知",
        f"读取窗口: 起点 {start_sec:.2f}s，时长 {window_sec:.2f}s（占全片 {cover_pct:.1f}%）",
        # 音轨行 + 静音段行（AUDIO-READ-001 阶段 1）
        # 静音段只统计本次读取窗口内的部分，口径与「停顿段」完全一致（不统计全片）
        str(audio_info.get("audio_line") or "音轨: 无"),
        # detected 传 silence_ok:未检测（开关关闭/无音轨/检测失败）时输出「静音段: 未检测」，
        # 绝不把"没检测"说成"无静音"（那会被误读成整段都有人讲话）
        _format_silence_line(silence_segments, window_sec,
                             detected=bool(audio_info.get("silence_ok"))),
        # 语音识别引导（AUDIO-READ-001 阶段 3B）:仅在「有音轨且模型未就位」时非空，
        # 模型已安装或音轨关闭时不输出，避免污染正常报告。
        *([str(audio_info.get("asr_hint"))] if audio_info.get("asr_hint") else []),
        # 语音转写行（AUDIO-READ-001 阶段 2D）:禁止静默 —— 只要音轨路走过，
        # 无论成功 / 未就绪 / 失败 / 开关关闭 / 无音轨，都有明确一行说明。
        *([str(audio_info.get("asr_lines"))] if audio_info.get("asr_lines") else []),
        ("坏帧检测: " + ("发现 %d 处黑帧（时间点: %s）" % (
            len(black_segs), "；".join([f"{b['start']}-{b['end']}s" for b in black_segs]))
        ) if black_segs else ("坏帧检测: 无" if black_res.get("ok") else
                              f"坏帧检测: 未完成（{black_res.get('message') or '未知原因'}）")),
    ]
    if scan.get("ok"):
        if static_segments:
            segs_txt = "；".join([f"{s['start']}-{s['end']}s({s['duration']}s)" for s in static_segments])
            lines.append(f"静止段: {segs_txt}")
            # 停顿段（FIX-VIDEO-DENSITY-010 方案 3.4 要求:用户要"有没有停顿帧"）
            lines.append(f"停顿段: 发现 {len(static_segments)} 处（时间段: {segs_txt}）")
        else:
            lines.append("静止段: 无")
            lines.append("停顿段: 无")
        lines.append(f"静止占比: {static_ratio * 100:.1f}%")
    elif scan_message:
        lines.append(f"停滞扫描未完成: {scan_message}")
        lines.append("停顿段: 未完成")
    if is_static_content:
        lines.append(f"判定: 静态内容（静止占比超阈值），已降级为 {len(frames)} 帧代表帧")
    lines.append(f"实抽帧数: {len(frames)}，时间戳(s): {[f['timestamp'] for f in frames]}")
    # token 预算削减说明（FIX-VIDEO-DENSITY-010 方案六风险项）
    if budget_cut > 0:
        lines.append(f"因 token 预算削减 {budget_cut} 帧（预算 {token_budget}，保留首尾与均匀中间帧）")
    if skipped:
        lines.append(f"跳过帧: {skipped}")
    # 超窗分段提示（FIX-VIDEO-DENSITY-010-B）:仅当用户未传 start 且视频长于本次读取窗口时才提示
    if start_sec <= 0 and video_dur > window_sec + 0.01:
        # 时长单位自适应（FIX-VIDEO-DENSITY-010-B）:不足 60 秒直接显示秒，超过 60 秒才显示分钟，避免出现"0.08 分钟"
        if video_dur < 60:
            _dur_disp = f"{video_dur:.2f}s"
        else:
            _dur_disp = f"{video_dur / 60.0:.1f} 分钟（{video_dur:.0f}s）"
        lines.append(
            f"⚠️ 本视频共 {_dur_disp}，本次仅读取前 {window_sec:.2f}s；"
            f"如需其它片段请传 start 参数分段读取"
        )
    report = "\n".join(lines)

    return {"ok": True, "message": report, "frames": frames, "report": report,
            "audio": audio_public, "asr_transcript": audio_public.get("asr_transcript")}


# 模块对外导出清单（供 api_server / orchestrator 统一引用）
__all__ = [
    "get_media_config",
    "register_media",
    "take_media",
    "clear_media",
    "peek_media_count",
    "media_image_to_base64",
    "probe_video",
    "extract_video_frames",
    "find_ffmpeg",
    "VIDEO_EXTENSIONS",
    "MEDIA_DEFAULTS",
    "render_asr_block",
]