"""Session-only, single-contact Windows touch + edge gestures for the MTT display."""
import base64,json,zlib
from ags_text import focused
import ctypes as c
from ctypes import wintypes as W
import pathlib
import subprocess as sp
import threading
import msvcrt
import os
import time
import win32_display as wd

HERE=pathlib.Path(__file__).resolve().parent
CFG=json.loads((HERE/'gesture_config.json').read_text(encoding='utf-8-sig'))
for k,lo,hi in [('right_step',5,100),('top_step',5,100),('pinch_start',.04,.5),('pinch_step',.02,.4),('left_distance',30,200),('glow_ms',5,80),('tap_slop',4,30),('tap_seconds',.1,1.2)]:
    if not lo<=CFG[k]<=hi:raise ValueError(k)
if {CFG['right_upper'],CFG['right_lower']}!={'pageup','pagedown'}:raise ValueError('right tap mapping')

# Raw XI2 events still reach the root selection under fullscreen SDL view_sync;
# non-raw Motion/Button events are swallowed by view_sync. From XI2.h:
# 18/19/20 are non-raw XI_Touch*, 22/23/24 are XI_RawTouchBegin/Update/End.
# RawTouch valuators are screen-aligned 0..65535 (no extra CTM rotation).
SOURCE = r"""
import ctypes as c, time, pathlib, select, subprocess as sp, re, os, math

os.environ.setdefault("DISPLAY", ":0")
os.environ.setdefault("XAUTHORITY", "/home/user/.Xauthority")

x = c.CDLL("libX11.so.6")
xi = c.CDLL("libXi.so.6")

x.XOpenDisplay.restype = c.c_void_p
x.XOpenDisplay.argtypes = [c.c_char_p]
x.XDefaultRootWindow.restype = c.c_ulong
x.XDefaultRootWindow.argtypes = [c.c_void_p]
x.XDisplayWidth.restype = c.c_int
x.XDisplayWidth.argtypes = [c.c_void_p, c.c_int]
x.XDisplayHeight.restype = c.c_int
x.XDisplayHeight.argtypes = [c.c_void_p, c.c_int]
x.XConnectionNumber.argtypes = [c.c_void_p]
x.XPending.argtypes = [c.c_void_p]
x.XNextEvent.argtypes = [c.c_void_p, c.c_void_p]
x.XSync.argtypes = [c.c_void_p, c.c_int]
x.XQueryPointer.argtypes = [c.c_void_p, c.c_ulong, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p]
x.XGetEventData.argtypes = [c.c_void_p, c.c_void_p]
x.XGetEventData.restype = c.c_int
x.XFreeEventData.argtypes = [c.c_void_p, c.c_void_p]
xi.XQueryExtension.argtypes = [c.c_void_p, c.c_char_p, c.POINTER(c.c_int), c.POINTER(c.c_int), c.POINTER(c.c_int)]
xi.XIQueryVersion.argtypes = [c.c_void_p, c.POINTER(c.c_int), c.POINTER(c.c_int)]
xi.XISelectEvents.argtypes = [c.c_void_p, c.c_ulong, c.c_void_p, c.c_int]


class XIEventMask(c.Structure):
    _fields_ = [("deviceid", c.c_int), ("mask_len", c.c_int), ("mask", c.POINTER(c.c_ubyte))]


class XGenericEventCookie(c.Structure):
    _fields_ = [("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int),
                ("display", c.c_void_p), ("extension", c.c_int), ("evtype", c.c_int),
                ("cookie", c.c_ulong), ("data", c.c_void_p)]


d = c.c_void_p(x.XOpenDisplay(b":0"))
if not d:
    raise SystemExit(1)
r = x.XDefaultRootWindow(d)

op = c.c_int(); ev = c.c_int(); er = c.c_int()
if not xi.XQueryExtension(d, b"XInputExtension", c.byref(op), c.byref(ev), c.byref(er)):
    raise SystemExit(1)
major = c.c_int(2); minor = c.c_int(4)
if xi.XIQueryVersion(d, c.byref(major), c.byref(minor)) != 0:
    raise SystemExit(1)

XI_RawButtonPress, XI_RawButtonRelease, XI_RawMotion = 15, 16, 17
XI_RawTouchBegin, XI_RawTouchUpdate, XI_RawTouchEnd = 22, 23, 24
RAW_EVENTS = (15, 16, 17, 22, 23, 24)
mask = (c.c_ubyte * 4)()
for t in RAW_EVENTS:
    mask[t >> 3] |= (1 << (t & 7))
em = XIEventMask(1, 4, c.cast(mask, c.POINTER(c.c_ubyte)))  # XIAllMasterDevices
if xi.XISelectEvents(d, r, c.byref(em), 1) != 0:
    raise SystemExit(1)
x.XSync(d, 0)

SW = x.XDisplayWidth(d, 0)
SH = x.XDisplayHeight(d, 0)


def touch_calibration():
    # Read cyttsp5 axis ranges (0..65535) and CTM for diagnostics.
    # RawTouch valuators are already screen-aligned; applying CTM rotates 90 deg.
    try:
        long_info = sp.check_output(["xinput", "list", "--long"], text=True, timeout=3)
        props = sp.check_output(["xinput", "list-props", "cyttsp5"], text=True, timeout=3)
    except Exception:
        return None
    m = re.search(r"Coordinate Transformation Matrix \([^)]*\):\s*([-\d.,\s]+)", props)
    if not m:
        return None
    try:
        ctm = [float(v) for v in m.group(1).split(",")]
    except ValueError:
        return None
    if len(ctm) != 9:
        return None
    block = long_info.split("cyttsp5", 1)[-1]
    ranges = re.findall(r"Range:\s*(-?[\d.]+)\s*-\s*(-?[\d.]+)", block)
    if len(ranges) < 2:
        return None
    try:
        xmin, xmax = map(float, ranges[0])
        ymin, ymax = map(float, ranges[1])
    except ValueError:
        return None
    if xmax <= xmin or ymax <= ymin:
        return None
    return xmin, xmax, ymin, ymax, ctm[:6]


CAL = touch_calibration()
DBG = pathlib.Path("/home/user/venus60/logs/touch-source.log")
DEBUG_TOUCH=pathlib.Path("/run/user/10000/usb-display/debug-touch").is_file()
DBG_HANDLE = None
DBG_LINES = 0


def dbg_line(msg):
    if not globals().get("DEBUG_TOUCH",False):return
    # Keep the log file open: reopening it for every touch update cost a few
    # syscalls per event and showed up as input lag.
    global DBG_HANDLE, DBG_LINES
    try:
        if DBG_HANDLE is None:
            DBG.parent.mkdir(parents=True, exist_ok=True)
            if DBG.exists() and DBG.stat().st_size > 65536:
                DBG.write_text("")
            DBG_HANDLE = DBG.open("a", encoding="utf-8", buffering=1)
        DBG_HANDLE.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
        DBG_LINES += 1
        if DBG_LINES % 256 == 0 and DBG_HANDLE.tell() > 65536:
            DBG_HANDLE.close()
            DBG_HANDLE = None
            DBG.write_text("")
    except OSError:
        try:
            if DBG_HANDLE is not None:
                DBG_HANDLE.close()
        except Exception:
            pass
        DBG_HANDLE = None


dbg_line(f"start screen={SW}x{SH} cal={CAL} mask={RAW_EVENTS}")


def raw_xy(ck):
    # XIValuatorState of XIRawEvent on LP64: mask_len +64, mask +72, values +80.
    base = ck.data
    if not base:
        return None
    mlen = c.c_int.from_address(base + 64).value
    mask_p = c.c_void_p.from_address(base + 72).value
    vals_p = c.c_void_p.from_address(base + 80).value
    if mlen <= 0 or mlen > 64 or not mask_p or not vals_p:
        return None
    found = {}
    idx = 0
    for bit in range(mlen * 8):
        if c.c_ubyte.from_address(mask_p + (bit >> 3)).value & (1 << (bit & 7)):
            if bit <= 32:
                try:
                    found[bit] = c.c_double.from_address(vals_p + 8 * idx).value
                except (OSError, ValueError):
                    return None
            idx += 1
    if 0 in found and 1 in found:
        return found[0], found[1]
    return None


def to_screen(vx, vy):
    if CAL:
        xmin, xmax, ymin, ymax, _ctm = CAL
        xn = (vx - xmin) / (xmax - xmin)
        yn = (vy - ymin) / (ymax - ymin)
        sx, sy = xn * SW, yn * SH
    else:
        sx, sy = vx, vy
    return int(max(0, min(SW - 1, round(sx)))), int(max(0, min(SH - 1, round(sy))))


evbuf = (c.c_long * 24)()
evp = c.cast(evbuf, c.c_void_p)
fd = x.XConnectionNumber(d)
ra = c.c_ulong(); rb = c.c_ulong(); qx = c.c_int(); qy = c.c_int()
wx = c.c_int(); wy = c.c_int(); qm = c.c_uint()
qrefs = [c.byref(v) for v in (ra, rb, qx, qy, wx, wy, qm)]


def streaming():
    try:
        return '"streaming"' in pathlib.Path("/run/user/10000/usb-display/receiver.state").read_text()
    except OSError:
        return False


def detail_of(ck):
    # XIRawEvent detail at offset 56; read BEFORE XFreeEventData.
    return c.c_int.from_address(ck.data + 56).value if ck.data else -1


FLAG = pathlib.Path("/run/user/10000/ags-panel")
LOCAL_FLAG = pathlib.Path("/run/user/10000/ags-local-app")
EDGE_FLAG = pathlib.Path("/run/user/10000/ags-edge-mode")
EDGE_TARGET = pathlib.Path("/run/user/10000/ags-edge-target")
EDGE_ACTIVE = pathlib.Path("/run/user/10000/ags-edge-active")
# Inner 1152x720 video rect matches view_fast.c glViewport(64,40,1152,720).
IX0, IX1, IY0, IY1 = 64, 1216, 40, 760
blocked = False
pending_move = None
touches = set()
tpos = {}
tstart = {}
primary = None
multi = None
edge_grab = False
left_button = False
emitted = None
px = py = 0
stamp = 0.0
alive = 0.0
gest = None
edge_stroke = False
top_tap_at = 0.0
left_tap_at = 0.0
last_edge_on = False


ctrl_count = 0


def ctrl(line):
    # The wheel flushes every 12 ms, so the debug log is throttled to keep the
    # last minutes readable; the line itself is always sent to the bridge.
    global ctrl_count
    ctrl_count += 1
    quiet = False
    if line.startswith("G "):
        try:
            quiet = abs(float(line.split()[2])) < 8 and (ctrl_count % 8) != 0
        except Exception:
            quiet = False
    if not quiet:
        dbg_line("ctrl " + line)
    print(line, flush=True)


def edge_strip(x, y):
    if y < IY0:
        return "top"
    if y >= IY1:
        return "bottom"
    if x < IX0:
        return "left"
    if x >= IX1:
        return "right"
    return "center"


def to_pc(x, y):
    # Map inner tablet rect to full Windows VDD 1280x800.
    return (int(max(0, min(1279, round((x - IX0) * 1280 / (IX1 - IX0))))),
            int(max(0, min(799, round((y - IY0) * 800 / (IY1 - IY0))))))


def edge_enabled():
    try:return EDGE_FLAG.read_text().strip()=="1" and time.time()-EDGE_FLAG.stat().st_mtime<7
    except OSError:return False

def edge_active():
    if not edge_enabled():
        return False
    try:
        if FLAG.read_text().strip() == "1":
            return False
    except OSError:
        pass
    return not LOCAL_FLAG.exists()


import socket
glow=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
glow.setblocking(False)
keys=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
keys.setblocking(False)
keys.bind("\0ags-entry-"+str(os.getuid()))
import base64
def typing():
    try:return FLAG.read_text().strip()=="2"
    except OSError:return False
def set_edge_active(strip,x=0,y=0):
    if not globals().get("glow"):return
    try:glow.sendto(f"{strip} {int(x)} {int(y)}".encode(),"\0ags-glow-10000")
    except OSError:pass

def clear_edge_active():
    set_edge_active("-")

def multi_points():
    ids = [i for i in touches if i in tpos]
    if not ids:
        return None, [], 0.0
    pts = [tpos[i] for i in ids]
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    dist = 0.0
    if len(pts) >= 2:
        dist = math.dist(pts[0], pts[1])
    return (cx, cy), ids, dist


def begin_multi(now):
    # B1/B2/B6: two or more fingers are a gesture, never a mouse move.
    global multi, blocked, gest, edge_stroke
    cent, ids, dist = multi_points()
    if cent is None:
        return
    multi = {"t0": now, "ids": set(ids), "c0": cent, "d0": dist,
             "fired": None, "last_r": 1.0, "mx": 0}
    blocked = True
    gest = None
    edge_stroke = False
    emit_pt((px, py), 0, now)
    dbg_line(f"multi start ids={sorted(ids)} c0={cent} d0={dist:.1f}")


def update_multi(now):
    global multi
    if multi is None:
        return
    cent, ids, dist = multi_points()
    if cent is None:
        return
    multi["ids"] = set(ids)
    for i in multi["ids"]:
        s = tstart.get(i)
        p = tpos.get(i)
        if s and p:
            multi["mx"] = max(multi["mx"], abs(p[0] - s[0]) + abs(p[1] - s[1]))
    dcx = cent[0] - multi["c0"][0]
    dcy = cent[1] - multi["c0"][1]
    d0 = multi["d0"]
    ratio = (dist / d0) if d0 > 20 else 1.0
    if multi["fired"] is None and abs(ratio - 1.0) > CFG["pinch_start"]:
        # B6: pinch -> zoom (the virtual desktop swipe was dropped).
        multi["fired"] = "zoom"
    if multi["fired"] == "zoom":
        # B6: pinch -> ctrl + wheel.
        steps=zoom_steps(ratio,multi["last_r"],CFG)
        if steps:
            multi["last_r"]+=steps*CFG["pinch_step"]
            ctrl(f"C zoom {steps} {int(cent[0])} {int(cent[1])}")
    dbg_line(f"multi ids={sorted(ids)} c=({cent[0]:.0f},{cent[1]:.0f}) "
             f"d={dist:.1f} r={ratio:.2f} fired={multi['fired']}")


def end_multi(now):
    global multi, blocked, edge_stroke, gest, edge_grab
    if multi is None:
        return
    dur = now - multi["t0"]
    mx = multi.get("mx", 0)
    dbg_line(f"multi end dur={dur:.3f} maxmove={mx} fired={multi['fired']}")
    multi = None
    blocked = False
    edge_stroke = False
    edge_grab = False
    gest = None
    emit_pt((px, py), 0, now)


def begin_stroke(x, y, now):
    global gest, edge_stroke, blocked, edge_grab
    if edge_active() and edge_strip(x, y) != "center" and not (x>=1210 and 80<=y<=145):
        st = edge_strip(x, y)
        gest = {"strip": st, "sx": x, "sy": y, "lx": x, "ly": y,
                "t": now, "acc": 0, "emit_t": now, "fired": False,
                "adjusted": False, "maxd": 0, "gat": 0.0}
        edge_stroke = True
        edge_grab = True
        blocked = False
        set_edge_active(st, x, y)
        # Tell the host that a strip was pressed, so it can place the pointer
        # on the secondary screen before any scrolling starts.
        ctrl("E " + st)
        dbg_line(f"gesture start strip={st} at {x},{y}")
        return
    edge_stroke = False
    edge_grab = False
    try:
        blocked = FLAG.read_text().strip() == "1" or LOCAL_FLAG.exists() or (x >= 1210 and 80 <= y <= 145)
    except OSError:
        pass
    pt = to_pc(x, y) if edge_active() else (x, y)
    emit_pt(pt, 0 if blocked else 1, now)


def move_stroke(x, y, now):
    if gest is None:
        if (touches or left_button) and not edge_stroke and not blocked:
            pt = to_pc(x, y) if edge_active() else (x, y)
            emit_pt(pt, 1, now)
        return
    st = gest["strip"]
    dx = x - gest["lx"]
    dy = y - gest["ly"]
    gest["lx"], gest["ly"] = x, y
    # A1: the glow follows the finger inside the strip.
    md = max(abs(x - gest["sx"]), abs(y - gest["sy"]))
    if md > gest["maxd"]:
        gest["maxd"] = md
    if now - gest["gat"] >= CFG["glow_ms"]/1000:
        gest["gat"] = now
        set_edge_active(st, x, y)
    if st == "left":
        if not gest["fired"]:
            if gest["sy"] - y > CFG["left_distance"]:
                ctrl("G left up")
                gest["fired"] = True
            elif y - gest["sy"] > CFG["left_distance"]:
                ctrl("G left down")
                gest["fired"] = True
    else:
        gest["acc"] += dy if st == "right" else dx
        if st in ("top","right") and gest["maxd"] < CFG["tap_slop"]:
            return
        # Wheel feel: no dead zone, flush every 12 ms or 8 px so the scroll
        # tracks the finger instead of lagging behind it.
        if now - gest["emit_t"] >= .012 or abs(gest["acc"]) >= 8:
            if gest["acc"]:
                ctrl(f"G {st} {gest['acc']}")
                gest["adjusted"] = True
            gest["acc"] = 0
            gest["emit_t"] = now


def check_long_press(now):
    # B5: hold the top strip for one second without moving -> mute toggle.
    # The test is the maximum travel since the press, so touch jitter does not
    # block it, and once it fires the strip keeps working for the volume.
    if gest is None or gest["strip"] != "top" or gest["fired"]:
        return
    if now - gest["t"] >= 1.0 and gest["maxd"] <= 10:
        ctrl("C mute")
        gest["fired"] = True
        gest["acc"] = 0


def flush_top_tap(now):
    global top_tap_at
    if not top_tap_at:return
    if not edge_active() or typing() or multi is not None:
        top_tap_at=0.0
        return
    if gest is not None:
        if gest["strip"]!="top" or gest["maxd"]>=CFG["tap_slop"] or gest["fired"]:
            top_tap_at=0.0
        return
    if now-top_tap_at>=.38:
        top_tap_at=0.0
        if EDGE_TARGET.exists() and EDGE_TARGET.read_text().strip()=="video" and streaming():
            ctrl("C playpause")


def end_stroke(x, y, now):
    global gest, edge_stroke, top_tap_at, left_tap_at, last_edge_on, blocked, edge_grab
    if gest is not None:
        st = gest["strip"]
        moved = abs(x - gest["sx"]) + abs(y - gest["sy"])
        dur = now - gest["t"]
        dbg_line(f"end_stroke strip={st} moved={moved} dur={dur:.3f} "
                 f"dt_top={now-top_tap_at:.3f} dt_left={now-left_tap_at:.3f} xy={x},{y}")
        if st == "top" and not gest["fired"] and max(moved,gest["maxd"]) < CFG["tap_slop"] and dur < .6:
            if top_tap_at and gest["t"] - top_tap_at < .38:
                tgt = EDGE_TARGET.read_text().strip() if EDGE_TARGET.exists() else "volume"
                tgt = "video" if tgt == "volume" else "volume"
                EDGE_TARGET.write_text(tgt)
                ctrl("T " + tgt)
                top_tap_at = 0.0
            else:
                top_tap_at = now
        elif st == "top":
            top_tap_at=0.0
        elif st == "right":
            act=right_tap(gest["sy"],gest["maxd"],dur,CFG)
            if act:ctrl("C "+act)
        gest = None
        edge_stroke = True
        clear_edge_active()
    emit_pt((x, y), 0, now)
    blocked = False
    edge_stroke = False
    edge_grab = False


def emit_pt(pt, out, now):
    # Pointer moves are coalesced per event batch: only the newest position is
    # sent, which cuts the IPC traffic and lets the cursor catch up faster.
    global stamp, emitted, pending_move
    if out == 1:
        if pending_move is not None and pending_move[0] == pt:
            return
        pending_move = (pt, now)
        return
    flush_move(now)
    if emitted is not None and out == emitted[0] and now - stamp <= .5:
        return
    dbg_line(f"emit out={out} pt={pt} gest={gest['strip'] if gest else '-'} blocked={blocked}")
    print(out, pt[0], pt[1], flush=True)
    stamp = now
    emitted = (out, pt[0], pt[1])


def flush_move(now):
    global stamp, emitted, pending_move
    if pending_move is None:
        return
    pt, when = pending_move
    pending_move = None
    dbg_line(f"emit out=1 pt={pt} gest={gest['strip'] if gest else '-'} blocked={blocked}")
    print(1, pt[0], pt[1], flush=True)
    stamp = when
    emitted = (1, pt[0], pt[1])


while True:
    now = time.monotonic()
    if now >= alive:
        if not streaming():
            break
        alive = now + 1.0
        if edge_enabled():
            try:os.utime(EDGE_FLAG,None)
            except OSError:pass
    flush_top_tap(now)
    edge_on = edge_enabled()
    if edge_on != last_edge_on:
        last_edge_on = edge_on
        tgt = EDGE_TARGET.read_text().strip() if EDGE_TARGET.exists() else "volume"
        ctrl("T " + (tgt if edge_on else "edge_off"))
        if not edge_on:
            clear_edge_active()
    if select.select([0],[],[],0)[0]:
        feedback=os.read(0,128)
        if not feedback:break
        try:glow.sendto(b"M"+feedback[-1:],b"\0ags-glow-10000")
        except OSError:pass
    if select.select([keys],[],[],0)[0]:
        raw=keys.recv(1024)
        if typing() and raw:print("K "+base64.b64encode(raw).decode(),flush=True)
    if typing():
        if touches or left_button:
            touches.clear();tpos.clear();tstart.clear()
            multi=gest=primary=None
            blocked=edge_stroke=edge_grab=left_button=False
            emit_pt((px,py),0,now)
        while x.XPending(d):x.XNextEvent(d,evp)
        select.select([fd,keys,0],[],[],.03)
        continue
    check_long_press(now)
    if x.XPending(d) == 0:
        select.select([fd,0], [], [], .05)
        if now - stamp > .5:
            out = 0 if (blocked or edge_stroke) else (1 if (touches or left_button) else 0)
            emit_pt((px, py), out, now)
        continue
    budget = 512
    while x.XPending(d) and budget > 0:
        budget -= 1
        now = time.monotonic()
        x.XNextEvent(d, evp)
        ck = c.cast(evp, c.POINTER(XGenericEventCookie)).contents
        et = -1
        det = -1
        rxy = None
        if ck.type == 35 and ck.extension == op.value and x.XGetEventData(d, evp):
            et = ck.evtype
            det = detail_of(ck)
            if et in (22, 23):
                rxy = raw_xy(ck)
            x.XFreeEventData(d, evp)
        if et > 0 and et not in (15, 16, 17, 22, 23, 24):
            dbg_line(f"other et={et} det={det}")
        if et in (22, 23):
            if det >= 0:
                was_empty = not touches
                touches.add(det)
                if was_empty:
                    primary = det
            if rxy:
                tp = to_screen(*rxy)
                if det >= 0:
                    tpos[det] = tp
                    tstart.setdefault(det, (tp[0], tp[1], now))
                    if det == primary:
                        px, py = tp
                dbg_line(f"touch et={et} det={det} raw={rxy[0]:.1f},{rxy[1]:.1f} -> {tp}")
            else:
                was_empty = False
            if multi is not None:
                update_multi(now)
            elif len(touches) >= 2 and not edge_grab:
                begin_multi(now)
            elif was_empty:
                begin_stroke(px, py, now)
            elif len(touches) < 2:
                move_stroke(px, py, now)
        elif et == 24:
            dbg_line(f"end et={et} det={det} touches_before={sorted(touches)}")
            s = tstart.pop(det, None)
            p = tpos.pop(det, None)
            if multi is not None and s and p:
                multi["mx"] = max(multi["mx"], abs(p[0] - s[0]) + abs(p[1] - s[1]))
            touches.discard(det)
            if primary == det and touches:
                primary = next(iter(touches))
            if multi is not None:
                if touches:
                    update_multi(now)
                else:
                    end_multi(now)
            else:
                if not touches and not left_button:
                    end_stroke(px, py, now)
        elif et in (15, 16):
            if det == 1:
                if et == 15 and not left_button:
                    left_button = True
                    if x.XQueryPointer(d, r, *qrefs):
                        px = max(0, min(SW - 1, qx.value))
                        py = max(0, min(SH - 1, qy.value))
                    begin_stroke(px, py, now)
                elif et == 16:
                    left_button = False
                    if x.XQueryPointer(d, r, *qrefs):
                        px = max(0, min(SW - 1, qx.value))
                        py = max(0, min(SH - 1, qy.value))
                    if not touches:
                        end_stroke(px, py, now)
        elif et == 17:
            if x.XQueryPointer(d, r, *qrefs):
                px = max(0, min(SW - 1, qx.value))
                py = max(0, min(SH - 1, qy.value))
            move_stroke(px, py, now)
    flush_move(now)

clear_edge_active()
"""
PAYLOAD="CFG="+repr(CFG)+"\n"+(HERE/"gesture_rules.py").read_text(encoding="utf-8-sig")+"\n"+SOURCE
from ags_ssh import ssh_base
SSH=ssh_base()
SSH[-1:-1]=["-o","ServerAliveInterval=2","-o","ServerAliveCountMax=2"]
SSH.append("python3 -u -c \"import base64,zlib;exec(zlib.decompress(base64.b64decode('"+base64.b64encode(zlib.compress(PAYLOAD.encode())).decode()+"')))\"")

