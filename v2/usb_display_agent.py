#!/usr/bin/env python3
"""Windows-side control agent for the ags-w09 USB display.

Stays alive in the logged-in user session. Both the Windows launcher and the
tablet launcher talk to this single control plane:
  tablet  --HTTP over USB NCM-->  agent (0.0.0.0:8000, remote checked)
  Windows --HTTP localhost----->  agent
The agent starts the tablet's systemd user receiver over the existing SSH/WSL
link, then runs the display engine. The receiver is always listening and does
not need a click on the tablet.
"""
from __future__ import annotations
import json
import logging
import logging.handlers
import os
import subprocess as sp
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
LOGS = ROOT / "logs"
RUNTIME.mkdir(exist_ok=True)
LOGS.mkdir(exist_ok=True)
ENGINE = ROOT / "usb_display_engine.py"
ENGINE_STATE = RUNTIME / "engine_state.json"
STOP_FILE = RUNTIME / "stop.request"
from ags_ssh import ssh_base
PYTHON = Path(sys.executable)
if PYTHON.name.lower() == "pythonw.exe" and PYTHON.with_name("python.exe").exists():
    PYTHON = PYTHON.with_name("python.exe")
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0)
ALLOWED = {"127.0.0.1", "172.16.42.1"}

log = logging.getLogger("agent")


