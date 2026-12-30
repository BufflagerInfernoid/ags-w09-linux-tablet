"""XFCE dock action for Firefox.

Reuses an existing main window, serializes cold starts, recovers stale profile
locks left by killed instances, and verifies activation above the fullscreen
view_sync window. Never touches recent_crashes or process kills.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess as sp
import time

LOG_DIR = Path("/home/user/venus60/logs")
BROWSER_LOG = LOG_DIR / "browser.log"
FF_STDERR_LOG = LOG_DIR / "firefox-stderr.log"
XDG_RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/run/user/10000")
ONBOARD_DEST = "org.onboard.Onboard"
ONBOARD_PATH = "/org/onboard/Onboard/Keyboard"
ONBOARD_IFACE = "org.onboard.Onboard.Keyboard"
LOCAL_FLAG = Path("/run/user/10000/ags-local-app")


def setup_env():
    os.environ.setdefault("DISPLAY", ":0")
    os.environ.setdefault("XAUTHORITY", "/home/user/.Xauthority")
    os.environ.setdefault("XDG_RUNTIME_DIR", XDG_RUNTIME)
    os.environ.setdefault("HOME", "/home/user")
    os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={XDG_RUNTIME}/bus")


def log(msg):
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if BROWSER_LOG.exists() and BROWSER_LOG.stat().st_size > 262144:
            tail = BROWSER_LOG.read_bytes()[-131072:]
            BROWSER_LOG.write_bytes(tail)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with BROWSER_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{stamp} [{os.getpid()}] {msg}\n")
    except Exception:
        pass


def run(args, timeout=5):
    try:
        return sp.run(args, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:
        log(f"command failed {args[:3]}: {exc}")
        return None


def firefox_pids():
    """PIDs whose argv[0] is the firefox binary (never matches our python argv)."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            parts = entry.read_bytes().split(b"\0")
            argv0 = parts[0].decode(errors="replace")
            if argv0 == "firefox" or argv0.endswith("/firefox"):
                found.append(int(entry.parent.name))
        except Exception:
            continue
    return found


def window_types(wid):
    r = run(["xprop", "-id", wid, "_NET_WM_WINDOW_TYPE"])
    return r.stdout if r and r.returncode == 0 else ""


def geometry(wid):
    r = run(["xdotool", "getwindowgeometry", "--shell", wid])
    if not r or r.returncode != 0:
        return {}
    return dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)


def window():
    """Topmost visible main browser window; excludes small/dialog windows."""
    result = run(["xdotool", "search", "--onlyvisible", "--class", "^firefox$"])
    if not result:
        return None
    for wid in reversed(result.stdout.split()):
        types = window_types(wid)
        if "_NET_WM_WINDOW_TYPE_NORMAL" not in types or "DIALOG" in types:
            continue
        size = geometry(wid)
        try:
            w, h = int(size.get("WIDTH", 0)), int(size.get("HEIGHT", 0))
        except ValueError:
            continue
        if w >= 320 and h >= 200:
            return wid
    return None


def any_firefox_window():
    """Any usable visible Firefox window, including dialogs; ignore tiny hidden ones."""
    result = run(["xdotool", "search", "--onlyvisible", "--class", "^firefox$"])
    if not result:
        return None
    for wid in reversed(result.stdout.split()):
        size = geometry(wid)
        try:
            w, h = int(size.get("WIDTH", 0)), int(size.get("HEIGHT", 0))
        except ValueError:
            continue
        if w >= 200 and h >= 120:
            return wid
    return None


def workarea():
    r = run(["xprop", "-root", "_NET_WORKAREA"])
    m = re.search(r"=\s*(-?\d+),\s*(-?\d+),\s*(\d+),\s*(\d+)", r.stdout if r else "")
    return tuple(int(v) for v in m.groups()) if m else None


def onboard_visible():
    r = run(["busctl", "--user", "get-property", ONBOARD_DEST, ONBOARD_PATH,
             ONBOARD_IFACE, "Visible"], timeout=3)
    return bool(r and r.returncode == 0 and r.stdout.strip() == "b true")


def ensure_workarea(log_prefix=""):
    """Only collapse Onboard when its strut is currently shrinking the desktop."""
    wa = workarea()
    if wa and wa[3] >= 650:
        return
    if onboard_visible():
        log(f"{log_prefix} hiding Onboard strut (workarea before={wa})")
        run(["busctl", "--user", "call", ONBOARD_DEST, ONBOARD_PATH, ONBOARD_IFACE, "Hide"])
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            time.sleep(0.15)
            wa = workarea()
            if wa and wa[3] >= 650:
                break
        log(f"{log_prefix} workarea after={workarea()}")


