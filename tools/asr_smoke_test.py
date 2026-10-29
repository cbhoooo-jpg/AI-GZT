# tools/asr_smoke_test.py
# AUDIO-READ-001 阶段2A-1 最小验证脚本:独立可跑，不依赖项目任何模块。
# 用法: python -X utf8 tools/asr_smoke_test.py <16k单声道wav路径>
# 职责: 加载 SenseVoice(int8) + SileroVAD → VAD分段 → 逐段识别 → 输出段级时间戳与文本。
import os
import sys
import time
import wave
import array

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(BASE_DIR, "models", "asr", "sensevoice-small")
MODEL_PATH = os.path.join(MODEL_DIR, "model.int8.onnx")
TOKENS_PATH = os.path.join(MODEL_DIR, "tokens.txt")
VAD_PATH = os.path.join(MODEL_DIR, "silero_vad.int8.onnx")


def check_model_files():
    """模型缺失时给明确中文提示并安全退出，绝不抛异常。
    VAD 为可选项:模型 + tokens 必须存在；VAD 缺失时降级为整段识别，不阻断验证。
    """
    missing = [p for p in (MODEL_PATH, TOKENS_PATH) if not os.path.isfile(p)]
    if not missing:
        return True
    print("【模型缺失】以下文件不存在，无法进行识别验证:")
    for p in missing:
        print("  缺少:", p)
    print("请先将 model.int8.onnx / tokens.txt 放入:")
    print("  ", MODEL_DIR)
    print("（silero_vad.int8.onnx 为可选项，缺失时自动降级为整段识别）")
    return False


def read_wav_16k(path):
    """读取 wav → 16bit 单声道 16k 的 int16 样本列表（仅本验证脚本使用）。"""
    with wave.open(path, "rb") as f:
        channels = f.getnchannels()
        sampwidth = f.getsampwidth()
        framerate = f.getframerate()
        frames = f.readframes(f.getnframes())
    if sampwidth != 2:
        raise ValueError("仅支持 16bit PCM wav，当前 sampwidth=%d" % sampwidth)
    samples = array.array("h")
    samples.frombytes(frames)
    if channels > 1:
        samples = array.array("h", samples[::channels])
    if framerate != 16000:
        ratio = float(framerate) / 16000.0
        count = int(len(samples) / ratio)
        samples = array.array("h", [samples[int(i * ratio)] for i in range(count)])
    return samples.tolist()
def build_recognizer():
    """构建 SenseVoice 识别器（int8 ONNX）。"""
    import sherpa_onnx
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=MODEL_PATH,
        tokens=TOKENS_PATH,
        num_threads=2,
        sample_rate=16000,
        language="zh",   # 中文优先；中英混说时 SenseVoice 自带多语种能力
        use_itn=True,    # 逆文本正则化:把"一二三"转成"123"
        debug=False,
        provider="cpu",
    )


def build_vad():
    """构建 SileroVAD（int8 ONNX），用于把长音频切分成语音段。"""
    import sherpa_onnx
    cfg = sherpa_onnx.VadModelConfig()
    cfg.silero_vad.model = VAD_PATH
    cfg.silero_vad.threshold = 0.5
    cfg.silero_vad.min_silence_duration = 0.5
    cfg.silero_vad.min_speech_duration = 0.25
    cfg.silero_vad.max_speech_duration = 20.0
    cfg.sample_rate = 16000
    cfg.num_threads = 1
    cfg.provider = "cpu"
    return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)


def transcribe(audio_path):
    """识别入口（VAD 可选）:
    - VAD 文件存在 → VAD 分段 → 逐段识别（MODE=VAD，段级时间戳）
    - VAD 文件缺失 → 整段识别（MODE=WHOLE，单段覆盖整条音频）
    返回 (segments, total_sec, mode)
    """
    samples = read_wav_16k(audio_path)
    total_sec = len(samples) / 16000.0

    recognizer = build_recognizer()

    # VAD 可选:文件缺失时整段识别，核心能力（能否识别中文）验证不受 VAD 影响
    if not os.path.isfile(VAD_PATH):
        print("MODE=WHOLE（未找到 VAD 模型，降级为整段识别）")
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples)
        recognizer.decode_stream(stream)
        text = (stream.result.text or "").strip()
        whole = [{"start": 0.0, "end": round(total_sec, 2), "text": text}] if text else []
        return whole, total_sec, "WHOLE"

    print("MODE=VAD（使用 SileroVAD 分段识别）")
    vad = build_vad()

    window = 512  # SileroVAD 固定窗口（16k 采样下 32ms）
    segments = []
    # 分批喂入，避免一次性构造超大数组
    for i in range(0, len(samples), window):
        chunk = samples[i:i + window]
        if not chunk:
            break
        vad.accept_waveform(chunk)
        while not vad.empty():
            seg = vad.front
            seg_samples = list(seg.samples)
            start_sec = seg.start / 16000.0
            end_sec = start_sec + len(seg_samples) / 16000.0
            vad.pop()

            stream = recognizer.create_stream()
            stream.accept_waveform(16000, seg_samples)
            recognizer.decode_stream(stream)
            text = (stream.result.text or "").strip()
            if text:
                segments.append({"start": round(start_sec, 2),
                                 "end": round(end_sec, 2),
                                 "text": text})
    # 收尾:冲刷 VAD 缓冲区中残留的语音段
    vad.flush()
    while not vad.empty():
        seg = vad.front
        seg_samples = list(seg.samples)
        start_sec = seg.start / 16000.0
        end_sec = start_sec + len(seg_samples) / 16000.0
        vad.pop()

        stream = recognizer.create_stream()
        stream.accept_waveform(16000, seg_samples)
        recognizer.decode_stream(stream)
        text = (stream.result.text or "").strip()
        if text:
            segments.append({"start": round(start_sec, 2),
                             "end": round(end_sec, 2),
                             "text": text})

    return segments, total_sec, "VAD"


def main():
    if len(sys.argv) < 2:
        print("用法: python -X utf8 tools/asr_smoke_test.py <16k单声道wav路径>")
        return 2

    audio_path = sys.argv[1]
    if not os.path.isfile(audio_path):
        print("【音频缺失】文件不存在:", audio_path)
        return 2

    if not check_model_files():
        return 3

    print("=" * 60)
    print("音频:", audio_path)
    print("模型:", MODEL_DIR)
    print("=" * 60)

    t0 = time.time()
    try:
        segments, total_sec, mode = transcribe(audio_path)
    except Exception as e:
        print("【识别失败】", type(e).__name__, ":", e)
        return 4
    elapsed = time.time() - t0

    print("MODE=%s" % mode)
    print("音频总时长: %.2f 秒" % total_sec)
    print("识别到语音段: %d 段" % len(segments))
    print("-" * 60)
    for idx, s in enumerate(segments, 1):
        print("[%d] %.2fs ~ %.2fs : %s" % (idx, s["start"], s["end"], s["text"]))
    if not segments:
        if mode == "WHOLE":
            print("（整段识别未返回文本:模型或音频可能异常，请检查）")
        else:
            print("（未识别到语音内容:静音/正弦波测试音频属正常现象，管线已跑通）")
    print("-" * 60)
    print("总耗时: %.2f 秒" % elapsed)
    return 0


if __name__ == "__main__":
    sys.exit(main())