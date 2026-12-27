#!/usr/bin/env python3
"""One USB-display streaming session (started by usb_display_agent.py).

Follow the MTT screen by device name. Restore only temporary mode changes.
"""
from __future__ import annotations
import argparse
import ctypes as C
import json
import logging
import logging.handlers
import os
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
LOGS = ROOT / "logs"
RUNTIME.mkdir(exist_ok=True)
LOGS.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT))
import win32_display as wd

STATE_FILE = RUNTIME / "engine_state.json"
STOP_FILE = RUNTIME / "stop.request"
FFMPEG = ROOT.parent / "ffmpeg-9.1-essentials_build" / "bin" / "ffmpeg.exe"
INTERRUPTED = False


def find_ffmpeg():
    if FFMPEG.is_file():
        return FFMPEG
    hit = next(ROOT.parent.rglob("ffmpeg.exe"), None)
    if hit is None:
        raise RuntimeError("ffmpeg.exe not found beside the v2 folder")
    return hit


def setup_logging():
    h = logging.handlers.RotatingFileHandler(LOGS / "engine.log", maxBytes=512 * 1024, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    s = logging.StreamHandler(sys.stderr)
    s.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    root.addHandler(s)


log = logging.getLogger("engine")


def set_state(state, message="", **extra):
    payload = {"pid": os.getpid(), "state": state, "message": message, "updated": time.time(), **extra}
    tmp = RUNTIME / "engine_state.tmp"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except Exception:
        log.exception("could not write engine state")


def requested_stop():
    return INTERRUPTED or STOP_FILE.exists()


def on_signal(signum, frame):
    global INTERRUPTED
    INTERRUPTED = True


def _reader(stream, box):
    """Drain ffmpeg -progress pipe:1 so it never blocks the encoder."""
    try:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            k = None
            if "=" in line:
                k, v = line.split("=", 1)
                box[k] = v
            if k == "progress":
                box["_last"] = time.monotonic()
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def start_encoder(ffmpeg, output_idx):
    args = [
        str(ffmpeg), "-hide_banner", "-nostats", "-loglevel", "warning",
        "-stats_period", "1", "-progress", "pipe:1",
        "-probesize", "32", "-analyzeduration", "1", "-fpsprobesize", "0",
        "-f", "lavfi", "-i", f"ddagrab=output_idx={output_idx}:framerate=60:dup_frames=1",
        "-fps_mode", "cfr", "-r", "60", "-c:v", "h264_nvenc",
        "-preset", "p1", "-tune", "ull", "-profile:v", "baseline", "-bf", "0",
        "-delay", "0", "-zerolatency", "1", "-rc-lookahead", "0",
        "-g", "30", "-b:v", "5M", "-maxrate", "7M", "-bufsize", "200k",
        "-flush_packets", "1", "-f", "h264",
        "tcp://172.16.42.1:18944?timeout=6000000&tcp_nodelay=1&send_buffer_size=32768",
    ]
    proc = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.STDOUT, bufsize=0)
    box = {"_last": time.monotonic()}
    t = threading.Thread(target=_reader, args=(proc.stdout, box), daemon=True)
    t.start()
    return proc, box, args


def stop_encoder(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if proc.stdin:
            proc.stdin.write(b"q")
            proc.stdin.flush()
            proc.stdin.close()
    except Exception:
        pass
    try:
        proc.wait(timeout=4)
    except sp.TimeoutExpired:
        log.warning("encoder did not quit in 4s; terminating")
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except sp.TimeoutExpired:
            log.warning("encoder did not terminate; killing")
            proc.kill()
            proc.wait()


def control_timer_flags(enable):
    try:
        if enable:
            C.windll.winmm.timeBeginPeriod(1)
        else:
            C.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


def control_execution_state(enable):
    """Keep the Windows display awake only while the streaming engine runs."""
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002
    try:
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED) if enable else ES_CONTINUOUS
        C.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


def follow_vdd(info, baseline):
    current = wd.screens()
    v = wd.vdd_screen(current)
    if (v[0] != info["vdd"] or not v[3] or v[2] & 4
            or v[3][2:] != wd.expected_mode(v[0])
            or wd.primary_screen(current)[0] != info["primary"]
            or {r[0] for r in current} != {r[0] for r in baseline}):
        raise RuntimeError("副屏已断开或显示模式改变，请检查扩展屏设置")
    chosen = wd.dxgi_index_for(v[0])
    if chosen["adapter"] != 0:
        raise RuntimeError("副屏不在当前采集显卡上")
    info["target"] = v[3]
    info["rotation"] = wd.orientation(v[0])
    log.info("tracking VDD %s at %s output %s", v[0], v[3], chosen["output"])
    return current, chosen["output"]


