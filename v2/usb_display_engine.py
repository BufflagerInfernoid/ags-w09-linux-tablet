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
import display_session as session
import socket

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
    payload = {"beat":time.monotonic_ns(),"heartbeat":time.monotonic(),"pid": os.getpid(), "state": state, "message": message, "updated": time.time(), **extra}
    tmp = RUNTIME / "engine_state.tmp"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except Exception:
        log.exception("could not write engine state")


def requested_stop():
    if INTERRUPTED or STOP_FILE.exists():
        return True
    pid=os.environ.get("AGS_AGENT_PID")
    if pid:
        import psutil
        return not psutil.pid_exists(int(pid))
    return False


def on_signal(signum, frame):
    global INTERRUPTED
    INTERRUPTED = True


def _reader(stream, box):
    """Drain ffmpeg -progress pipe:1 so it never blocks the encoder."""
    try:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith(("capture ","send ")) and "_trace" in box:
                print(time.time_ns(),line,file=box["_trace"])
                continue
            k = None
            if "=" in line:
                k, v = line.split("=", 1)
                box[k] = v
            if k == "progress" and box.get("frame","").strip() not in ("","0") and box.get("_frame")!=box.get("frame"):
                box["_frame"]=box["frame"]
                box["_last"] = time.monotonic()
    except Exception:
        pass
    finally:
        try:
            stream.close()
            if "_trace" in box: box["_trace"].close()
        except Exception:
            pass


def vdd_handle():
    row=wd.vdd_screen()
    if not row[3] or row[2]&4 or row[1]!='Virtual Display Driver':
        raise RuntimeError('副屏未就绪')
    found=[]
    cb=C.WINFUNCTYPE(C.c_int,C.c_void_p,C.c_void_p,C.c_void_p,C.c_ssize_t)
    @cb
    def query(h,*_):
        buf=C.create_string_buffer(104)
        C.c_uint32.from_buffer(buf).value=104
        if C.windll.user32.GetMonitorInfoW(C.c_void_p(h),buf) and not C.c_uint32.from_buffer(buf,36).value&1 and C.wstring_at(C.addressof(buf)+40)==row[0]:
            found.append(h)
        return 1
    if not C.windll.user32.EnumDisplayMonitors(None,None,query,0) or len(found)!=1:
        raise RuntimeError('无法唯一定位副屏')
    return found[0]
def pulse(stop,rect):
    """Give WGC a small damage region when Windows stops composing idle displays."""
    u=C.windll.user32
    g=C.windll.gdi32
    x,y,w,h,_=rect
    u.CreateWindowExW.restype=C.c_void_p
    raw=u.CreateWindowExW(0x080000A8,"STATIC","",0x80000000,x+w-1,y+h-1,1,1,None,None,None,None)
    if not raw:return
    hwnd=C.c_void_p(raw)
    u.ShowWindow(hwnd,4)
    msg=C.create_string_buffer(64)
    u.GetDC.restype=C.c_void_p
    i=0
    try:
        while not stop.is_set():
            while u.PeekMessageW(msg,None,0,0,1):u.DispatchMessageW(msg)
            dc=C.c_void_p(u.GetDC(hwnd))
            g.SetPixelV(dc,0,0,0x131313 if i%2 else 0x161616)
            g.GdiFlush()
            u.ReleaseDC(hwnd,dc)
            i+=1
            stop.wait(.032)
    finally:u.DestroyWindow(hwnd)


def start_encoder(ffmpeg, output_idx, wgc=False):
    source=(f"gfxcapture=hmonitor={vdd_handle()}:max_framerate=60" if wgc else
            f"ddagrab=output_idx={output_idx}:framerate=60:dup_frames=1")
    profile=os.environ.get("AGS_QUALITY","balanced")
    try: profile=(RUNTIME/"quality.txt").read_text().strip()
    except OSError: pass
    rate={"eco":5,"balanced":8,"fine":10,"max":12}.get(profile,8)
    args = [
        str(ffmpeg), "-hide_banner", "-nostats", "-loglevel", "warning",
        "-stats_period", "1", "-progress", "pipe:1",
        "-probesize", "32", "-analyzeduration", "1", "-fpsprobesize", "0",
        "-f", "lavfi", "-i", source,
        "-fps_mode", "cfr", "-r", "60", "-c:v", "h264_nvenc",
        # Single-pass p2 + VBR cq20 and a wide VBV avoid rate-control quality pumping on
        # dark high-contrast content; multipass fullres is never used (buffers live frames).
        "-preset", "p2", "-tune", "ull", "-profile:v", "high", "-bf", "0",
        "-delay", "0", "-zerolatency", "1", "-rc-lookahead", "0",
        # Allocate quality within a frame, without lookahead or a stream restart.
        "-spatial-aq","1","-aq-strength","5",
        "-g", "60", "-rc", "vbr", "-cq", "18", "-b:v", f"{rate}M",
        "-maxrate", f"{min(16,rate*2)}M", "-bufsize", f"{rate*180}k",
        "-flush_packets", "1", "-f", "h264",
        "tcp://172.16.42.1:18944?timeout=6000000&tcp_nodelay=1&send_buffer_size=32768",
    ]
    if os.environ.get("AGS_TRACE"):
        args[-1:-1]=["-stats_enc_pre","pipe:1","-stats_enc_pre_fmt","capture {n} {t}",
                   "-stats_mux_pre","pipe:1","-stats_mux_pre_fmt","send {n} {t} {size}"]
    proc = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.STDOUT, bufsize=0)
    if wgc:
        proc.damage_stop=threading.Event()
        threading.Thread(target=pulse,args=(proc.damage_stop,wd.vdd_screen()[3]),daemon=True).start()
    # Tie this encoder alone to the lifetime of the engine.
    k=C.windll.kernel32
    k.CreateJobObjectW.restype=C.c_void_p
    job=C.c_void_p(k.CreateJobObjectW(None,None))
    if job:
        buf=C.create_string_buffer(144)
        C.c_uint32.from_buffer(buf,16).value=0x2000
        if (k.SetInformationJobObject(job,9,buf,len(buf)) and
                k.AssignProcessToJobObject(job,C.c_void_p(int(proc._handle)))):
            def close_job():
                proc.wait()
                k.CloseHandle(job)
            threading.Thread(target=close_job,daemon=True).start()
        else:
            k.CloseHandle(job)
            log.warning("Job assignment unavailable")
    box = {"_last": time.monotonic()}
    if os.environ.get("AGS_TRACE"):
        box["_trace"]=open(LOGS/"frames.txt","a",buffering=1)
    t = threading.Thread(target=_reader, args=(proc.stdout, box), daemon=True)
    t.start()
    return proc, box, args


