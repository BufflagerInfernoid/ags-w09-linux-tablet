"""Session-only, single-contact Windows touch for the MTT display."""
import base64
import ctypes as c
from ctypes import wintypes as W
import subprocess as sp
import threading
import msvcrt
import win32_display as wd

# Read the X11 pointer after the cyttsp5 coordinate transformation.
SOURCE = """
import ctypes as c, time, pathlib, select

x = c.CDLL("libX11.so.6")
xi = c.CDLL("libXi.so.6")

x.XOpenDisplay.restype = c.c_void_p
x.XOpenDisplay.argtypes = [c.c_char_p]
x.XDefaultRootWindow.restype = c.c_ulong
x.XDefaultRootWindow.argtypes = [c.c_void_p]
x.XConnectionNumber.argtypes = [c.c_void_p]
x.XPending.argtypes = [c.c_void_p]
x.XNextEvent.argtypes = [c.c_void_p, c.c_void_p]
xi.XQueryExtension.argtypes = [c.c_void_p, c.c_char_p, c.POINTER(c.c_int), c.POINTER(c.c_int), c.POINTER(c.c_int)]
xi.XIQueryVersion.argtypes = [c.c_void_p, c.POINTER(c.c_int), c.POINTER(c.c_int)]
xi.XISelectEvents.argtypes = [c.c_void_p, c.c_ulong, c.c_void_p, c.c_int]
xi.XGetEventData.argtypes = [c.c_void_p, c.c_void_p]
xi.XGetEventData.restype = c.c_int
xi.XFreeEventData.argtypes = [c.c_void_p, c.c_void_p]


class XIEventMask(c.Structure):
    _fields_ = [("deviceid", c.c_int), ("mask_len", c.c_int), ("mask", c.POINTER(c.c_ubyte))]


class XGenericEventCookie(c.Structure):
    _fields_ = [("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
                ("extension", c.c_int), ("evtype", c.c_int), ("cookie", c.c_uint), ("data", c.c_void_p)]


class XIDeviceEvent(c.Structure):
    _fields_ = [
        ("type", c.c_int), ("serial", c.c_ulong), ("send_event", c.c_int), ("display", c.c_void_p),
        ("extension", c.c_int), ("evtype", c.c_int), ("time", c.c_ulong),
        ("deviceid", c.c_int), ("sourceid", c.c_int), ("detail", c.c_int),
        ("root", c.c_ulong), ("event", c.c_ulong), ("child", c.c_ulong),
        ("root_x", c.c_double), ("root_y", c.c_double), ("event_x", c.c_double), ("event_y", c.c_double),
        ("flags", c.c_int), ("mods", c.c_int), ("group", c.c_int), ("buttons_len", c.c_uint),
    ]


d = c.c_void_p(x.XOpenDisplay(b":0"))
if not d:
    raise SystemExit(1)
r = x.XDefaultRootWindow(d)

op = c.c_int(); ev = c.c_int(); er = c.c_int()
if not xi.XQueryExtension(d, b"XInputExtension", c.byref(op), c.byref(ev), c.byref(er)):
    raise SystemExit(1)
major = c.c_int(2); minor = c.c_int(0)
if xi.XIQueryVersion(d, c.byref(major), c.byref(minor)) != 0:
    raise SystemExit(1)

XI_ButtonPress, XI_ButtonRelease, XI_Motion = 4, 5, 6
mask = (c.c_ubyte * 4)()
for t in (XI_ButtonPress, XI_ButtonRelease, XI_Motion):
    mask[t >> 3] |= (1 << (t & 7))
em = XIEventMask(0, 4, c.cast(mask, c.POINTER(c.c_ubyte)))  # XIAllDevices
xi.XISelectEvents(d, r, c.byref(em), 1)

evbuf = (c.c_long * 24)()
evp = c.cast(evbuf, c.c_void_p)
fd = x.XConnectionNumber(d)


def streaming():
    for p in pathlib.Path('/proc').glob('[0-9]*/comm'):
        try:
            if p.read_bytes().strip() in (b'view', b'view_fast', b'view_sync'):
                return True
        except OSError:
            pass
    return False


blocked = False
flag = pathlib.Path("/run/user/10000/ags-panel")
last = None
down = 0
px = py = 0
stamp = 0.0
alive = 0.0
while True:
    if time.monotonic() >= alive:
        if not streaming():
            break
        alive = time.monotonic() + .4
    changed = False
    if not x.XPending(d):
        select.select([fd], [], [], .1)
    if x.XPending(d):
        x.XNextEvent(d, evp)
        ck = c.cast(evp, c.POINTER(XGenericEventCookie)).contents
        if ck.type == 35 and ck.extension == op.value and xi.XGetEventData(d, c.byref(ck)):
            de = c.cast(ck.data, c.POINTER(XIDeviceEvent)).contents
            t = de.evtype
            if t == XI_ButtonPress and de.detail == 1:
                down = 1
                px = int(round(de.root_x)); py = int(round(de.root_y))
                changed = True
            elif t == XI_ButtonRelease and de.detail == 1:
                down = 0
                px = int(round(de.root_x)); py = int(round(de.root_y))
                changed = True
            elif t == XI_Motion and down:
                nx = int(round(de.root_x)); ny = int(round(de.root_y))
                if (nx, ny) != (px, py):
                    px, py = nx, ny
                    changed = True
            xi.XFreeEventData(d, c.byref(ck))
    if not down:
        blocked = False
    elif not last and not blocked:
        try:
            blocked = flag.read_text().strip() == "1"
        except OSError:
            blocked = False
        blocked = blocked or (px >= 1210 and 80 <= py <= 145)
    out = 0 if blocked else down
    if changed or last != out or time.monotonic() - stamp > .5:
        print(out, px, py, flush=True)
        stamp = time.monotonic()
    last = out
"""
SSH=["wsl.exe","-d","Ubuntu-24.04","-u","builder","--","ssh","-o","BatchMode=yes","-o","ConnectTimeout=4","-o","StrictHostKeyChecking=yes","-o","UserKnownHostsFile=/home/builder/.ssh/known_hosts_usb","-i","/home/builder/.ssh/id_ed25519","user@172.16.42.1"]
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