def run(duration=0.0):
    setup_logging()
    started_wall = time.time()
    set_state("starting", "正在准备副屏…")
    log.info("engine starting pid=%s duration=%s", os.getpid(), duration)
    if requested_stop():
        set_state("stopped", "已取消")
        return 0
    # A snapshot left by an interrupted session must be restored first.
    if wd.PENDING.exists():
        log.warning("found pending display snapshot; restoring before starting")
        if not wd.recover_pending() or wd.PENDING.exists():
            set_state("error", "无法恢复上次中断的显示布局")
            raise RuntimeError("could not recover previous display snapshot")
        time.sleep(0.5)
    snap = wd.snapshot()
    before_screens = [tuple(x) for x in snap["screens"]]
    log.info("original screens: %s", before_screens)
    initial = wd.vdd_screen(before_screens)[3]
    temporary = not initial or initial[2:] != wd.expected_mode(wd.vdd_screen(before_screens)[0])
    if temporary:
        wd.save_pending(snap)
    control_timer_flags(True)
    control_execution_state(True)
    proc = None
    baseline = None
    ffmpeg = find_ffmpeg()
    idx = None
    restore_done = False
    try:
        info = wd.prepare_vdd()
        baseline = wd.screens()
        log.info("temporary layout: %s target=%s", baseline, info["target"])
        chosen = wd.dxgi_index_for(info["vdd"])
        baseline, idx = follow_vdd(info, baseline)
        log.info("dxgi output chosen: %s", chosen)
        set_state("starting", "正在连接视频编码器…", target=list(info["target"]), dxgi=chosen, original=snap["screens"])
        attempt = 0
        failing_since = None
        session_start = time.monotonic()
        while True:
            if requested_stop():
                break
            if duration and time.monotonic() - session_start >= duration:
                log.info("duration reached; stopping")
                break
            baseline, idx = follow_vdd(info, baseline)
            proc, box, args = start_encoder(ffmpeg, idx)
            t0 = time.monotonic()
            last_check = t0
            last_state_write = t0
            reason = None
            saw_progress = False
            while proc.poll() is None:
                now = time.monotonic()
                if requested_stop():
                    reason = "stop"
                    break
                if duration and now - session_start >= duration:
                    reason = "duration"
                    break
                if "progress" in box and not saw_progress:
                    saw_progress = True
                    set_state("running", "副屏正在传输", fps=box.get("fps"), target=list(info["target"]))
                    log.info("first progress frame=%s fps=%s", box.get("frame"), box.get("fps"))
                if now - last_check > 0.3:
                    if wd.screens() != baseline or wd.orientation(info["vdd"]) != info["rotation"]:
                        reason = "layout"
                        break
                    last_check = now
                if now - box.get("_last", t0) > 5.0:
                    reason = "stall"
                    break
                if now - last_state_write > 2.0 and saw_progress:
                    last_state_write = now
                    set_state("running", "副屏正在传输", fps=box.get("fps"), frame=box.get("frame"), target=list(info["target"]))
                time.sleep(0.05)
            rc = proc.poll()
            elapsed = time.monotonic() - t0
            if reason in ("stop", "duration"):
                stop_encoder(proc)
                log.info("stopped by %s after %.1fs rc=%s", reason, elapsed, proc.returncode)
                break
            if reason == "layout":
                stop_encoder(proc)
                set_state("reconnecting", "正在跟随副屏位置…")
                time.sleep(0.35)
                baseline, idx = follow_vdd(info, baseline)
                continue
            if reason == "stall":
                log.warning("watchdog: no codec progress for 5s (fps=%s); restarting encoder", box.get("fps"))
            else:
                log.warning("encoder exited rc=%s after %.1fs fps=%s", rc, elapsed, box.get("fps"))
            stop_encoder(proc)
            if elapsed >= 10.0 and saw_progress:
                failing_since = None
                attempt = 0
            if failing_since is None:
                failing_since = time.monotonic()
            attempt += 1
            if time.monotonic() - failing_since > 60.0 or attempt > 90:
                raise RuntimeError("无法连接平板接收端，请检查数据线与平板是否开启")
            backoff = min(0.5 + 0.25 * attempt, 2.0)
            set_state("reconnecting", "视频流中断，正在重连…", attempt=attempt, rc=rc)
            time.sleep(backoff)
        final_message = "副屏已关闭"
        set_state("stopping", "正在恢复显示布局…")
        returncode = 0
    finally:
        stop_encoder(proc)
        try:
            if not temporary:
                restore_done = True
                log.info("preserving user-selected Windows display arrangement")
            elif (after := wd.restore_snapshot(snap)) == before_screens:
                wd.clear_pending()
                restore_done = True
                log.info("original display layout restored exactly")
            else:
                log.error("display restore mismatch: now=%s wanted=%s", after, before_screens)
        except Exception:
            log.exception("display restore failed; pending snapshot kept for retry")
        control_timer_flags(False)
        control_execution_state(False)
        if not restore_done and wd.PENDING.exists():
            if wd.recover_pending():
                log.info("second-chance pending restore succeeded")
                if not wd.PENDING.exists():
                    restore_done = True
        if restore_done:
            set_state("stopped", "副屏已关闭")
        else:
            set_state("error", "显示布局未能确认恢复，请重新启动软件重试")
    return 0


def main():
    global INTERRUPTED
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=0.0, help="stop after N seconds (test/debug)")
    ns = ap.parse_args()
    try:
        import signal
        signal.signal(signal.SIGINT, on_signal)
        signal.signal(signal.SIGTERM, on_signal)
    except Exception:
        pass
    try:
        return run(duration=ns.duration)
    except Exception as e:
        log.exception("engine fatal error")
        try:
            set_state("error", str(e))
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