# Tablet screen rect of the inner video area; mirrors the SOURCE constants and
# view_fast.c glViewport(64,40,1152,720).
IX0, IX1, IY0, IY1 = 64, 1216, 40, 760


def tablet_to_vdd(tx, ty):
    """Map a tablet screen coordinate into the 1280x800 VDD coordinate space."""
    x = int(max(0, min(1279, round((tx - IX0) * 1280 / (IX1 - IX0)))))
    y = int(max(0, min(799, round((ty - IY0) * 800 / (IY1 - IY0)))))
    return x, y


def fg_window():
    """Class name and title of the foreground window, for Task View detection."""
    u = wd.u
    try:
        u.GetForegroundWindow.restype = c.c_void_p
        u.GetClassNameW.argtypes = [c.c_void_p, c.c_wchar_p, c.c_int]
        u.GetWindowTextW.argtypes = [c.c_void_p, c.c_wchar_p, c.c_int]
    except Exception:
        pass
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return "", ""
    cls = c.create_unicode_buffer(256)
    title = c.create_unicode_buffer(256)
    try:
        u.GetClassNameW(c.c_void_p(hwnd), cls, 256)
        u.GetWindowTextW(c.c_void_p(hwnd), title, 256)
    except Exception:
        return "", ""
    return cls.value or "", title.value or ""