def active_id():
    r = run(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
    m = re.search(r"#\s*(0x[0-9a-fA-F]+)", r.stdout if r else "")
    return int(m.group(1), 16) if m else None


def viewer_windows():
    r = run(["xdotool", "search", "--onlyvisible", "--class", "^view_sync$"])
    return r.stdout.split() if r and r.returncode == 0 else []


def wm_state(wid):
    r = run(["xprop", "-id", wid, "_NET_WM_STATE"])
    return r.stdout if r and r.returncode == 0 else ""


def set_viewer_fullscreen(on):
    # view_sync is still streaming even when unfullscreened; removing FULLSCREEN
    # lets normal-layer local windows appear above it.
    for vw in viewer_windows():
        run(["xdotool", "windowstate", "--add" if on else "--remove", "FULLSCREEN", vw])


def stacking_ok(wid):
    r = run(["xprop", "-root", "_NET_CLIENT_LIST_STACKING"])
    ids = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", r.stdout if r else "")]
    try:
        target = int(wid)
    except ValueError:
        return False
    if target not in ids:
        return False
    pos = ids.index(target)
    return not any(ids.index(v) > pos and "_NET_WM_STATE_FULLSCREEN" in wm_state(str(v))
                   for v in ids if v in [int(x) for x in viewer_windows()])


def maximize_and_raise(wid):
    run(["xdotool", "windowstate", "--add", "MAXIMIZED_VERT", wid])
    run(["xdotool", "windowstate", "--add", "MAXIMIZED_HORZ", wid])
    run(["xdotool", "windowraise", wid])
    run(["xdotool", "windowactivate", wid])


def activate(wid):
    set_viewer_fullscreen(False)
    ensure_workarea()
    maximize_and_raise(wid)
    # Write local-mode flag only after Firefox is in front, otherwise
    # tablet_control.check_local_mode() may treat viewer/desktop as active and
    # immediately restore fullscreen + delete the flag.
    if active_id() == int(wid):
        try:
            LOCAL_FLAG.write_text(str(wid))
        except OSError:
            pass
    time.sleep(0.6)
    # Cold start focuses the URL bar, which can auto-show Onboard right after map.
    wa = workarea()
    if onboard_visible() and wa and wa[3] < 650:
        ensure_workarea("post-map ")
        maximize_and_raise(wid)
    time.sleep(0.4)
    ok = active_id() == int(wid)
    above = stacking_ok(wid)
    if not ok or not above:
        run(["xdotool", "windowraise", "windowactivate", wid])
        for vw in viewer_windows():
            if "_NET_WM_STATE_FULLSCREEN" in wm_state(vw):
                run(["xdotool", "windowstate", "--remove", "FULLSCREEN", vw])
        time.sleep(0.4)
        ok = active_id() == int(wid)
        above = stacking_ok(wid)
    size = geometry(wid)
    wa = workarea()
    log(f"activate wid={wid} foreground={ok} above_viewer={above} "
        f"size={size.get('WIDTH')}x{size.get('HEIGHT')} "
        f"pos={size.get('X')},{size.get('Y')} workarea={wa}")
    return ok and above


def profile_dirs():
    roots = [Path("/home/user/.config/mozilla/firefox"), Path("/home/user/.mozilla/firefox")]
    dirs = set()
    for root in roots:
        ini = root / "profiles.ini"
        if ini.exists():
            try:
                for line in ini.read_text(errors="replace").splitlines():
                    if line.startswith("Path="):
                        p = Path(line[5:].strip())
                        p = p if p.is_absolute() else root / p
                        if p.is_dir():
                            dirs.add(p)
            except Exception:
                pass
        if root.is_dir():
            for p in root.glob("*.default*"):
                if p.is_dir():
                    dirs.add(p)
    return sorted(dirs)


def pid_is_firefox(pid):
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0]
        return cmdline == b"firefox" or cmdline.endswith(b"/firefox")
    except Exception:
        return False


def clean_stale_locks():
    """Remove lock symlink / .parentlock only when their PID is not a live firefox."""
    for prof in profile_dirs():
        lock = prof / "lock"
        parentlock = prof / ".parentlock"
        try:
            if lock.is_symlink():
                target = os.readlink(str(lock))
                m = re.search(r"\+(\d+)$", target)
                pid = int(m.group(1)) if m else -1
                if pid > 0 and pid_is_firefox(pid):
                    continue
                lock.unlink()
                parentlock.unlink(missing_ok=True)
                log(f"removed stale profile lock {lock} -> {target}")
            elif parentlock.exists() and not firefox_pids():
                parentlock.unlink(missing_ok=True)
                log(f"removed orphan .parentlock in {prof}")
        except Exception as exc:
            log(f"lock cleanup warning in {prof}: {exc}")


