# -*- coding: utf-8 -*-
"""
语音识别（ASR）推理层引擎（AUDIO-READ-001 阶段 2C）

职责:
    1. 本项目【唯一】import sherpa_onnx 的地方;asr_manager.py 保持纯文件管理
    2. 懒加载 239MB SenseVoice 模型，进程内缓存，避免启动即加载重型依赖
    3. VAD 可选:有 silero_vad.int8.onnx 走分段识别（段级时间戳）；
       无 VAD 自动降级为整段识别，绝不因缺 VAD 报错
    4. 全程 try/except Exception，失败一律返回 {"ok": False, "message": "<中文原因>"}，
       任何情况下不向上抛异常

对外 API（四个）:
    load_model()            -> {"ok": bool, "message": str, "vad_enabled": bool}
    transcribe(audio_path)  -> 成功 {"ok": True, "segments": [...], "full_text": str,
                                    "duration": float, "vad_used": bool, "elapsed": float}
                               失败 {"ok": False, "message": str, "segments": [], "full_text": ""}
    is_ready()              -> bool（只查文件，不加载模型）
    reset()                 -> None（释放已加载模型，供测试 / 重载）

铁律:
    - 路径与文件名常量全部复用 asr_manager（禁止硬编码路径）
    - 本轮只支持 wav（mp4/aac 提取属阶段 2D 范围，不在本模块做）
    - sherpa_onnx 只在函数体内 import，模块顶层不引入重型依赖

阶段 2A 已实测结论（本模块直接沿用，勿重新试错）:
    - SpeechSegment 只有 .start，没有 .end → 段尾用 start + len(samples)/16000 推算
    - sherpa_onnx.read_wave 不存在 → 用标准库 wave 自写
    - from_sense_voice(model, tokens, num_threads, sample_rate, language, use_itn)
    - VAD 非必需依赖，缺失时整段识别仍可逐字正确
"""
import array
import os
import threading
import time
import wave
from typing import Any, Dict, List, Optional, Tuple

# ==================== 模块常量 ====================
# SenseVoice / SileroVAD 均要求 16k 采样
SAMPLE_RATE = 16000
# SileroVAD 固定喂入窗口:16k 采样下 512 样本 = 32ms
VAD_WINDOW = 512
# 识别线程数（待阶段 2D 接入配置中心后改为可配置，当前先固定）
DEFAULT_NUM_THREADS = 2
# 语言与逆文本正则化（2A-1 实测:zh + use_itn=True 对中文 TTS 音频逐字一致）
DEFAULT_LANGUAGE = "zh"
DEFAULT_USE_ITN = True
# VAD 环形缓冲秒数（detector 内部缓冲时长，60 秒足够覆盖常规语音段）
VAD_BUFFER_SECONDS = 60
# VAD 语音判定阈值（阶段 2F-1 实测裁定）
# 0.5（旧值）过于迟钝:低音量句首被判为静音，导致段起点晚于真实语音，
#   实测 30 秒视频 6 段中 3 段句首被切、1 段整句只剩尾音（「浏览。」），
#   文字量 86 字（应然约 110 字，丢失率约 22%）。
# 0.35（现值）经 7 组 A/B 实测:同一视频 4 段、112 字，句首句尾完整，
#   「它能安全的修改代码操作浏览器」整句恢复；与 0.30 输出逐字相同，取较保守值。
# 注:段首回退（padding）经实测在降阈值后零收益，且在阈值偏高时会把上一句
#   尾音带入产生串音（实测出现「不出本期现在」），故不启用 padding。
VAD_THRESHOLD = 0.35
# VAD 环形缓冲秒数（detector 内部缓冲时长，60 秒足够覆盖常规语音段）
VAD_BUFFER_SECONDS = 60