class Mouse(c.Structure):
    _fields_=[("dx",W.LONG),("dy",W.LONG),("data",W.DWORD),("flags",W.DWORD),
              ("time",W.DWORD),("extra",c.c_size_t)]

class Input(c.Structure):
    _fields_=[("kind",W.DWORD),("mouse",Mouse)]

def point(screen,rotation,x,y):
    left,top,w,h,hz=screen
    if not (0<=x<1280 and 0<=y<800 and 0<=rotation<4):
        raise ValueError("invalid touch")
    if (w,h)!=((800,1280) if rotation%2 else (1280,800)):
        raise ValueError("rotation changed")
    u,v=((x,y),(799-y,x),(1279-x,799-y),(y,1279-x))[rotation]
    return left+u,top+v

def inject(pos,flags,v=None):
    # Single-finger compatibility for desktop applications without touch support.
    u=wd.u
    x,y=pos
    if v is None:v=wd.vdd_screen()
    if not v[3] or v[2]&4:raise RuntimeError("副屏已断开")
    left,top,w,h,_=v[3]
    if not (left<=x<left+w and top<=y<top+h):raise RuntimeError("超出副屏")
    vx,vy,width,height=[u.GetSystemMetrics(i) for i in (76,77,78,79)]
    dx=int((x-vx+.5)*65536/width)
    dy=int((y-vy+.5)*65536/height)
    action={0x10006:2,0x20006:0,0x40000:4,0x48000:4}[flags]
    move=Input(0,Mouse(dx,dy,0,0xc001,0,0))
    items=[move,Input(0,Mouse(0,0,0,action,0,0))] if action else [move]
    events=(Input*len(items))(*items)
    if u.SendInput(len(items),events,c.sizeof(Input))!=len(items):
        raise RuntimeError("Windows 拒绝输入")