def fix_xulstore():
    """Fix tiny saved geometry only while Firefox is completely stopped.

    Firefox stores main-window under per-document keys such as
    "chrome://browser/content/browser.xhtml".
    """
    if firefox_pids():
        return
    for prof in profile_dirs():
        xs = prof / "xulstore.json"
        if not xs.exists():
            continue
        try:
            data = json.loads(xs.read_text(encoding="utf-8"))
            targets = []
            if isinstance(data.get("main-window"), dict):
                targets.append(data["main-window"])
            for section in data.values():
                if isinstance(section, dict) and isinstance(section.get("main-window"), dict):
                    targets.append(section["main-window"])
            changed = False
            for mw in targets:
                w, h = int(mw.get("width", 0)), int(mw.get("height", 0))
                if mw.get("sizemode") != "maximized" or w < 900 or h < 550:
                    old_mode = mw.get("sizemode")
                    mw.update({"sizemode": "maximized", "screenX": "0", "screenY": "49",
                               "width": "1280", "height": "702"})
                    changed = True
                    log(f"normalized xulstore main-window in {prof} (was {w}x{h} {old_mode})")
            if changed:
                bak = prof / "xulstore.json.bak_1230"
                if not bak.exists():
                    bak.write_bytes(xs.read_bytes())
                tmp = xs.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, xs)
        except Exception as exc:
            log(f"xulstore fix warning in {prof}: {exc}")


def notify(title, body=""):
    args = ["notify-send", "-t", "4000", "-i", "firefox", title]
    if body:
        args.append(body)
    run(args, timeout=3)


def open_log_file(path, limit):
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > limit:
            tail = path.read_bytes()[-limit // 2:]
            path.write_bytes(tail)
        f = path.open("ab", buffering=0)
        f.write(f"\n=== launcher start {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n".encode())
        return f
    except Exception:
        return None


def main():
    setup_env()
    start = time.monotonic()
    lock_path = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "ags-firefox.lock"
    lock_file = lock_path.open("a")
    deadline = time.monotonic() + 20
    while True:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() > deadline:
                log("gave up waiting for launcher lock (20s)")
                lock_file.close()
                return 1
            time.sleep(0.25)

    was_fullscreen = [w for w in viewer_windows() if "_NET_WM_STATE_FULLSCREEN" in wm_state(w)]

    def show_local():
        # Immediate visible feedback on click: reveal local desktop instead of
        # keeping the fullscreen secondary-display layer over the screen.
        set_viewer_fullscreen(False)
        r = run(["xdotool", "search", "--onlyvisible", "--class", "^xfdesktop$"])
        for w in (r.stdout.split() if r and r.returncode == 0 else []):
            run(["xdotool", "windowraise", "windowactivate", w])

    def revert_local():
        try:
            LOCAL_FLAG.unlink()
        except OSError:
            pass
        current = set(viewer_windows())
        for w in was_fullscreen:
            if w in current:
                run(["xdotool", "windowstate", "--add", "FULLSCREEN", w])
        log("reverted local mode after failed launch")

    try:
        wid = window()
        if wid:
            log(f"reuse existing main window wid={wid}")
            activate(wid)
            return 0

        show_local()
        pids = firefox_pids()
        if pids:
            # Another launch is in progress or Firefox is showing a dialog.
            log(f"firefox processes alive {pids} but no main window yet; waiting")
            for _ in range(180):
                time.sleep(0.25)
                wid = window()
                if wid:
                    activate(wid)
                    return 0
            anyw = any_firefox_window()
            log(f"no main window after 45s; fallback={anyw}")
            if anyw:
                activate(anyw)
                notify("Firefox 正在显示提示窗口", "已为你切换到现有 Firefox 窗口")
                return 0
            revert_local()
            notify("Firefox 启动较慢", "请稍后再点一次图标")
            return 1

        clean_stale_locks()
        fix_xulstore()
        notify("正在打开 Firefox", "首次启动需要几秒钟")
        ff_log = open_log_file(FF_STDERR_LOG, 2 * 1024 * 1024)
        log("cold start firefox")
        try:
            proc = sp.Popen(["/usr/sbin/firefox"], stdin=sp.DEVNULL,
                            stdout=ff_log if ff_log else sp.DEVNULL,
                            stderr=ff_log if ff_log else sp.DEVNULL,
                            start_new_session=True)
        except Exception as exc:
            log(f"Popen firefox failed: {exc}")
            revert_local()
            notify("Firefox 启动失败", str(exc))
            return 1
        finally:
            if ff_log:
                ff_log.close()

        last_exit = None
        exited_at = None
        for _ in range(180):
            time.sleep(0.25)
            wid = window()
            if wid:
                time.sleep(0.3)
                ok = activate(wid)
                log(f"cold start window ready in {time.monotonic()-start:.2f}s ok={ok}")
                return 0
            rc = proc.poll()
            if rc is not None:
                if last_exit is None:
                    last_exit = rc
                    exited_at = time.monotonic()
                # Give remote-command handoff a brief chance to open a window.
                elif time.monotonic() - exited_at > 2.0:
                    break

        anyw = any_firefox_window()
        log(f"cold start FAILED rc={last_exit} after {time.monotonic()-start:.1f}s dialog={anyw}")
        if anyw:
            activate(anyw)
            notify("Firefox 正在显示提示窗口", "已为你切换到现有 Firefox 窗口")
            return 0
        revert_local()
        notify("Firefox 未能打开主窗口", "详情见 venus60/logs/browser.log")
        return 1
    finally:
        lock_file.close()


if __name__ == "__main__":
    raise SystemExit(main())