# ==================== 进程级单例状态 ====================
# sherpa_onnx 模块对象（首次 load_model 成功后缓存，transcribe 直接复用，全项目仅此一处 import）
_sherpa = None
# sherpa_onnx.OfflineRecognizer 实例（239MB 模型载体，进程内只加载一份）
_recognizer = None
# sherpa_onnx.VadModelConfig 模板（detector 有状态，每次识别按此模板新建）
_vad_config = None
# 加载时的路径快照 (model_file, tokens_file, vad_file, num_threads)
# 与当前路径不一致说明模型被替换/重下，必须重载，不能复用旧模型；
# 阶段 2E 追加 num_threads:识别器构造时定线程数，换线程数必须重载（sherpa API 限制）
_loaded_key: Optional[Tuple[str, str, str, str]] = None
# 加载锁:避免并发请求同时加载 239MB 模型（双份内存 + 磁盘争用）
_lock = threading.Lock()


def _resolve_paths() -> Tuple[str, str, str, str]:
    """
    解析模型相关路径（全部复用 asr_manager，禁止硬编码）

    延迟 import asr_manager:避免把 asr_manager → media_reader 的依赖链
    在 import asr_engine 阶段就被提前拉起，保持模块加载轻量。

    :return: (model_dir, model_file, tokens_file, vad_file)
             返回规范落点，不保证文件存在（由调用方判定）
    """
    import asr_manager as _am
    model_dir = _am._resolve_model_dir()
    model_file = os.path.join(model_dir, _am.MODEL_FILENAME)
    tokens_file = os.path.join(model_dir, _am.TOKENS_FILENAME)
    vad_file = os.path.join(model_dir, _am.VAD_FILENAME)
    return model_dir, model_file, tokens_file, vad_file


def _read_wav_16k(path: str) -> List[int]:
    """
    读取 wav → 16bit 单声道 16k 的 int16 样本列表

    实现沿用 2A-1 已验证写法（tools/asr_smoke_test.py:read_wav_16k）:
        - 只接受 16bit PCM;其它位宽抛 ValueError，由上层捕获成中文 message
        - 多声道仅取第一声道（语音识别无需立体声）
        - 采样率非 16k 时做最近邻重采样（对语音识别精度足够）

    :param path: wav 文件绝对路径
    :return: int16 样本列表
    :raises ValueError: 采样位宽不是 16bit
    """
    with wave.open(path, "rb") as f:
        channels = f.getnchannels()
        sampwidth = f.getsampwidth()
        framerate = f.getframerate()
        frames = f.readframes(f.getnframes())
    if sampwidth != 2:
        raise ValueError("仅支持 16bit PCM 的 wav，当前采样位宽为 %d 字节" % sampwidth)
    samples = array.array("h")
    samples.frombytes(frames)
    if channels > 1:
        # 多声道:仅取第一声道
        samples = array.array("h", samples[::channels])
    if framerate != SAMPLE_RATE:
        # 最近邻重采样到 16k
        ratio = float(framerate) / float(SAMPLE_RATE)
        count = int(len(samples) / ratio)
        samples = array.array("h", [samples[int(i * ratio)] for i in range(count)])
    return samples.tolist()


def _empty_result(message: str, elapsed: float = 0.0) -> Dict[str, Any]:
    """构造统一失败返回体（保证四个键恒定存在，2D 侧无需做 None 判断）"""
    return {
        "ok": False,
        "message": message,
        "segments": [],
        "full_text": "",
        "duration": 0.0,
        "vad_used": False,
        "elapsed": round(elapsed, 2),
    }