def send_input_ev(data,flags):
    ev=Input(0,Mouse(0,0,data,flags,0,0))
    if wd.u.SendInput(1,c.byref(ev),c.sizeof(Input))!=1:
        raise RuntimeError("手势注入失败")

def key_combo(*vks):
    u=wd.u
    for vk in vks:u.keybd_event(vk,0,1 if vk in (33,34) else 0,0)
    for vk in reversed(vks):u.keybd_event(vk,0,3 if vk in (33,34) else 2,0)

def visible_windows():
    rows=[]
    @c.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    def visit(hwnd,_):
        u=wd.u
        h=W.HWND(hwnd)
        if not u.IsWindowVisible(h) or u.IsIconic(h):return True
        rect=W.RECT()
        if not u.GetWindowRect(h,c.byref(rect)) or rect.right-rect.left<100 or rect.bottom-rect.top<80:return True
        cloaked=W.DWORD()
        c.windll.dwmapi.DwmGetWindowAttribute(h,14,c.byref(cloaked),4)
        if cloaked.value:return True
        buf=c.create_unicode_buffer(256)
        u.GetClassNameW(h,buf,256)
        name=buf.value.lower()
        u.GetWindowTextW(h,buf,256)
        if "multitasking" in name or buf.value.lower() in ("task view","任务视图"):
            rows.append("tasks")
        elif name not in ("progman","workerw","shell_traywnd","shell_secondarytraywnd","windows.ui.core.corewindow","applicationmanager_immersiveshellwindow") and not u.GetWindowLongW(h,-20)&0x80:
            rows.append("app")
        return True
    wd.u.EnumWindows(visit,0)
    return rows

