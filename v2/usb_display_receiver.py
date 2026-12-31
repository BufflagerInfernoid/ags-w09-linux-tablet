#!/usr/bin/env python3
"""Persistent USB display receiver for AGS-W09 (Nura Linux).

The receiver stays listening on TCP 18944, hides the Xfce compositor while
video is running, passes the H.264 byte stream to the existing hardware
decoder, then restores the desktop whether the stream ended cleanly or the
viewer timed out. It never exits just because one client disconnected.
"""
from __future__ import annotations
import json
import logging
import logging.handlers
import os
import select
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

VENUS = Path("/home/user/venus60")
HERE = Path(__file__).resolve().parent
LOG_DIR = HERE / "logs"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/10000")) / "usb-display"
LOG_DIR.mkdir(parents=True, exist_ok=True)
RUNTIME.mkdir(parents=True, exist_ok=True)

PORT = 18944
WINDOWS_IP = "172.16.42.2"
VIEW = VENUS / "view_sync"
if not VIEW.is_file():
    VIEW = VENUS / "view_fast"
if not VIEW.is_file():
    VIEW = VENUS / "view"
STATE_PATH = RUNTIME / "receiver.state"
COMP_ORIG = RUNTIME / "compositor.orig"
STOP = False

log = logging.getLogger("usb-receiver")


def setup_logging():
    h = logging.handlers.RotatingFileHandler(
        LOG_DIR / "receiver.log", maxBytes=512 * 1024, backupCount=3, encoding="utf-8"
    )
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    s = logging.StreamHandler(sys.stderr)
    s.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    root.addHandler(s)


def write_state(state, message="", **extra):
    data = {"state": state, "message": message, "time": time.time(), **extra}
    tmp = RUNTIME / "receiver.state.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_PATH)
    except Exception:
        log.exception("could not write receiver state")


def on_signal(signum, frame):
    global STOP
    STOP = True


def env_for_view():
    env = os.environ.copy()
    env.update(
        DISPLAY=":0",
        XAUTHORITY="/home/user/.Xauthority",
        XDG_RUNTIME_DIR="/run/user/10000",
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/10000/bus",
        HOME="/home/user",
        USER="user",
        LOGNAME="user",
        LD_LIBRARY_PATH=f"{VENUS}/native/libavcodec:{VENUS}/native/libavutil",
    )
    return env


ENV = env_for_view()


def xfconf_get():
    return subprocess.check_output(
        ["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"],
        env=ENV, text=True, timeout=5,
    ).strip()


def xfconf_set(value):
    subprocess.check_call(
        ["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing", "-s", value],
        env=ENV, timeout=5,
        stdout=subprocess.DEVNULL,
    )


def begin_compositor():
    """Record the user's original setting once and disable compositing if on."""
    try:
        current = xfconf_get()
        if not COMP_ORIG.exists():
            COMP_ORIG.write_text(current + "\n", encoding="utf-8")
        if current == "true":
            xfconf_set("false")
            log.info("xfwm4 compositing disabled for video")
        elif current != "false":
            log.warning("unexpected xfwm4 compositing value: %r", current)
    except Exception:
        log.exception("could not change xfwm4 compositing; continuing")


def restore_compositor():
    """Restore the saved compositing setting; keep marker if restore failed."""
    if not COMP_ORIG.exists():
        return
    try:
        wanted = COMP_ORIG.read_text(encoding="utf-8").strip()
        if wanted not in ("true", "false"):
            log.error("invalid saved compositor value %r", wanted)
            return
        if xfconf_get() != wanted:
            xfconf_set(wanted)
        COMP_ORIG.unlink(missing_ok=True)
        log.info("xfwm4 compositing restored to %s", wanted)
    except Exception:
        log.exception("could not restore xfwm4 compositing")


def cleanup_orphan_compositor():
    if COMP_ORIG.exists():
        log.warning("found stale compositor marker from an interrupted session; restoring")
        restore_compositor()


def stop_view(view):
    try:
        if view.stdin:
            view.stdin.close()
    except Exception:
        pass
    try:
        view.wait(timeout=3)
    except subprocess.TimeoutExpired:
        log.warning("view did not exit in 3s; terminating")
        view.terminate()
        try:
            view.wait(timeout=2)
        except subprocess.TimeoutExpired:
            log.warning("view did not terminate; killing")
            view.kill()
            view.wait()


def restore_panels():
    try:
        (RUNTIME.parent/"ags-edge-mode").write_text("0")
        hidden=RUNTIME.parent/"ags-edge-hidden"
        if hidden.exists():
            for wid in hidden.read_text().split():
                if wid.isdecimal():
                    subprocess.run(["xdotool","windowmap",wid],env=ENV,timeout=1,check=False)
            hidden.write_text("")
    except Exception:log.exception("local panel recovery")