def load_model(num_threads: Optional[int] = None) -> Dict[str, Any]:
    """
    加载（或复用已加载的）SenseVoice 模型 + VAD 配置

    设计要点:
        1. 加锁:并发请求不会同时加载 239MB 模型，避免双份内存
        2. 缓存判定用 (model_file, tokens_file, vad_file) 三元组:
           模型被删除后重新下载会替换同路径文件，只判 _recognizer 非空会一直用旧模型
        3. sherpa_onnx 只在函数体内 import:模块顶层不引入重型依赖，import asr_engine 很轻
        4. VAD 配置失败不影响主模型可用，仅降级为整段识别

    :return: {"ok": bool, "message": str, "vad_enabled": bool}
    """
    global _sherpa, _recognizer, _vad_config, _loaded_key

    result: Dict[str, Any] = {"ok": False, "message": "", "vad_enabled": False}

    # ---- 0) 解析线程数（阶段 2E:外部可传，缺省走模块默认）----
    # num_threads 是 sherpa 识别器的构造参数，只能在 load_model 阶段生效；
    # 传 0 / 负数 / 非法值一律回落到 DEFAULT_NUM_THREADS，绝不因配置错误导致识别失败。
    try:
        nt = int(num_threads) if num_threads else DEFAULT_NUM_THREADS
    except (TypeError, ValueError):
        nt = DEFAULT_NUM_THREADS
    if nt < 1:
        nt = DEFAULT_NUM_THREADS

    # ---- 1) 解析路径（复用 asr_manager，禁止硬编码）----
    try:
        model_dir, model_file, tokens_file, vad_file = _resolve_paths()
    except Exception as e:
        result["message"] = f"解析语音模型路径失败:{type(e).__name__}: {e}"
        return result

    # ---- 2) 模型与词表必须存在（VAD 可选）----
    missing = [p for p in (model_file, tokens_file) if not os.path.isfile(p)]
    if missing:
        names = "、".join(os.path.basename(p) for p in missing)
        result["message"] = (
            f"未找到语音模型文件，无法转写:缺少 {names}（模型目录:{model_dir}）；"
            "请到设置页的「语音识别模型」卡片点击下载"
        )
        return result

    vad_ok = os.path.isfile(vad_file)
    key = (model_file, tokens_file, vad_file if vad_ok else "", str(nt))

    # ---- 3) 缓存命中直接返回 ----
    with _lock:
        if _recognizer is not None and _loaded_key == key:
            result.update({
                "ok": True,
                "message": "语音模型已加载（缓存命中，无需重复加载）",
                "vad_enabled": _vad_config is not None,
            })
            return result

        # ---- 4) 延迟导入 sherpa_onnx ----
        try:
            import sherpa_onnx as _so
        except Exception as e:
            result["message"] = (
                f"缺少语音识别依赖 sherpa-onnx（{type(e).__name__}: {e}）；"
                "请运行程序目录下的「Python和依赖安装.bat」安装后重启本程序"
            )
            return result

        # ---- 5) 构建 SenseVoice 识别器（参数顺序与 2A-1 实测一致）----
        try:
            recognizer = _so.OfflineRecognizer.from_sense_voice(
                model=model_file,
                tokens=tokens_file,
                num_threads=nt,
                sample_rate=SAMPLE_RATE,
                language=DEFAULT_LANGUAGE,
                use_itn=DEFAULT_USE_ITN,
                debug=False,
                provider="cpu",
            )
        except Exception as e:
            result["message"] = f"加载语音识别模型失败:{type(e).__name__}: {e}"
            return result

        # ---- 6) 构建 VAD 配置模板（失败仅降级，不阻断主模型）----
        vad_cfg = None
        if vad_ok:
            try:
                cfg = _so.VadModelConfig()
                cfg.silero_vad.model = vad_file
                cfg.silero_vad.threshold = VAD_THRESHOLD
                cfg.silero_vad.min_silence_duration = 0.5
                cfg.silero_vad.min_speech_duration = 0.25
                cfg.silero_vad.max_speech_duration = 20.0
                cfg.sample_rate = SAMPLE_RATE
                cfg.num_threads = 1
                cfg.provider = "cpu"
                vad_cfg = cfg
            except Exception as e:
                print(f"⚠️ [asr_engine] VAD 配置构建失败，将降级为整段识别: {e}")
                vad_cfg = None

        _sherpa = _so
        _recognizer = recognizer
        _vad_config = vad_cfg
        _loaded_key = key

    vad_enabled = _vad_config is not None
    message = f"语音模型加载成功（{os.path.basename(model_file)}）"
    if vad_enabled:
        message += "，端点检测可用，按语音段分段识别"
    else:
        message += "；未找到端点检测文件，降级为整段识别（不影响识别准确度）"
    result.update({"ok": True, "message": message, "vad_enabled": vad_enabled})
    return result


