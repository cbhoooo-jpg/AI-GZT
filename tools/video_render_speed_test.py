# -*- coding: utf-8 -*-
"""
video_render_speed_test.py — Playwright 渲染速度实测脚本（VIDEO-002）

用途:实测「渲染一条 60 秒视频」用 Playwright 截图 + ffmpeg 合成的真实耗时，
     对比两种方式:
       方式A · 逐帧截图（60s × 30fps = 1800 帧，每帧都是真实浏览器截图）
       方式B · 关键帧截图（每秒 1 帧 = 60 帧）+ ffmpeg 补间到 30fps

性质:独立验证脚本。不 import 项目内任何模块，不修改任何现有代码/配置。
     仅在被调用时创建自己的输出目录（默认落在 上传文件夹/ 下）。

用法:
    python tools/video_render_speed_test.py                     # 完整实测（A + B）
    python tools/video_render_speed_test.py --skip-a            # 只测方式B
    python tools/video_render_speed_test.py --max-a-frames 120  # 冒烟:A 只截 120 帧
    python tools/video_render_speed_test.py --interp            # B 追加 minterpolate 真实补间对比
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

# 中文 Windows 控制台默认 GBK，脚本内 emoji/中文提示会抛 UnicodeEncodeError
# 掩盖真实异常。此处强制 stdout/stderr 为 UTF-8（errors=replace 兜底，绝不崩）。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 项目根目录（本脚本位于 <项目根>/tools/ 下）
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_ffmpeg():
    """三级兜底定位 ffmpeg:imageio-ffmpeg → 系统 PATH → 项目 bin/ffmpeg.exe。

    返回 (可执行文件绝对路径, 来源标签)；全部失败则抛 RuntimeError。
    说明:此处刻意不复用 video_editor_core.find_ffmpeg()（它是二级、且不含项目自带 bin），
         实测脚本需要"一定找得到"，故在本文件内做三级兜底，不修改项目内核。
    """
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe, "imageio-ffmpeg"
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe, "sys-path"
    exe = os.path.join(PROJECT_ROOT, "bin", "ffmpeg.exe")
    if os.path.isfile(exe):
        return exe, "project-bin"
    raise RuntimeError("未找到 ffmpeg（imageio-ffmpeg / PATH / bin/ffmpeg.exe 均不可用）")
# ======================================================================
# 场景 HTML 模板（模拟 MVP 形态:背景 + 角色 + 工作台界面 + 对话气泡 + 字幕）
#   · 用 CSS 渐变做背景，不依赖任何外部图片 → 换机器也能复现同一场景
#   · 所有动画都由 JS 函数 renderAt(t) 按时间 t（秒）显式设置，
#     保证"同一时刻 → 同一画面"，逐帧截图才具备确定性
#   · 占位符 __DUR__ 由脚本注入视频总时长
# ======================================================================
SCENE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>speed-test-scene</title>
<style>
  html, body { margin: 0; padding: 0; width: 1280px; height: 720px; overflow: hidden; }
  body {
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    background: radial-gradient(circle at 22% 18%, #2b3f66 0%, #131a2b 45%, #0a0e18 100%);
    color: #e8eefc;
  }
  .stage { position: relative; width: 1280px; height: 720px; }
  /* 背景装饰光斑 */
  .glow-a, .glow-b { position: absolute; border-radius: 50%; filter: blur(60px); opacity: .55; }
  .glow-a { width: 420px; height: 420px; left: -80px; top: -120px; background: #3d6bff; }
  .glow-b { width: 360px; height: 360px; right: -60px; bottom: -110px; background: #00d0a8; }
  /* 角色占位（模拟立绘位置） */
  .avatar {
    position: absolute; left: 92px; top: 214px; width: 200px; height: 200px;
    border-radius: 50%; background: linear-gradient(160deg, #5b8cff, #8f5bff);
    box-shadow: 0 18px 48px rgba(70,110,255,.45); display: flex;
    align-items: center; justify-content: center; font-size: 74px; font-weight: 700;
    color: #fff; letter-spacing: 2px;
  }
  .avatar-name {
    position: absolute; left: 92px; top: 432px; width: 200px; text-align: center;
    font-size: 22px; color: #9fb0d0; letter-spacing: 1px;
  }
  /* 对话气泡 */
  .bubble {
    position: absolute; max-width: 640px; padding: 20px 26px; border-radius: 16px;
    font-size: 26px; line-height: 1.5; box-shadow: 0 12px 30px rgba(0,0,0,.35);
    white-space: pre-wrap; word-break: break-word;
  }
  .bubble.left { left: 320px; top: 176px; background: rgba(38,50,78,.94); border: 1px solid rgba(120,160,255,.35); }
  .bubble.right { left: 430px; top: 320px; background: rgba(24,58,52,.94); border: 1px solid rgba(0,220,170,.35); }
  .bubble .caret { display: inline-block; width: 2px; height: 26px; background: #7fd8ff; vertical-align: -4px; animation: blink .8s steps(1) infinite; }
  @keyframes blink { 0%,50% { opacity: 1 } 50.01%,100% { opacity: 0 } }
  /* 工作台界面（模拟窗口 + 列表） */
  .workbench {
    position: absolute; right: 56px; bottom: 118px; width: 470px; height: 320px;
    background: rgba(16,22,36,.92); border: 1px solid rgba(120,160,255,.22);
    border-radius: 14px; overflow: hidden; box-shadow: 0 22px 60px rgba(0,0,0,.5);
  }
  .wb-bar { height: 40px; display: flex; align-items: center; padding: 0 16px; gap: 8px; background: rgba(255,255,255,.05); }
  .wb-dot { width: 11px; height: 11px; border-radius: 50%; }
  .wb-title { margin-left: 10px; font-size: 16px; color: #93a4c4; }
  .wb-body { padding: 16px 20px; }
  .wb-row { height: 30px; display: flex; align-items: center; gap: 12px; font-size: 17px; color: #b9c8e4; opacity: 0; }
  .wb-row .tick { width: 8px; height: 8px; border-radius: 2px; background: #4d7dff; }
  /* 字幕条 */
  .subtitle {
    position: absolute; left: 0; right: 0; bottom: 34px; text-align: center;
    font-size: 30px; font-weight: 600; color: #fff; text-shadow: 0 3px 12px rgba(0,0,0,.85);
  }
</style>
</head>
<body>
<div class="stage" id="stage">
  <div class="glow-a"></div>
  <div class="glow-b"></div>
  <div class="avatar" id="avatar">AI</div>
  <div class="avatar-name" id="avatarName">小助手</div>
  <div class="bubble left" id="bubbleL"><span id="bubbleLText"></span><span class="caret" id="caretL"></span></div>
  <div class="bubble right" id="bubbleR" style="opacity:0"><span id="bubbleRText"></span><span class="caret" id="caretR"></span></div>
  <div class="workbench">
    <div class="wb-bar">
      <div class="wb-dot" style="background:#ff5f57"></div>
      <div class="wb-dot" style="background:#febc2e"></div>
      <div class="wb-dot" style="background:#28c840"></div>
      <div class="wb-title">AI智能助手 · 工作台</div>
    </div>
    <div class="wb-body" id="wbBody">
      <div class="wb-row"><span class="tick"></span>读取项目文件清单</div>
      <div class="wb-row"><span class="tick"></span>分析任务需求</div>
      <div class="wb-row"><span class="tick"></span>生成分镜脚本</div>
      <div class="wb-row"><span class="tick"></span>渲染视频帧</div>
      <div class="wb-row"><span class="tick"></span>合成导出 MP4</div>
    </div>
  </div>
  <div class="subtitle" id="subtitle"></div>
</div>
<script>
  // ==================================================================
  // 时间轴驱动:一切动画都由 renderAt(t) 显式设置（不依赖 CSS animation），
  // 这样 Playwright 每次截图前调用 renderAt(帧时间) 就能拿到确定画面。
  // ==================================================================
  var DURATION = __DUR__;   // 由 Python 侧注入（替换占位符为数字）
  var LINE_L = "这段视频是 AI 自动生成的。";
  var LINE_R = "从文案到成片，只要几分钟。";
  var SUBTITLES = [
    { t0: 0.0, t1: DURATION * 0.5, text: "AI 智能助手 · 分镜脚本自动生成" },
    { t0: DURATION * 0.5, t1: DURATION, text: "角色对话 + 工作台实操演示" }
  ];

  function typewriter(text, ratio) {
    var n = Math.max(0, Math.min(text.length, Math.floor(text.length * ratio)));
    return text.slice(0, n);
  }

  function renderAt(t) {
    // 1) 角色轻微上下浮动（sin 周期 3 秒，幅度 6px）
    var avatar = document.getElementById('avatar');
    var bobY = Math.sin(t * 2 * Math.PI / 3.0) * 6;
    avatar.style.transform = 'translateY(' + bobY.toFixed(2) + 'px)';

    // 2) 左侧气泡打字机:0 ~ 2.5 秒打完
    var rL = Math.min(1, Math.max(0, t / 2.5));
    document.getElementById('bubbleLText').textContent = typewriter(LINE_L, rL);
    document.getElementById('caretL').style.display = (rL >= 1) ? 'none' : 'inline-block';

    // 3) 右侧气泡:2.8 秒出现，3.0 ~ 5.5 秒打完
    var showR = (t >= 2.8) ? 1 : 0;
    document.getElementById('bubbleR').style.opacity = showR;
    var rR = Math.min(1, Math.max(0, (t - 3.0) / 2.5));
    document.getElementById('bubbleRText').textContent = typewriter(LINE_R, rR);
    document.getElementById('caretR').style.display = (showR && rR < 1) ? 'inline-block' : 'none';

    // 4) 工作台列表逐行淡入:1.0 秒起每行间隔 0.9 秒
    var rows = document.querySelectorAll('.wb-row');
    for (var i = 0; i < rows.length; i++) {
      var t0 = 1.0 + i * 0.9;
      var p = Math.min(1, Math.max(0, (t - t0) / 0.45));
      rows[i].style.opacity = p.toFixed(3);
      rows[i].style.transform = 'translateX(' + ((1 - p) * 14).toFixed(2) + 'px)';
    }

    // 5) 字幕:按当前时间段取文案
    var sub = '';
    for (var j = 0; j < SUBTITLES.length; j++) {
      if (t >= SUBTITLES[j].t0 && t < SUBTITLES[j].t1) { sub = SUBTITLES[j].text; break; }
    }
    document.getElementById('subtitle').textContent = sub;
  }

  // 首帧先渲染一次，避免页面刚加载时是空白
  renderAt(0);
</script>
</body>
</html>
"""
# ======================================================================
# 通用工具函数
# ======================================================================
def _rmtree_quiet(path):
    """静默删除目录（清理临时帧目录用，失败不抛异常）"""
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def _run_ffmpeg(args, tag="ffmpeg"):
    """执行 ffmpeg 命令；返回码非 0 时打印 stderr 尾部并抛异常。"""
    exe, src = find_ffmpeg()
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error"] + args
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    cost = time.perf_counter() - t0
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore")[-600:]
        raise RuntimeError("%s 失败（ffmpeg=%s, 返回码=%d）:\n%s"
                           % (tag, src, proc.returncode, err))
    return cost