def stop_encoder(proc, fast=False):
    if hasattr(proc,"damage_stop"):proc.damage_stop.set()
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
        proc.wait(timeout=.3 if fast else 4)
    except sp.TimeoutExpired:
        log.warning("encoder did not quit in time; terminating")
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
        wd.recover_or_archive()
        time.sleep(0.5)
    session.park()
    snap = wd.snapshot()
    wd.save_pending(snap)
    control_timer_flags(True)
    control_execution_state(True)
    proc = None
    baseline = None
    ffmpeg = find_ffmpeg()
    idx = None
    restore_done = False
    try:
        info = session.connect()
        baseline = wd.screens()
        log.info("temporary layout: %s target=%s", baseline, info["target"])
        chosen = wd.dxgi_index_for(info["vdd"])
        baseline, idx = follow_vdd(info, baseline)
        log.info("dxgi output chosen: %s", chosen)
        set_state("starting", "正在连接视频编码器…", target=list(info["target"]), dxgi=chosen, original=snap["screens"])
        attempt = 0
        failing_since = None
        wgc = False
        session_start = time.monotonic()
        while True:
            if requested_stop():
                break
            if duration and time.monotonic() - session_start >= duration:
                log.info("duration reached; stopping")
                break
            try:
                baseline, idx = follow_vdd(info, baseline)
            except RuntimeError:
                time.sleep(.5)
                baseline, idx = follow_vdd(info, baseline)
            proc, box, args = start_encoder(ffmpeg, idx, wgc)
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
                if "_frame" in box and not saw_progress:
                    saw_progress = True
                    set_state("running", "副屏正在传输", fps=box.get("fps"), target=list(info["target"]))
                    log.info("first progress frame=%s fps=%s", box.get("frame"), box.get("fps"))
                if now - last_check > 0.3:
                    current=wd.screens()
                    target=wd.vdd_screen(current)
                    if (target[0]!=info["vdd"] or target[3]!=info["target"] or target[2]&4
                            or wd.orientation(info["vdd"])!=info["rotation"]):
                        reason = "layout"
                        break
                    last_check = now
                if now - box.get("_last", t0) > 5.0:
                    reason = "stall"
                    break
                if now-last_state_write>2 and not saw_progress:
                    last_state_write=now
                    set_state("reconnecting","等待采集首帧…")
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
                continue
            if reason == "stall":
                log.warning("watchdog: no codec progress for 5s (fps=%s); restarting encoder", box.get("fps"))
            else:
                log.warning("encoder exited rc=%s after %.1fs fps=%s", rc, elapsed, box.get("fps"))
            stop_encoder(proc,fast=reason=="stall")
            if reason=="stall" and not wgc:
                log.warning("DXGI stalled, switching to Windows Graphics Capture on MTT only")
                wgc=True
            if elapsed >= 10.0 and saw_progress:
                failing_since = None
                attempt = 0
            if failing_since is None:
                failing_since = time.monotonic()
            attempt += 1
            if time.monotonic() - failing_since > 14.0 or attempt > 24:
                raise RuntimeError("无法连接平板接收端，请检查数据线与平板是否开启")
            backoff = min(0.12 * attempt, 1.5)
            if attempt in (3,7):
                from usb_display_agent import _ensure_remote
                threading.Thread(target=_ensure_remote,daemon=True).start()
            set_state("reconnecting", "视频流中断，正在重连…", attempt=attempt, rc=rc)
            time.sleep(backoff)
        final_message = "副屏已关闭"
        set_state("stopping", "正在恢复显示布局…")
        returncode = 0
    finally:
        stop_encoder(proc)
        try:
            try:
                with socket.create_connection(("172.16.42.1",18944),timeout=.4) as sock:
                    sock.sendall(b"AGS_END")
            except OSError:pass
            session.park()
            wd.clear_pending()
            restore_done = True
            log.info("MTT detached")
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