def _recognize_samples(samples: List[int]) -> str:
    """
    对一段 16k 单声道样本做识别，返回清理后的文本

    :param samples: int16 样本列表
    :return: 识别文本（可能为空串）
    """
    stream = _recognizer.create_stream()
    stream.accept_waveform(SAMPLE_RATE, samples)
    _recognizer.decode_stream(stream)
    return (stream.result.text or "").strip()


def _transcribe_with_vad(samples: List[int]) -> List[Dict[str, Any]]:
    """
    VAD 分段识别:切出语音段 → 逐段识别 → 段级时间戳

    关键实现（2A-1/2A-2 实测结论，勿改）:
        - 每 512 样本喂一次 VAD（16k 下 32ms 窗口）
        - SpeechSegment 只有 .start，段尾用 start + len(samples)/16000 推算
        - 收尾必须 vad.flush()，否则尾段会被丢弃

    :param samples: 整条音频的 int16 样本列表
    :return: [{"start": float, "end": float, "text": str}, ...]
    """
    detector = _sherpa.VoiceActivityDetector(_vad_config, buffer_size_in_seconds=VAD_BUFFER_SECONDS)
    segments: List[Dict[str, Any]] = []

    det = detector  # 局部别名，避免上层误改全局

    def _drain() -> None:
        """取出 detector 中所有就绪的语音段并逐段识别"""
        while not det.empty():
            seg = det.front
            seg_samples = list(seg.samples)
            start_sec = seg.start / float(SAMPLE_RATE)
            end_sec = start_sec + len(seg_samples) / float(SAMPLE_RATE)
            det.pop()
            text = _recognize_samples(seg_samples)
            if text:
                segments.append({
                    "start": round(start_sec, 2),
                    "end": round(end_sec, 2),
                    "text": text,
                })

    for i in range(0, len(samples), VAD_WINDOW):
        chunk = samples[i:i + VAD_WINDOW]
        if not chunk:
            break
        det.accept_waveform(chunk)
        _drain()

    # 收尾:冲刷缓冲区中残留的语音段
    det.flush()
    _drain()
    return segments


def _transcribe_whole(samples: List[int], duration: float) -> List[Dict[str, Any]]:
    """
    整段识别（无 VAD 时的降级路径）

    :param samples: 整条音频的 int16 样本列表
    :param duration: 音频总时长（秒）
    :return: 单段结果列表；无文本时返回空列表
    """
    text = _recognize_samples(samples)
    if not text:
        return []
    return [{"start": 0.0, "end": round(duration, 2), "text": text}]