def setup_logging():
    h = logging.handlers.RotatingFileHandler(LOGS / "agent.log", maxBytes=512 * 1024, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    if sys.stderr is not None and sys.stderr.isatty():
        s = logging.StreamHandler(sys.stderr)
        s.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        root.addHandler(s)


def read_engine_state():
    try:
        return json.loads(ENGINE_STATE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _ensure_remote():
    remote = (
        "export XDG_RUNTIME_DIR=/run/user/10000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/10000/bus; "
        "systemctl --user start usb-display-receiver.service || exit 11; "
        "i=0; while [ $i -lt 60 ]; do "
        "if grep -q '\"state\": \"waiting\"' /run/user/10000/usb-display/receiver.state 2>/dev/null || "
        "grep -q '\"state\": \"holding\"' /run/user/10000/usb-display/receiver.state 2>/dev/null; then exit 0; fi; "
        "i=$((i+1)); sleep 0.25; done; "
        "echo RECEIVER_TIMEOUT >&2; cat /run/user/10000/usb-display/receiver.state >&2; exit 12"
    )
    try:
        ssh = ssh_base() + [remote]
    except Exception as e:
        log.exception("native SSH unavailable")
        return False, f"无法准备原生 SSH 连接: {e}"
    log.info("ensuring tablet receiver over native OpenSSH USB link")
    try:
        cp = sp.run(ssh, stdout=sp.PIPE, stderr=sp.PIPE, timeout=35, creationflags=CREATE_NO_WINDOW)
    except Exception as e:
        log.exception("ensure receiver subprocess failed")
        return False, f"调用原生 OpenSSH 失败: {e}"
    out = cp.stdout.decode("utf-8", "replace").strip()
    err = cp.stderr.decode("utf-8", "replace").strip()
    log.info("ensure rc=%s out=%r err=%r", cp.returncode, out[-500:], err[-500:])
    if cp.returncode == 0:
        return True, "平板接收器已就绪"
    tail = (err or out).splitlines()[-1:] or ["无输出"]
    return False, f"无法连接平板接收端 (rc={cp.returncode})。{tail[0][:200]}。请确认数据线已接好、平板已开机解锁。"


class Agent:
    def __init__(self):
        self.lock = threading.RLock()
        self.state = "idle"
        self.message = "待机：点击电脑端或平板端的 USB 副屏即可连接"
        self.since = time.time()
        self.proc = None
        self.cancel = None
        self.stopping = False
        self.edge_mode = False
        self.touch_requested = False
        self.want=False
        self.cleanup=False
        self.retry_at=0
        self.edge_warning=""
        self.bridge = None

    def _set(self, state, message):
        with self.lock:
            self.state = state
            self.message = message
            self.since = time.time()

    def status(self):
        with self.lock:
            d = {
                "ok": True,
                "service": "ags-w09-usb-display",
                "version": 2,
                "agent_pid": os.getpid(),
                "state": self.state,
                "message": self.message,
                "since": self.since,
                "engine_pid": self.proc.pid if self.proc is not None else None,
                "edge_mode": self.edge_mode,
                "resume_pending": self.want and self.proc is None,
                "touch_mode": bool(self.touch_requested),
                "touch_status": (self.bridge.status if self.bridge is not None else "已关闭"),
            }
        if d['resume_pending'] and d['state'] in ('error','idle'):
            d.update(state='reconnecting', message='等待平板重新连接，点击关闭可取消')
        es = read_engine_state()
        if es and d["engine_pid"] and es.get("pid")==d["engine_pid"] and d["state"]!="stopping":
            d["engine_state"] = es
            if es.get("message"):
                d["message"] = es["message"]
            if es.get("state") == "reconnecting":
                d["state"] = "reconnecting"
        if self.edge_warning:d['message']+=" · "+self.edge_warning
        return d

    def edge_lost(self,bridge):
        with self.lock:
            if self.bridge is not bridge or not self.edge_mode:return
            self.edge_mode=False
        self.sync_bridge()

    def sync_bridge(self):
        # Bridge lives in the resident agent, not in the GUI window, so edge
        # gestures keep working when GUI is closed or started from tablet, and
        # there is never more than one Bridge/SOURCE.
        with self.lock:
            active = self.state in ("running", "reconnecting") and (self.edge_mode or self.touch_requested)
            want_touch = self.touch_requested
            b = self.bridge
        if active:
            if b is None or not b.thread.is_alive():
                try:
                    from usb_touch import Bridge
                    nb = Bridge(forward_touch=want_touch)
                    nb.on_edge_lost=self.edge_lost
                    with self.lock:
                        if self.bridge is b:
                            self.bridge = nb
                        else:
                            nb.stop()
                except Exception as e:
                    log.exception("bridge spawn failed")
            else:
                b.forward_touch = want_touch
                if not want_touch:
                    b.status = "全屏鼠标 · 手势已开启" if self.edge_mode else "已关闭"
        elif b is not None:
            b.stop()
            with self.lock:
                if self.bridge is b:
                    self.bridge = None

    def set_touch(self, on):
        self.touch_requested = bool(on)
        self.sync_bridge()
        log.info("touch_requested=%s", self.touch_requested)
        return True, ("平板触控已开启" if on else "平板触控已关闭")

    def set_edge(self, on):
        if not on:
            self.edge_mode=False
            self.sync_bridge()
        cmd = "printf "+("1" if on else "0")+" > /run/user/10000/ags-edge-mode"
        try:
            ssh = ssh_base() + [cmd]
            cp = sp.run(ssh, stdout=sp.PIPE, stderr=sp.PIPE, timeout=8, creationflags=CREATE_NO_WINDOW)
            if cp.returncode != 0:
                log.warning("edge-mode remote rc=%s err=%r", cp.returncode, cp.stderr[-200:])
                return False, ("设置全屏鼠标失败" if on else "平板面板需手动恢复，等待本地超时")
        except Exception as e:
            log.exception("edge-mode remote failed")
            return False, (f"设置全屏鼠标失败: {e}" if on else "平板面板需手动恢复，等待本地超时")
        self.edge_warning=""
        self.edge_mode = bool(on)
        log.info("edge-mode=%s", self.edge_mode)
        self.sync_bridge()
        return True, "全屏鼠标已开启" if on else "全屏鼠标已关闭"

    def supervise(self):
        while True:
            time.sleep(2)
            try:
                with self.lock:
                    if not self.want or self.stopping or self.cleanup:continue
                    proc=self.proc
                    if proc and proc.poll() is None:
                        es=read_engine_state() or {}
                        age=(time.monotonic()-es["heartbeat"] if es.get("pid")==proc.pid and "heartbeat" in es
                             else time.time()-self.since)
                        if age>16 and self.proc is proc:
                            log.warning("heartbeat lost pid=%d",proc.pid)
                            proc.terminate()
                        continue
                    if self.state not in ("idle","error") or time.monotonic()<self.retry_at:continue
                import socket
                with socket.create_connection(("172.16.42.1",22),timeout=.7):pass
                self.start(retry=True)
            except OSError:pass
            except Exception:log.exception("supervisor")

    def start(self,retry=False):
        with self.lock:
            if getattr(self,"keyboard",None):
                self.keyboard.terminate()
                self.keyboard=None
            if retry and not self.want:return self.status()
            if self.cleanup:
                self.want=True
                return self.status()
            if self.state in ("starting", "running", "stopping", "reconnecting"):
                return self.status()
            if self.state == "error":
                self.message = "重新尝试启动…"
            self.state = "starting"
            self.message = "正在唤醒平板接收端…"
            self.since = time.time()
            self.stopping = False
            self.retry_at=time.monotonic()+6
            self.touch_requested = False
            cancel = threading.Event()
            self.cancel = cancel
        threading.Thread(target=self._start_worker, args=(cancel,), daemon=True, name="start-worker").start()
        return self.status()

    def _start_worker(self, cancel):
        try:
            ok, detail = _ensure_remote()
            if cancel.is_set():
                self._set("idle", "已取消")
                return
            if not ok:
                self._set("error", detail)
                return
            with self.lock:
                if cancel.is_set():
                    self._set("idle", "已取消")
                    return
                if STOP_FILE.exists(): STOP_FILE.replace(RUNTIME/"stop.previous")
                out = open(LOGS / "engine.console.log", "ab", buffering=0)
                try:
                    proc = sp.Popen([str(PYTHON), str(ENGINE)], cwd=str(ROOT), stdout=out, stderr=sp.STDOUT, creationflags=CREATE_NO_WINDOW, env=dict(os.environ, AGS_AGENT_PID=str(os.getpid())))
                finally:
                    out.close()
                self.want=True
                self.proc = proc
                self.state = "running"
                self.message = "副屏正在连接…"
                self.since = time.time()
                log.info("engine spawned pid=%s", proc.pid)
            self.sync_bridge()
            rc = proc.wait()
            log.info("engine pid=%s exited rc=%s", proc.pid, rc)
            es = read_engine_state() or {}
            with self.lock:
                self.cleanup=True
                self.proc = None
                if self.stopping:
                    self.state = "idle"
                    self.message = "副屏已关闭"
                elif rc == 0:
                    self.state = "idle"
                    self.message = es.get("message") or "副屏已关闭"
                else:
                    self.state = "error"
                    self.message = es.get("message") or f"引擎异常退出 (代码 {rc})"
                self.stopping = False
                self.since = time.time()
            self.touch_requested = False
            had_edge = self.edge_mode
            self.edge_mode = False
            self.sync_bridge()
            if had_edge:
                ok,msg=self.set_edge(False)
                if not ok:self.edge_warning=msg
            try:
                import win32_display as wd
                if wd.PENDING.exists():
                    import display_session
                    display_session.park()
                    log.warning("engine exited with pending display snapshot; restoring")
                    wd.recover_or_archive()
            except Exception:
                log.exception("post-exit pending restore failed")
        except Exception as e:
            log.exception("start worker failed")
            with self.lock:
                self.proc = None
                self.state = "error"
                self.message = f"启动失败: {e}"
                self.since = time.time()

        finally:
            with self.lock:self.cleanup=False

    def stop(self):
        with self.lock:
            self.want=False
            state = self.state
            if state in ("idle",):
                return self.status()
            if state == "error":
                self.state = "idle"
                self.message = "已清除错误状态"
                self.since = time.time()
                return self.status()
            self.stopping = True
            self.touch_requested = False
            had_edge = self.edge_mode
            self.edge_mode = False
            self.sync_bridge()
            if had_edge:
                ok,msg=self.set_edge(False)
                if not ok:self.edge_warning=msg
            if self.cancel is not None:
                self.cancel.set()
            if self.proc is not None:
                self.state = "stopping"
                self.message = "正在关闭副屏并恢复显示布局…"
                self.since = time.time()
                try:
                    STOP_FILE.write_text("stop", encoding="utf-8")
                except Exception:
                    log.exception("could not write stop file")
                p = self.proc
                threading.Thread(target=self._force_stop_later, args=(p,), daemon=True, name="stop-watchdog").start()
            elif state == "starting":
                self.state = "stopping"
                self.message = "正在取消启动…"
                self.since = time.time()
            return self.status()

    def _force_stop_later(self, proc):
        for _ in range(80):
            time.sleep(0.25)
            if proc.poll() is not None:
                return
        log.warning("engine did not stop within 20s; terminating pid=%s", proc.pid)
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except sp.TimeoutExpired:
            proc.kill()


AGENT = Agent()


class Handler(BaseHTTPRequestHandler):
    server_version = "AgsW09UsbDisplay/2"
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        log.info("http %s %s", self.client_address[0], fmt % args)

    def _allowed(self):
        return self.client_address[0] in ALLOWED

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _deny(self):
        self._json(403, {"ok": False, "error": "only the USB host 172.16.42.1 or localhost may control this agent"})

    def do_GET(self):
        if not self._allowed():
            self._deny(); return
        path = self.path.split("?", 1)[0]
        if path == "/clock":
            self._json(200,{"utc":int(time.time())})
            return
        if path == "/metrics":
            from host_metrics import metrics
            self._json(200,metrics())
        elif path == "/status":
            self._json(200, AGENT.status())
        else:
            self._json(404, {"ok": False, "error": "use GET /status, POST /start, POST /stop, POST /toggle"})

    def do_POST(self):
        if not self._allowed():
            self._deny(); return
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n > 4096:
                self._json(413, {"ok": False}); return
            if n:
                self.rfile.read(n)
            path = self.path.split("?", 1)[0]
            if path=="/keyboard":
                if self.client_address[0]!="172.16.42.1" or self.headers.get("X-AGS-Action")!="1":
                    self._deny()
                    return
                from pc_keyboard import host
                ok=host(AGENT)
                self._json(200 if ok else 409,{"ok":ok})
            elif path.startswith("/action/"):
                if self.headers.get("X-AGS-Action")!="1":
                    self._deny()
                    return
                from host_actions import invoke
                try:
                    invoke(path.split("/")[-1])
                except (ValueError,OSError) as error:
                    self._json(400,{"ok":False,"message":str(error)})
                else:
                    self._json(200,{"ok":True,"message":"已发送"})
            elif path.startswith("/edge-mode/"):
                on = path.endswith("/on")
                if path not in ("/edge-mode/on", "/edge-mode/off"):
                    self._json(404, {"ok": False}); return
                ok, msg = AGENT.set_edge(on)
                self._json(200 if ok else 500, {"ok": ok, "message": msg, "edge_mode": AGENT.edge_mode})
            elif path in ("/touch/on", "/touch/off"):
                ok, msg = AGENT.set_touch(path.endswith("/on"))
                self._json(200 if ok else 500, {"ok": ok, "message": msg, "touch_mode": AGENT.touch_requested})
            elif path=="/reconnect":
                proc=AGENT.proc
                if proc and proc.poll() is None:
                    import psutil
                    for child in psutil.Process(proc.pid).children():
                        if child.name().lower()=="ffmpeg.exe":
                            child.terminate()
                self._json(202,AGENT.status())
            elif path == "/start":
                self._json(202, AGENT.start())
            elif path == "/stop":
                self._json(202, AGENT.stop())
            elif path == "/toggle":
                st = AGENT.status()["state"]
                self._json(202, AGENT.stop() if st in ("running", "starting", "reconnecting") else AGENT.start())
            else:
                self._json(404, {"ok": False, "error": "not found"})
        except Exception:
            log.exception("POST handler failed")
            try:
                self._json(500, {"ok": False, "error": "internal agent error"})
            except Exception:
                pass


def hotkey():
    import ctypes as c
    from ctypes import wintypes
    user=c.windll.user32
    if not user.RegisterHotKey(None,0x4129,0x4003,0x78):
        log.warning("Ctrl+Alt+F9 unavailable")
        return
    msg=wintypes.MSG()
    while user.GetMessageW(c.byref(msg),None,0,0)>0:
        if msg.message==0x312:
            if AGENT.status()["state"] in ("idle","error"):AGENT.start()
            else:AGENT.stop()


def main():
    setup_logging()
    log.info("agent starting pid=%s python=%s", os.getpid(), sys.executable)
    try:
        import win32_display as wd
        if wd.PENDING.exists():
            log.warning("pending display snapshot found on agent start; restoring")
            wd.recover_or_archive()
    except Exception:
        log.exception("startup pending check failed")
    port = int(os.environ.get("USB_DISPLAY_AGENT_PORT", "8000"))
    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError:
        log.exception("cannot bind agent port %s (is another agent running?)", port)
        return 1
    httpd.daemon_threads = True
    threading.Thread(target=AGENT.supervise,daemon=True).start()
    threading.Thread(target=hotkey,daemon=True).start()
    try:
        import display_session
        display_session.park()
    except Exception:
        log.exception("idle layout")
    log.info("agent listening on 0.0.0.0:%s", port)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        log.info("agent stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
