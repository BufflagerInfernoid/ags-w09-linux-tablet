"""Session-only, single-contact Windows touch + edge gestures for the MTT display."""
import base64
import ctypes as c
from ctypes import wintypes as W
import pathlib
import subprocess as sp
import threading
import msvcrt
import time
import urllib.request
import win32_display as wd

# Raw XI2 events still reach the root selection under fullscreen SDL view_sync;
# non-raw Motion/Button events are swallowed by view_sync. From XI2.h:
# 18/19/20 are non-raw XI_Touch*, 22/23/24 are XI_RawTouchBegin/Update/End.
# RawTouch valuators are screen-aligned 0..65535 (no extra CTM rotation).
SOURCE = r"""
import ctypes as c, time, pathlib, select, subprocess as sp, re, os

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


def dbg_line(msg):
    try:
        DBG.parent.mkdir(parents=True, exist_ok=True)
        if DBG.exists() and DBG.stat().st_size > 65536:
            DBG.write_text("")
        with DBG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except OSError:
        pass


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
# Inner 1152x720 video rect matches view_fast.c glViewport(64,40,1152,720).
IX0, IX1, IY0, IY1 = 64, 1216, 40, 760
blocked = False
touches = set()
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


def ctrl(line):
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


def edge_active():
    if not EDGE_FLAG.exists():
        return False
    try:
        if FLAG.read_text().strip() == "1":
            return False
    except OSError:
        pass
    return not LOCAL_FLAG.exists()


def begin_stroke(x, y, now):
    global gest, edge_stroke, blocked
    if edge_active() and edge_strip(x, y) != "center":
        st = edge_strip(x, y)
        gest = {"strip": st, "sx": x, "sy": y, "lx": x, "ly": y,
                "t": now, "acc": 0, "emit_t": now, "fired": False}
        edge_stroke = True
        blocked = False
        dbg_line(f"gesture start strip={st} at {x},{y}")
        return
    edge_stroke = False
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
    if st == "left":
        if not gest["fired"]:
            if gest["sy"] - y > 60:
                ctrl("G left up")
                gest["fired"] = True
            elif y - gest["sy"] > 60:
                ctrl("G left down")
                gest["fired"] = True
    else:
        gest["acc"] += dy if st == "right" else dx
        if now - gest["emit_t"] >= .035 or abs(gest["acc"]) >= 24:
            if gest["acc"]:
                ctrl(f"G {st} {gest['acc']}")
            gest["acc"] = 0
            gest["emit_t"] = now


def end_stroke(x, y, now):
    global gest, edge_stroke, top_tap_at, left_tap_at, last_edge_on, blocked
    if gest is not None:
        st = gest["strip"]
        moved = abs(x - gest["sx"]) + abs(y - gest["sy"])
        dbg_line(f"end_stroke strip={st} moved={moved} dur={now-gest['t']:.3f} "
                 f"dt_top={now-top_tap_at:.3f} dt_left={now-left_tap_at:.3f} xy={x},{y}")
        if st == "top" and moved < 28 and now - gest["t"] < .6:
            if now - top_tap_at < .6:
                tgt = EDGE_TARGET.read_text().strip() if EDGE_TARGET.exists() else "volume"
                tgt = "video" if tgt == "volume" else "volume"
                EDGE_TARGET.write_text(tgt)
                ctrl("T " + tgt)
                top_tap_at = 0.0
            else:
                top_tap_at = now
        gest = None
        edge_stroke = True
    emit_pt((x, y), 0, now)
    blocked = False
    edge_stroke = False


def emit_pt(pt, out, now):
    global stamp, emitted
    if emitted is not None and out == emitted[0] and (out != 1 or pt == (emitted[1], emitted[2])) and now - stamp <= .5:
        return
    dbg_line(f"emit out={out} pt={pt} gest={gest['strip'] if gest else '-'} blocked={blocked}")
    print(out, pt[0], pt[1], flush=True)
    stamp = now
    emitted = (out, pt[0], pt[1])


while True:
    now = time.monotonic()
    if now >= alive:
        if not streaming():
            break
        alive = now + 1.0
    edge_on = EDGE_FLAG.exists()
    if edge_on != last_edge_on:
        last_edge_on = edge_on
        tgt = EDGE_TARGET.read_text().strip() if EDGE_TARGET.exists() else "volume"
        ctrl("T " + (tgt if edge_on else "edge_off"))
    if x.XPending(d) == 0:
        select.select([fd], [], [], .05)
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
            if rxy:
                px, py = to_screen(*rxy)
                dbg_line(f"touch et={et} det={det} raw={rxy[0]:.1f},{rxy[1]:.1f} -> {px},{py}")
            else:
                was_empty = False
            if was_empty:
                begin_stroke(px, py, now)
            else:
                move_stroke(px, py, now)
        elif et == 24:
            dbg_line(f"end et={et} det={det} touches_before={sorted(touches)}")
            touches.discard(det)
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
"""
from ags_ssh import ssh_base
SSH=ssh_base()
SSH[-1:-1]=["-o","ServerAliveInterval=2","-o","ServerAliveCountMax=2"]
SSH.append("python3 -u -c \"import base64;exec(base64.b64decode('"+base64.b64encode(SOURCE.encode()).decode()+"'))\"")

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
    for vk in vks:u.keybd_event(vk,0,0,0)
    for vk in reversed(vks):u.keybd_event(vk,0,2,0)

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
        if parts[0]=="T":
            t=parts[1] if len(parts)>1 else ""
            if t=="edge_off":
                try:
                    req=urllib.request.Request("http://127.0.0.1:8000/edge-mode/off",data=b"",method="POST")
                    urllib.request.urlopen(req,timeout=1.5).read()
                except Exception:
                    pass
                self.status="已关闭 · 全屏鼠标"
            else:
                self.edge_target=t
                self.status="全屏鼠标 · " + ("音量" if t=="volume" else "视频进度")
            return
        if parts[0]!="G" or len(parts)<3:
            return
        kind=parts[1]
        if kind=="left":
            if parts[2]=="up":key_combo(0x5B,0x09)
            elif parts[2]=="down":key_combo(0x5B,0x44)
        elif kind in ("right","bottom"):
            now=time.monotonic()
            attr=kind+"_acc"
            if now-self.wheel_at>0.25:
                setattr(self,attr,0)
            self.wheel_at=now
            delta=int(parts[2])
            # Windows wheel goes to window under cursor: place cursor on VDD if
            # it currently sits outside the secondary screen (e.g. main screen).
            try:
                v=wd.vdd_screen()
                if v and v[3] and not (v[2]&4):
                    left,top,w,h,_=v[3]
                    pt=W.POINT()
                    wd.u.GetCursorPos(c.byref(pt))
                    if not (left<=pt.x<left+w and top<=pt.y<top+h):
                        wd.u.SetCursorPos(int(left+w*0.5),int(top+h*0.5))
            except Exception:
                pass
            acc=getattr(self,attr)+delta
            notches=max(-4,min(4,int(acc/40)))
            setattr(self,attr,acc-notches*40)
            if not notches:return
            if kind=="right":
                data=(-120*notches)&0xFFFFFFFF;flags=0x0800
            else:
                data=(120*notches)&0xFFFFFFFF;flags=0x1000
            send_input_ev(data,flags)
        elif kind=="top":
            now=time.monotonic()
            if now-self.top_at>0.3:self.top_acc=0
            self.top_at=now
            self.top_acc+=int(parts[2])
            steps=max(-8,min(8,int(self.top_acc/18)))
            self.top_acc-=steps*18
            if not steps:return
            if self.edge_target=="volume":
                vk=0xAF if steps>0 else 0xAE
            else:
                vk=0x27 if steps>0 else 0x25
            for _ in range(abs(steps)):key_combo(vk)

    def session(self):
        proc=None
        last=None
        layout=None
        armed=False
        layout_at=0.0
        try:
            proc=sp.Popen(SSH,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
            while not self.cancel.is_set():
                if not c.windll.kernel32.PeekNamedPipe(
                    c.c_void_p(msvcrt.get_osfhandle(proc.stdout.fileno())),
                    None,0,None,c.byref(available:=W.DWORD()),None):
                    raise RuntimeError("连接中断")
                if not available.value:
                    if proc.poll() is not None:raise RuntimeError("连接中断")
                    self.cancel.wait(.002)
                    continue
                line=proc.stdout.readline()
                if not line:raise RuntimeError("连接中断")
                if self.cancel.is_set():break
                parts=line.decode("utf-8","replace").split()
                if not parts:continue
                if parts[0] in ("G","T"):
                    self.handle_ctrl(parts)
                    continue
                if len(parts)!=3:continue
                if not self.forward_touch:continue
                down,x,y=map(int,parts)
                try:
                    if not down:
                        if last is not None:self.release(last,layout)
                        last=None
                        armed=True
                        layout=None
                        if not self.cancel.is_set() and self.forward_touch and self.status!="触控暂不可用 · 松开重触":
                            self.status="已开启 · 单指触控"
                        continue
                    if not armed:continue
                    now=time.monotonic()
                    if layout is None or now-layout_at>0.25:
                        v=wd.vdd_screen()
                        if not v[3] or v[2]&4:raise RuntimeError("副屏不可用")
                        rot=wd.orientation(v[0])
                        if last is not None and layout is not None and layout!=(v,rot):raise RuntimeError("方向已变")
                        layout=(v,rot)
                        layout_at=now
                    v,rot=layout
                    x=max(0,min(1279,x))
                    y=max(0,min(799,y))
                    pos=point(v[3],rot,x,y)
                    if pos!=last:
                        inject(pos,0x10006 if last is None else 0x20006,v)
                        last=pos
                    self.status="已开启 · 单指触控"
                except (ValueError,RuntimeError,OSError) as exc:
                    self.log_error(exc)
                    self.release(last,layout)
                    last=None
                    armed=False
                    layout=None
                    self.status="触控暂不可用 · 松开重触"
        finally:
            self.release(last,layout)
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
