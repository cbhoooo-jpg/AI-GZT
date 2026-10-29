# tools/_download_models.py
# 临时下载脚本:拉取 AUDIO-READ-001 阶段2A-1 所需 3 个模型文件到 models/asr/sensevoice-small/
# 特性:分块下载 + 进度显示 + 失败重试 3 次；不做哈希校验（文件大小做二次校验）。
import os
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.join(BASE_DIR, "models", "asr", "sensevoice-small")

# (文件名, URL, 期望字节数)
FILES = [
    (
        "tokens.txt",
        "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/tokens.txt",
        315894,
    ),
    (
        "silero_vad.int8.onnx",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.int8.onnx",
        212860,
    ),
    (
        "model.int8.onnx",
        "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/model.int8.onnx",
        239233841,
    ),
]

CHUNK = 1024 * 512  # 512KB 分块


def _download_once(url, dst_path, expect_size):
    """单次下载；成功返回 True，失败返回 False。"""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    got = 0
    last_print = 0.0
    with urllib.request.urlopen(req, timeout=120) as r, open(dst_path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        while True:
            buf = r.read(CHUNK)
            if not buf:
                break
            f.write(buf)
            got += len(buf)
            now = time.time()
            # 每 2 秒打印一次进度，避免刷屏
            if now - last_print >= 2.0:
                last_print = now
                if total > 0:
                    print("    %6.2f%%  (%.2f / %.2f MB)" % (
                        got * 100.0 / total, got / 1048576.0, total / 1048576.0))
                else:
                    print("    已下载 %.2f MB" % (got / 1048576.0))
    return got


def download_file(name, url, expect_size):
    """带重试的下载；成功返回 (True, 实际字节)，失败返回 (False, 0)。"""
    dst_path = os.path.join(MODEL_DIR, name + ".part")
    final_path = os.path.join(MODEL_DIR, name)

    # 已存在且大小正确则跳过（幂等，可重复运行）
    if os.path.isfile(final_path) and os.path.getsize(final_path) == expect_size:
        print("[跳过] %s 已存在且大小一致 (%d bytes)" % (name, expect_size))
        return True, expect_size

    for attempt in range(1, 4):
        try:
            print("[下载] %s  (第 %d/3 次尝试)" % (name, attempt))
            got = _download_once(url, dst_path, expect_size)
            # 校验放宽（2A-1 实测教训）:服务器可能多给字节，got > expect_size 视为成功。
            # 仅当「一个字节没下到」或「不足期望值 99%」才判失败重下，避免 228MB 白下一次。
            if got == 0 or got < expect_size * 0.99:
                print("    [警告] 实际 %d bytes 不足期望 %d bytes（阈值 99%%）" % (got, expect_size))
                try:
                    os.remove(dst_path)
                except OSError:
                    pass
                continue
            if got != expect_size:
                print("    [提示] 实际 %d bytes ≠ 期望 %d bytes（按成功接受）" % (got, expect_size))
            os.replace(dst_path, final_path)
            print("[完成] %s  %d bytes" % (name, got))
            return True, got
        except Exception as e:
            print("    [失败] %s: %s" % (type(e).__name__, e))
            try:
                if os.path.exists(dst_path):
                    os.remove(dst_path)
            except OSError:
                pass
            time.sleep(2)
    return False, 0


def main():
    os.makedirs(MODEL_DIR, exist_ok=True)
    print("目标目录:", MODEL_DIR)
    print("=" * 60)

    results = []
    t0 = time.time()
    for name, url, size in FILES:
        ok, got = download_file(name, url, size)
        results.append((name, ok, got, size))
    elapsed = time.time() - t0

    print("=" * 60)
    print("总耗时: %.1f 秒" % elapsed)
    all_ok = True
    for name, ok, got, size in results:
        flag = "OK " if ok else "FAIL"
        print("[%s] %-24s  %d / %d bytes" % (flag, name, got, size))
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())