def desktop_visible():
    return not visible_windows()

class Bridge:
    def __init__(self,forward_touch=False):
        self.cancel=threading.Event()
        self.forward_touch=forward_touch
        self.edge_target="volume"
        self.right_acc=self.bottom_acc=self.top_acc=0
        self.wheel_at=self.top_at=0.0
        self.status="正在连接触控…"
        self.last_error=""
        self._log_at=0.0
        self.tv_state=0
        self.tv_at=0.0
        self.last_fg=("", "")
        self.layout=None
        self.layout_at=0.0
        self.lat_sum=0.0
        self.lat_max=0.0
        self.lat_n=0
        self.lat_log_at=0.0
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def log_error(self,exc):
        self.last_error=repr(exc)
        now=time.monotonic()
        if now-self._log_at<2.0:
            return
        self._log_at=now
        try:
            p=pathlib.Path(__file__).resolve().parent/"runtime"/"touch.log"
            p.parent.mkdir(parents=True,exist_ok=True)
            if p.exists() and p.stat().st_size>131072:
                p.write_text("")
            with p.open("a",encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {type(exc).__name__}: {exc}\n")
        except Exception:
            pass

    def stop(self):
        self.cancel.set()
        if threading.current_thread() is not self.thread:
            self.thread.join(.4)

    def release(self,last,layout):
        if last is None:return
        try:
            if last is not None:
                inject(last,0x40000,layout[0] if layout else None)
                return
        except Exception:
            pass
        try:
            wd.u.mouse_event(4,0,0,0,0)
        except Exception:
            pass

    def handle_ctrl(self,parts):
        if parts[0]=="C":
            self.handle_cmd(parts)
            return
        if parts[0]=="E":
            # A strip was pressed: get the pointer onto the secondary screen
            # before any scrolling starts.
            if parts[1:2]==["right"]:self.right_acc=0
            if parts[1:2]==["top"]:self.top_acc=0
            self.ensure_cursor_in_vdd()
            return
        if parts[0]=="T":
            t=parts[1] if len(parts)>1 else ""
            if t=="edge_off":
                # An acknowledgement, not a second blocking SSH command.
                expired=getattr(self,"on_edge_lost",None)
                if expired:expired(self)
                self.status="已关闭 · 全屏鼠标"
            else:
                self.edge_target=t
                self.status="全屏鼠标 · " + ("音量" if t=="volume" else "视频进度")
            return
        if parts[0]!="G" or len(parts)<3:
            return
        kind=parts[1]
        if kind=="left":
            if parts[2]=="up":
                if desktop_visible():
                    key_combo(0x5B,0x44)
                    self.tv_state=0
                    return
                key_combo(0x5B,0x09)
                self.tv_state=1
                self.tv_at=time.monotonic()
            elif parts[2]=="down":
                self.show_desktop()
        elif kind=="right":
            self.right_acc+=float(parts[2])
            steps=int(self.right_acc/CFG['right_step'])
            self.right_acc-=steps*CFG['right_step']
            if steps and self.right_window():
                send_input_ev((-120*max(-5,min(5,steps)))&0xffffffff,0x0800)
        elif kind=="bottom":
            now=time.monotonic()
            attr=kind+"_acc"
            if now-self.wheel_at>0.25:
                setattr(self,attr,0)
            self.wheel_at=now
            delta=float(parts[2])
            acc=getattr(self,attr)+delta
            notches=max(-4,min(4,int(acc/40)))
            setattr(self,attr,acc-notches*40)
            if not notches:return
            send_input_ev((120*notches)&0xFFFFFFFF,0x1000)
        elif kind=="top":
            now=time.monotonic()
            if now-self.top_at>0.3:self.top_acc=0
            self.top_at=now
            self.top_acc+=int(parts[2])
            steps=max(-8,min(8,int(self.top_acc/CFG["top_step"])))
            self.top_acc-=steps*CFG["top_step"]
            if not steps:return
            if self.edge_target=="volume":
                vk=0xAF if steps>0 else 0xAE
            else:
                vk=0x27 if steps>0 else 0x25
            for _ in range(abs(steps)):key_combo(vk)

    def vdd_layout(self,max_age=2.0):
        # EnumDisplayDevices/EnumDisplaySettings are expensive; the wheel path
        # used to call them for every single wheel event.
        now=time.monotonic()
        if self.layout is not None and now-self.layout_at<max_age:
            return self.layout
        v=wd.vdd_screen()
        rot=wd.orientation(v[0])
        self.layout=(v,rot)
        self.layout_at=now
        return self.layout

    def ensure_cursor_in_vdd(self):
        # Move the pointer onto the secondary screen once, when the strip is
        # pressed, instead of yanking it in the middle of a scroll.
        try:
            v,rot=self.vdd_layout()
            if not v or not v[3] or (v[2]&4):
                return
            left,top,w,h,_=v[3]
            pt=W.POINT()
            wd.u.GetCursorPos(c.byref(pt))
            if not (left<=pt.x<left+w and top<=pt.y<top+h):
                wd.u.SetCursorPos(int(left+w*0.5),int(top+h*0.5))
        except Exception:
            pass

    def note_latency(self,dt):
        # Windows side processing time of one pipe batch, for the feel work.
        self.lat_sum+=dt
        self.lat_n+=1
        if dt>self.lat_max:
            self.lat_max=dt
        now=time.monotonic()
        if now-self.lat_log_at>5.0:
            self.lat_log_at=now
            if self.lat_n:
                self.log_note(f"latency avg={self.lat_sum/self.lat_n*1000:.2f}ms "
                              f"max={self.lat_max*1000:.2f}ms batches={self.lat_n}")
            self.lat_sum=0.0
            self.lat_max=0.0
            self.lat_n=0

    def log_note(self,msg):
        try:
            p=pathlib.Path(__file__).resolve().parent/"runtime"/"touch.log"
            p.parent.mkdir(parents=True,exist_ok=True)
            if p.exists() and p.stat().st_size>131072:
                p.write_text("")
            with p.open("a",encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        except Exception:
            pass

    def task_view_open(self):
        return "tasks" in visible_windows()

    def show_desktop(self):
        # Left strip swipe down: the first swipe closes Task View and returns to
        # the previous window, only the next swipe shows the desktop.
        now=time.monotonic()
        opened=self.task_view_open()
        self.log_note(f"show_desktop tv_state={self.tv_state} fg={self.last_fg[0]!r} "
                      f"title={self.last_fg[1]!r} open={opened}")
        if opened or (self.tv_state==1 and now-self.tv_at<10):
            key_combo(0x1B)
            self.tv_state=2
            self.tv_at=now
            return
        key_combo(0x5B,0x44)
        self.tv_state=0

    def right_window(self):
        u=wd.u
        v,_=self.vdd_layout()
        if not v[3] or v[2]&4 or v[1]!='Virtual Display Driver':return None
        x,y,w,h,_=v[3]
        pt=W.POINT()
        if not u.GetCursorPos(c.byref(pt)):return None
        if not (x<=pt.x<x+w and y<=pt.y<y+h):return None
        u.WindowFromPoint.restype=u.GetAncestor.restype=W.HWND
        child=u.WindowFromPoint(pt)
        return u.GetAncestor(W.HWND(child),2) if child else None

    def handle_cmd(self,parts):
        cmd=parts[1] if len(parts)>1 else ""
        try:
            if cmd in ("pageup","pagedown"):
                target=focused() or self.right_window()
                if not target:return
                if wd.u.GetForegroundWindow()!=target:
                    wd.u.SetForegroundWindow(W.HWND(target))
                if focused()!=target or wd.u.GetForegroundWindow()!=target:
                    self.log_note("page skipped: focus outside target")
                    return
                key_combo(0x21 if cmd=="pageup" else 0x22)
            elif cmd=="playpause":
                if self.edge_target=="video":key_combo(0xB3)
            elif cmd=="mute":
                key_combo(0xAD)
            elif cmd=="zoom" and len(parts)>=5:
                self.zoom(int(parts[2]),int(parts[3]),int(parts[4]))
            else:
                self.log_note(f"unknown cmd {parts}")
        except Exception as exc:
            self.log_error(exc)

    def zoom(self,steps,tx=0,ty=0):
        if not steps:
            return
        v=wd.vdd_screen()
        if not v or not v[3] or (v[2]&4):
            return
        rot=wd.orientation(v[0])
        x,y=tablet_to_vdd(tx,ty)
        pos=point(v[3],rot,x,y)
        inject(pos,0x20006,v)
        u=wd.u
        u.keybd_event(0x11,0,0,0)
        try:
            send_input_ev((120*steps)&0xFFFFFFFF,0x0800)
        finally:
            u.keybd_event(0x11,0,2,0)
        self.log_note(f"zoom steps={steps} tablet=({tx},{ty})")

    def pointer(self,parts,state):
        # Handle one pointer line ("1 x y" move, "0 x y" release).
        down,x,y=map(int,parts)
        last=state["last"]
        layout=state["layout"]
        try:
            if not down:
                if last is not None:self.release(last,layout)
                state["last"]=None
                state["armed"]=True
                state["layout"]=None
                if not self.cancel.is_set() and self.forward_touch and self.status!="触控暂不可用 · 松开重触":
                    self.status="已开启 · 单指触控"
                return
            if not state["armed"]:return
            lay=self.vdd_layout()
            v,rot=lay
            if not v[3] or v[2]&4:raise RuntimeError("副屏不可用")
            if last is not None and layout is not None and layout!=lay:raise RuntimeError("方向已变")
            state["layout"]=lay
            x=max(0,min(1279,x))
            y=max(0,min(799,y))
            pos=point(v[3],rot,x,y)
            if pos!=last:
                inject(pos,0x10006 if last is None else 0x20006,v)
                state["last"]=pos
            self.status="已开启 · 单指触控"
        except (ValueError,RuntimeError,OSError) as exc:
            self.log_error(exc)
            self.release(state["last"],state["layout"])
            state["last"]=None
            state["armed"]=False
            state["layout"]=None
            self.invalidate_layout()
            self.status="触控暂不可用 · 松开重触"

    def invalidate_layout(self):
        self.layout=None
        self.layout_at=0.0

    def session(self):
        proc=None
        state={"last":None,"armed":False,"layout":None}
        buf=""
        pending=None
        try:
            proc=sp.Popen(SSH,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
            from ags_audio import muted
            audio_stop=threading.Event()
            def audio_feedback():
                previous=None
                heartbeat=0
                while not audio_stop.is_set() and not self.cancel.is_set():
                    value=muted()
                    now=time.monotonic()
                    if value!=previous or now>=heartbeat:
                        try:
                            proc.stdin.write(b"1" if value else b"0")
                            proc.stdin.flush()
                        except (OSError,ValueError):return
                        previous=value
                        heartbeat=now+1
                    audio_stop.wait(.10)
            threading.Thread(target=audio_feedback,daemon=True).start()
            fd=proc.stdout.fileno()
            while not self.cancel.is_set():
                if not c.windll.kernel32.PeekNamedPipe(
                    c.c_void_p(msvcrt.get_osfhandle(fd)),
                    None,0,None,c.byref(available:=W.DWORD()),None):
                    raise RuntimeError("连接中断")
                if not available.value:
                    if proc.poll() is not None:raise RuntimeError("连接中断")
                    self.cancel.wait(.001)
                    continue
                # Read everything that is already buffered in one go; the
                # pointer moves of a batch are coalesced so only the newest
                # position reaches SendInput.
                chunk=os.read(fd,available.value)
                if not chunk:raise RuntimeError("连接中断")
                buf+=chunk.decode("utf-8","replace")
                rows=buf.split("\n")
                buf=rows.pop()
                started=time.monotonic()
                for row in rows:
                    if self.cancel.is_set():break
                    parts=row.split()
                    if not parts:continue
                    if parts[0]=="K":
                        if self.forward_touch and len(parts)==2 and not self.cancel.is_set():
                            try:
                                from ags_text import input_packet
                                self.status="已发送到副屏" if input_packet(base64.b64decode(parts[1],validate=True).decode()) else "请先聚焦副屏输入框"
                            except Exception:self.status="输入未发送"
                        continue
                    if parts[0] in ("G","T","C","E"):
                        if pending is not None:
                            self.pointer(("1",str(pending[0]),str(pending[1])),state)
                            pending=None
                        self.handle_ctrl(parts)
                        continue
                    if len(parts)!=3:continue
                    if not self.forward_touch:continue
                    if parts[0]=="1":
                        pending=(int(parts[1]),int(parts[2]))
                        continue
                    if pending is not None:
                        self.pointer(("1",str(pending[0]),str(pending[1])),state)
                        pending=None
                    self.pointer(parts,state)
                if pending is not None:
                    self.pointer(("1",str(pending[0]),str(pending[1])),state)
                    pending=None
                self.note_latency(time.monotonic()-started)
        finally:
            if proc:audio_stop.set()
            self.release(state["last"],state["layout"])
            if proc and proc.poll() is None:
                proc.terminate()
                try:proc.wait(1)
                except Exception:pass

    def run(self):
        wd.u.SetThreadDpiAwarenessContext(-4)
        c.windll.winmm.timeBeginPeriod(1)
        try:
            while not self.cancel.is_set():
                try:
                    self.session()
                except Exception as exc:
                    self.log_error(exc)
                    self.status=f"触控连接中断 · {type(exc).__name__}: {str(exc)[:48]}"
                if self.cancel.is_set():break
                if not self.status.startswith("触控连接中断"):
                    self.status="触控连接中断 · 重连中"
                self.cancel.wait(1.0)
        finally:
            c.windll.winmm.timeEndPeriod(1)