def inject(pos,flags):
    # Single-finger compatibility for desktop applications without touch support.
    u=wd.u
    x,y=pos
    v=wd.vdd_screen()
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

class Bridge:
    def __init__(self):
        self.cancel=threading.Event()
        self.status="正在连接触控…"
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def stop(self):
        self.cancel.set()
        self.thread.join(.4)

    def run(self):
        wd.u.SetThreadDpiAwarenessContext(-4)
        last=None
        proc=None
        try:
            proc=sp.Popen(SSH,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
            armed=False
            layout=None
            while not self.cancel.is_set():
                if not c.windll.kernel32.PeekNamedPipe(
                    c.c_void_p(msvcrt.get_osfhandle(proc.stdout.fileno())),
                    None,0,None,c.byref(available:=W.DWORD()),None):
                    raise RuntimeError("连接中断")
                if not available.value:
                    if proc.poll() is not None:raise RuntimeError("连接中断")
                    self.cancel.wait(.005)
                    continue
                down,x,y=map(int,proc.stdout.readline().split())
                if self.cancel.is_set():break
                self.status="已开启 · 单指触控"
                if not down:
                    if last is not None:inject(last,0x40000)
                    last=None
                    armed=True
                    continue
                if not armed:continue
                v=wd.vdd_screen()
                if not v[3] or v[2]&4:raise RuntimeError("副屏不可用")
                rot=wd.orientation(v[0])
                if last is not None and layout!=(v,rot):raise RuntimeError("方向已变")
                layout=(v,rot)
                pos=point(v[3],rot,x,y)
                if pos!=last:
                    inject(pos,0x10006 if last is None else 0x20006)
                    last=pos
        except Exception as exc:
            self.status="触控已关闭 · "+str(exc)
        finally:
            if last is not None:
                try:inject(last,0x48000)
                except (RuntimeError,OSError):wd.u.mouse_event(4,0,0,0,0)
            if proc and proc.poll() is None:proc.terminate()