def transcribe(audio_path: str, num_threads: Optional[int] = None) -> Dict[str, Any]:
    """
    语音转写入口

    处理流程:
        1. 校验路径（存在 + .wav 后缀，本轮只支持 wav）
        2. 读 wav → 16k 单声道 int16 样本
        3. load_model()（懒加载，失败直接返回 ok=False）
        4. 有 VAD → 分段识别；无 VAD → 整段识别
        5. 拼接 full_text（不加分隔符，保证与原文逐字一致）

    :param audio_path: wav 文件路径（相对或绝对均可，内部转绝对）
    :param num_threads: 识别线程数（阶段 2E 新增，可选）；None 走 DEFAULT_NUM_THREADS，
                        保证 2C 已审查通过的调用方式完全兼容
    :return: 成功 {"ok": True, "segments": [...], "full_text": str,
                   "duration": float, "vad_used": bool, "elapsed": float}
             失败 {"ok": False, "message": str, "segments": [], "full_text": ""}
    """
    t0 = time.time()

    # ---- 1) 入参校验 ----
    raw = str(audio_path or "").strip()
    if not raw:
        return _empty_result("未提供音频文件路径", time.time() - t0)
    try:
        path = os.path.abspath(raw)
    except Exception as e:
        return _empty_result(f"音频路径无法解析:{type(e).__name__}: {e}", time.time() - t0)
    if not os.path.isfile(path):
        return _empty_result(f"音频文件不存在:{path}", time.time() - t0)
    if os.path.splitext(path)[1].lower() != ".wav":
        return _empty_result(
            f"当前版本只支持 wav 音频，收到:{os.path.basename(path)}"
            "（视频音轨自动提取将在后续阶段支持）",
            time.time() - t0,
        )

    # ---- 2) 读取样本（位宽/格式异常在这里转成中文提示）----
    try:
        samples = _read_wav_16k(path)
    except Exception as e:
        return _empty_result(f"读取音频失败:{type(e).__name__}: {e}", time.time() - t0)
    if not samples:
        return _empty_result("音频内容为空（未读到任何采样数据）", time.time() - t0)

    duration = len(samples) / float(SAMPLE_RATE)

    # ---- 3) 懒加载模型 ----
    loaded = load_model(num_threads=num_threads)
    if not loaded.get("ok"):
        res = _empty_result(str(loaded.get("message") or "语音模型加载失败"), time.time() - t0)
        res["duration"] = round(duration, 2)
        return res

    # ---- 4) 分段或整段识别 ----
    try:
        vad_used = _vad_config is not None
        if vad_used:
            segments = _transcribe_with_vad(samples)
        else:
            segments = _transcribe_whole(samples, duration)
    except Exception as e:
        res = _empty_result(f"语音识别失败:{type(e).__name__}: {e}", time.time() - t0)
        res["duration"] = round(duration, 2)
        return res

    # ---- 5) 汇总（直接拼接，不加分隔符，保证与原文逐字一致）----
    full_text = "".join(seg["text"] for seg in segments)
    return {
        "ok": True,
        "message": f"识别完成:共 {len(segments)} 段，音频 {round(duration, 2)} 秒",
        "segments": segments,
        "full_text": full_text,
        "duration": round(duration, 2),
        "vad_used": vad_used,
        "elapsed": round(time.time() - t0, 2),
    }


def is_ready() -> bool:
    """
    判断模型是否就位（只查文件，绝不加载模型）

    判据与 asr_manager.status() 的 installed 完全一致（存在 + 字节容差达标），
    保证「卡片显示已下载」与「能真正转写」两处口径统一。

    :return: True=模型与词表都在且字节达标
    """
    try:
        import asr_manager as _am
        _, model_file, tokens_file, _ = _resolve_paths()
        model_ok, _size = _am._check_file(model_file, _am._expected_size(_am.MODEL_FILENAME))
        tokens_ok, _tsize = _am._check_file(tokens_file, _am.EXPECTED_TOKENS_BYTES)
        return bool(model_ok and tokens_ok)
    except Exception as e:
        print(f"⚠️ [asr_engine] 检查模型就绪状态失败（按未就绪处理）: {e}")
        return False


def reset() -> None:
    """
    释放已加载模型（供测试 / 模型替换后重载使用）

    说明:仅清空引用并触发一次回收，不关闭进程级 sherpa_onnx 模块对象，
    避免后续再次加载时重复解析原生扩展。
    """
    global _recognizer, _vad_config, _loaded_key
    with _lock:
        _recognizer = None
        _vad_config = None
        _loaded_key = None
    try:
        import gc
        gc.collect()
    except Exception as e:
        print(f"⚠️ [asr_engine] 释放模型后回收内存失败（可忽略）: {e}")