class RenderDemand:
    """Request a CPU utilization floor only for our busy renderer, never globally."""
    def __init__(self,view):
        self.view=view
        self.last=None
        self.until=0
        self.enabled=False
        self.failed=False

    def set(self,on):
        if self.failed or on==self.enabled or self.view.poll() is not None:return
        try:
            subprocess.run(["uclampset","-m","768" if on else "0","-p",str(self.view.pid)],
                           timeout=.4,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.enabled=on
        except (OSError,subprocess.SubprocessError):
            self.failed=not self.enabled
            log.warning("renderer scheduling hint unavailable")

    def sample(self,now,skip,fps):
        if self.last is not None and skip-self.last>=2 and fps<59:
            self.until=now+4
        self.last=skip
        self.set(now<self.until)

def pump(conn, view):
    demand=RenderDemand(view)
    try:return transfer(conn,view,demand)
    finally:demand.set(False)

def transfer(conn, view,demand):
    """Forward socket -> view stdin with idle detection and prompt stop."""
    fd = view.stdin.fileno()
    os.set_blocking(fd,False)
    heartbeat=time.monotonic()
    started = time.monotonic()
    last = started
    prev=None
    got_data = False
    total = 0
    while not STOP:
        rc = view.poll()
        if rc is not None:
            log.info("view exited rc=%s", rc)
            break
        ready, _, _ = select.select([conn,view.stdout], [], [], 0.25)
        now = time.monotonic()
        if view.stdout in ready:
            msg=view.stdout.readline().decode().strip().split()
            if len(msg)==4:
                heartbeat=now
                inp,shown,skip,elapsed=map(int,msg)
                fps=mbps=0.
                if prev and elapsed>prev[0]:
                    fps=round(1000*(shown-prev[1])/(elapsed-prev[0]),1)
                    mbps=round(.008*(total-prev[2])/(elapsed-prev[0]),2)
                demand.sample(now,skip,fps)
                prev=(elapsed,shown,total)
                write_state("streaming","副屏显示中",frames=shown,skipped=skip,packets=inp,fps=fps,mbps=mbps,
                            elapsed=elapsed,bytes=total,pid=view.pid,boost=demand.enabled)
        if VIEW.name=="view_sync" and now-heartbeat>4 and got_data:
            log.warning("no swap heartbeat; restarting viewer")
            return False
        if conn in ready:
            try:
                data = conn.recv(16384)
            except OSError as e:
                log.info("receive error: %s", e)
                break
            if not data:
                log.info("peer closed after %d bytes", total)
                break
            try:
                off = 0
                blocked_since = None
                while off < len(data):
                    if STOP:
                        return False
                    rc = view.poll()
                    if rc is not None:
                        log.info("view exited during write rc=%s", rc)
                        return False
                    if select.select([],[fd],[],0.5)[1]:
                        off += os.write(fd, memoryview(data)[off:])
                        blocked_since = None
                        continue
                    if blocked_since is None:
                        blocked_since = time.monotonic()
                    elif time.monotonic() - blocked_since > 1.5:
                        log.warning("decoder pipe blocked for 1.5s")
                        return False
            except (BrokenPipeError, OSError) as e:
                log.info("view stdin closed: %s", e)
                break
            got_data = True
            last = now
            total += len(data)
        elif not got_data:
            if now - started > 12:
                log.warning("no video received within 12s of connect; closing")
                break
        elif now - last > 5:
            log.warning("video stalled for 5s; closing connection")
            break
    return got_data


def has_video(conn):
    conn.settimeout(2)
    try:
        header=conn.recv(7,socket.MSG_PEEK)
        return bool(header) and header.startswith(b"\x00")
    except OSError:
        return False


def handle_connection(conn, peer, srv):
    if peer[0] != WINDOWS_IP or not has_video(conn):
        conn.close()
        log.warning("rejected connection from %r", peer)
        return
    log.info("accepted connection from %s", peer)
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    for name, val in (("TCP_KEEPIDLE", 6), ("TCP_KEEPINTVL", 2), ("TCP_KEEPCNT", 3)):
        if hasattr(socket, name):
            try:
                conn.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), val)
            except OSError:
                pass
    write_state("streaming", f"正在接收 {peer[0]} 的画面", peer=peer[0])
    begin_compositor()
    view = None
    try:
        # Let the renderer catch up after a startup burst or desktop reconfiguration.
        env=ENV.copy()
        if (RUNTIME/"trace").exists():env["AGS_TRACE"]="1"
        swap="1" if (HERE/"vsync.enabled").exists() else "0"
        view = subprocess.Popen([str(VIEW), swap], stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                bufsize=0,cwd=str(VENUS),env=env)
        while not STOP and pump(conn,view) and view.poll() is None:
            conn.close()
            write_state("holding","正在等待电脑恢复画面",pid=view.pid)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and not STOP:
                try: conn,peer=srv.accept()
                except socket.timeout:continue
                if peer[0]!=WINDOWS_IP:
                    conn.close()
                    continue
                if not has_video(conn):return
                log.info("reusing viewer pid=%s",view.pid)
                break
            else:break
    except Exception:
        log.exception("error while streaming; will accept another connection")
    finally:
        if view is not None:
            stop_view(view)
        restore_panels()
        restore_compositor()
        try:
            conn.close()
        except OSError:
            pass
        write_state("waiting", "等待电脑连接")
        log.info("session finished; back to waiting")


def main():
    global STOP
    setup_logging()
    log.info("receiver starting; pid=%s uid=%s python=%s", os.getpid(), os.getuid(), sys.version.split()[0])
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    cleanup_orphan_compositor()
    restore_panels()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", PORT))
    srv.listen(4)
    srv.settimeout(1.0)
    log.info("listening on TCP %d; accepting only %s", PORT, WINDOWS_IP)
    write_state("waiting", "等待电脑连接")
    try:
        while not STOP:
            try:
                conn, peer = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                if STOP:
                    break
                log.exception("accept failed")
                time.sleep(0.5)
                continue
            try:
                handle_connection(conn, peer, srv)
            except Exception:
                log.exception("connection handler failed")
                try:
                    conn.close()
                except OSError:
                    pass
                write_state("waiting", "等待电脑连接")
    finally:
        restore_compositor()
        srv.close()
        write_state("stopped", "接收服务已停止")
        log.info("receiver stopped")


if __name__ == "__main__":
    main()