def _frames_to_video(frames_dir, pattern, fps, out_path, extra_args=None):
    """把帧序列合成 MP4（H.264 + yuv420p，兼容性最好）。

    :param pattern: 帧文件名格式，如 "f_%05d.png"（相对 frames_dir）
    :param extra_args: 追加到输入前的滤镜参数（方式B 的补间用）
    """
    args = ["-framerate", str(fps), "-i", os.path.join(frames_dir, pattern)]
    if extra_args:
        args += extra_args
    args += ["-c:v", "libx264", "-preset", "medium", "-crf", "23",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    return _run_ffmpeg(args, tag="帧合成")


# ======================================================================
# 方式A · 逐帧截图（每帧都是真实浏览器截图）
# ======================================================================
def run_method_a(page, out_root, duration, fps, max_frames=None):
    """逐帧截图 → ffmpeg 合成。

    :return: dict（frames/截图耗时/合成耗时/总耗时/单帧毫秒/产物路径）
    """
    total_frames = int(round(duration * fps))
    if max_frames and max_frames < total_frames:
        total_frames = max_frames
    frames_dir = os.path.join(out_root, "frames_a")
    _rmtree_quiet(frames_dir)
    os.makedirs(frames_dir, exist_ok=True)

    print("\n" + "=" * 68, flush=True)
    print("[方式A] 逐帧截图开始:目标 %d 帧（%.1f 秒 @ %d fps）"
          % (total_frames, duration, fps), flush=True)
    print("=" * 68, flush=True)

    # ① 截图阶段（含每帧前 page.evaluate 设置时间轴）
    t_shot_start = time.perf_counter()
    for i in range(total_frames):
        t = i / float(fps)
        page.evaluate("(t) => renderAt(t)", t)
        page.screenshot(path=os.path.join(frames_dir, "f_%05d.png" % i),
                        type="png", animations="disabled", caret="hide")
        if (i + 1) % 100 == 0 or (i + 1) == total_frames:
            used = time.perf_counter() - t_shot_start
            per = used / (i + 1) * 1000.0
            print("  截图进度 %d/%d，已用 %.1f 秒，单帧均 %.1f ms"
                  % (i + 1, total_frames, used, per), flush=True)
    shot_cost = time.perf_counter() - t_shot_start
    per_frame_ms = shot_cost / total_frames * 1000.0

    # ② 合成阶段
    out_mp4 = os.path.join(out_root, "method_a_%dframes.mp4" % total_frames)
    # 若 A 只截了部分帧，实际时长按帧数折算，避免成片时长失真
    real_fps = fps
    real_dur = total_frames / float(fps)
    encode_cost = _frames_to_video(frames_dir, "f_%05d.png", real_fps, out_mp4)

    total_cost = shot_cost + encode_cost
    print("[方式A] 完成:视频时长 %.1f 秒，总耗时 %.1f 秒，单帧均 %.1f ms"
          % (real_dur, total_cost, per_frame_ms), flush=True)
    return {
        "method": "A·逐帧截图",
        "frames": total_frames,
        "video_seconds": round(real_dur, 2),
        "shot_seconds": round(shot_cost, 2),
        "encode_seconds": round(encode_cost, 2),
        "total_seconds": round(total_cost, 2),
        "per_frame_ms": round(per_frame_ms, 2),
        "output": out_mp4,
        "frames_dir": frames_dir,
    }


# ======================================================================
# 方式B · 关键帧截图 + ffmpeg 补间
#   B1（默认）:关键帧按 1/interval fps 输入，输出端 -r 提到目标帧率（帧保持/重复）
#   B2（--interp）:追加 minterpolate 运动补偿真实插帧（画质更顺，但极耗时，仅作对比）
# ======================================================================
def run_method_b(page, out_root, duration, fps, keyframe_interval=1.0, do_interp=False):
    """关键帧截图 → ffmpeg 补间合成。"""
    total_keys = max(2, int(round(duration / float(keyframe_interval))))
    key_fps = 1.0 / float(keyframe_interval)
    frames_dir = os.path.join(out_root, "frames_b")
    _rmtree_quiet(frames_dir)
    os.makedirs(frames_dir, exist_ok=True)

    print("\n" + "=" * 68, flush=True)
    print("[方式B] 关键帧截图开始:目标 %d 帧（每 %.1f 秒 1 帧）"
          % (total_keys, keyframe_interval), flush=True)
    print("=" * 68, flush=True)

    # ① 关键帧截图
    t_shot_start = time.perf_counter()
    for i in range(total_keys):
        t = i * float(keyframe_interval)
        page.evaluate("(t) => renderAt(t)", t)
        page.screenshot(path=os.path.join(frames_dir, "k_%05d.png" % i),
                        type="png", animations="disabled", caret="hide")
        if (i + 1) % 10 == 0 or (i + 1) == total_keys:
            used = time.perf_counter() - t_shot_start
            print("  截图进度 %d/%d，已用 %.1f 秒，单帧均 %.1f ms"
                  % (i + 1, total_keys, used, used / (i + 1) * 1000.0), flush=True)
    shot_cost = time.perf_counter() - t_shot_start
    per_frame_ms = shot_cost / total_keys * 1000.0

    # ② 合成 B1:输入 key_fps，输出提帧率到 fps（帧保持，等效"每秒 1 帧连播"）
    out_b1 = os.path.join(out_root, "method_b1_keyframe_%dframes.mp4" % total_keys)
    encode_b1 = _frames_to_video(frames_dir, "k_%05d.png", key_fps, out_b1,
                                 extra_args=["-r", str(fps)])

    result = {
        "method": "B1·关键帧补间",
        "frames": total_keys,
        "video_seconds": round(total_keys * float(keyframe_interval), 2),
        "shot_seconds": round(shot_cost, 2),
        "encode_seconds": round(encode_b1, 2),
        "total_seconds": round(shot_cost + encode_b1, 2),
        "per_frame_ms": round(per_frame_ms, 2),
        "output": out_b1,
        "frames_dir": frames_dir,
    }
    print("[方式B1] 完成:总耗时 %.1f 秒（截图 %.1f + 合成 %.1f），单帧均 %.1f ms"
          % (result["total_seconds"], shot_cost, encode_b1, per_frame_ms), flush=True)

    # ③ 合成 B2（可选）:minterpolate 运动补偿真实插帧
    if do_interp:
        out_b2 = os.path.join(out_root, "method_b2_interp_%dframes.mp4" % total_keys)
        vf = ("minterpolate=fps=%d:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
              % int(fps))
        print("[方式B2] minterpolate 真实插帧中（耗时可能数分钟，请耐心等待）…", flush=True)
        encode_b2 = _frames_to_video(frames_dir, "k_%05d.png", key_fps, out_b2,
                                     extra_args=["-vf", vf])
        result["interp"] = {
            "method": "B2·运动补偿插帧",
            "encode_seconds": round(encode_b2, 2),
            "total_seconds": round(shot_cost + encode_b2, 2),
            "output": out_b2,
        }
        print("[方式B2] 完成:合成 %.1f 秒，总耗时 %.1f 秒"
              % (encode_b2, shot_cost + encode_b2), flush=True)
    return result
# ======================================================================
# 主流程
# ======================================================================
def _print_env_info():
    """打印环境信息（python / playwright / chromium / ffmpeg 来源）。"""
    print("=" * 68, flush=True)
    print("环境自检", flush=True)
    print("=" * 68, flush=True)
    print("  Python        : %s" % sys.version.split()[0], flush=True)

    try:
        import playwright
        from importlib.metadata import version as _v
        try:
            pw_ver = _v("playwright")
        except Exception:
            pw_ver = getattr(playwright, "__version__", "unknown")
        print("  playwright    : %s" % pw_ver, flush=True)
    except ImportError:
        print("  playwright    : ❌ 未安装（请执行 pip install playwright）", flush=True)
        raise

    try:
        exe, src = find_ffmpeg()
        print("  ffmpeg        : %s（来源 %s）" % (exe, src), flush=True)
    except RuntimeError as e:
        print("  ffmpeg        : ❌ %s" % e, flush=True)
        raise

    # chromium 可执行文件探测（双路:完整 chromium + headless-shell）
    # 说明:p.chromium.executable_path 只返回「完整 chromium」路径；用 --only-shell 安装的
    #      轻量内核位于同级 chromium_headless_shell-<rev>/ 下，launch(headless=True) 实际走后者。
    #      故两路都要判，任一存在即可；并额外做一次真实 launch 验证（只看文件存在不够）。
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ce = p.chromium.executable_path
            full_ok = bool(ce) and os.path.isfile(ce)
            # headless-shell 真实路径:与 chromium-<rev> 同级的兄弟目录
            # ce 形如 ...\ms-playwright\chromium-1248\chrome-win64\chrome.exe
            #   → 必须上跳 3 层到 ms-playwright，才能在它下面扫到 chromium_headless_shell-<rev>
            shell_exe = None
            _bases = []
            if ce:
                _bases.append(os.path.dirname(os.path.dirname(os.path.dirname(ce))))
            _la = os.environ.get("LOCALAPPDATA")
            if _la:
                _bases.append(os.path.join(_la, "ms-playwright"))
            for _base in _bases:
                if not _base or not os.path.isdir(_base) or shell_exe:
                    continue
                for _name in sorted(os.listdir(_base)):
                    if _name.startswith("chromium_headless_shell-"):
                        _cand = os.path.join(_base, _name,
                                             "chrome-headless-shell-win64",
                                             "chrome-headless-shell.exe")
                        if os.path.isfile(_cand):
                            shell_exe = _cand
                            break
            ok = full_ok or bool(shell_exe)
            if full_ok:
                print("  chromium      : %s（完整 chromium）" % ce, flush=True)
            elif shell_exe:
                print("  chromium      : %s（headless-shell）" % shell_exe, flush=True)
            else:
                print("  chromium      : 未安装（请执行 playwright install chromium）", flush=True)
            if not ok:
                raise RuntimeError("chromium 未安装，请先执行:playwright install chromium")
            # 真实 launch 验证:只看文件存在不够，必须能起进程
            _b = p.chromium.launch(headless=True)
            print("  chromium 启动  : OK version=%s" % _b.version, flush=True)
            _b.close()
    except RuntimeError:
        raise
    except Exception as e:
        print("  chromium      : 探测失败:%s" % e, flush=True)
        raise
    print("=" * 68, flush=True)


def _print_summary(results):
    """打印实测数据汇总表 + 速度判定。"""
    print("\n" + "=" * 68, flush=True)
    print("实测数据汇总（60 秒视频基准）", flush=True)
    print("=" * 68, flush=True)
    header = "%-18s %8s %10s %10s %10s %12s" % (
        "方式", "帧数", "截图(s)", "合成(s)", "总耗时(s)", "单帧均(ms)")
    print(header, flush=True)
    print("-" * 68, flush=True)
    for r in results:
        print("%-18s %8d %10.1f %10.1f %10.1f %12.1f" % (
            r["method"], r["frames"], r["shot_seconds"],
            r["encode_seconds"], r["total_seconds"], r["per_frame_ms"]), flush=True)

    # 速度判定（按实测视频时长折算到 60 秒）
    print("-" * 68, flush=True)
    print("速度判定（折算到 60 秒视频，判据:≤10 分钟通过 / >30 分钟不通过）:", flush=True)
    for r in results:
        if r["video_seconds"] <= 0:
            continue
        scaled = r["total_seconds"] / r["video_seconds"] * 60.0
        if scaled <= 600:
            verdict = "✅ 通过"
        elif scaled <= 1800:
            verdict = "🟡 临界"
        else:
            verdict = "❌ 不通过"
        print("  %-18s 60 秒视频预计 %.1f 分钟 → %s"
              % (r["method"], scaled / 60.0, verdict), flush=True)
    print("=" * 68, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Playwright 渲染速度实测（VIDEO-002）")
    parser.add_argument("--duration", type=float, default=60.0, help="视频时长（秒），默认 60")
    parser.add_argument("--fps", type=int, default=30, help="目标帧率，默认 30")
    parser.add_argument("--keyframe-interval", type=float, default=1.0,
                        help="方式B 关键帧间隔（秒），默认 1.0")
    parser.add_argument("--max-a-frames", type=int, default=None,
                        help="方式A 最多截多少帧（冒烟测试用，不传=全量）")
    parser.add_argument("--skip-a", action="store_true", help="跳过方式A")
    parser.add_argument("--skip-b", action="store_true", help="跳过方式B")
    parser.add_argument("--interp", action="store_true",
                        help="方式B 追加 minterpolate 真实补间对比（很慢）")
    parser.add_argument("--out", type=str, default=None,
                        help="输出根目录（默认 <项目>/上传文件夹/video_speed_test_<时间戳>）")
    args = parser.parse_args()

    _print_env_info()

    # 输出目录
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_root = args.out or os.path.join(PROJECT_ROOT, "上传文件夹",
                                        "video_speed_test_%s" % stamp)
    os.makedirs(out_root, exist_ok=True)
    print("\n输出目录:%s\n" % out_root, flush=True)

    # 场景 HTML（注入真实时长，替换 __DUR__ 占位符）
    html = SCENE_HTML.replace("__DUR__", "%.3f" % args.duration)

    results = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--force-device-scale-factor=1"])
        page = browser.new_page(viewport={"width": 1280, "height": 720},
                                device_scale_factor=1)
        try:
            page.set_content(html, wait_until="load")
            # 首帧稳定（等字体渲染完成）
            page.wait_for_timeout(200)

            if not args.skip_a:
                results.append(run_method_a(page, out_root, args.duration, args.fps,
                                            max_frames=args.max_a_frames))
            if not args.skip_b:
                results.append(run_method_b(page, out_root, args.duration, args.fps,
                                            keyframe_interval=args.keyframe_interval,
                                            do_interp=args.interp))
        finally:
            page.close()
            browser.close()

    _print_summary(results)

    # 落盘 JSON（供 @玲珑 磁盘核对）
    report = {
        "timestamp": stamp,
        "python": sys.version.split()[0],
        "duration": args.duration,
        "fps": args.fps,
        "keyframe_interval": args.keyframe_interval,
        "out_root": out_root,
        "results": results,
    }
    report_path = os.path.join(out_root, "speed_test_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("\n实测报告已落盘:%s" % report_path, flush=True)
    print("视频产物目录:%s\n" % out_root, flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("\n❌ 实测失败:%s" % e, flush=True)
        import traceback
        traceback.print_exc()
        sys.exit(1)