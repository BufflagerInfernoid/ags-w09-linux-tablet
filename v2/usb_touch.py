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
import ctypes as c, time, pathlib
x=c.CDLL("libX11.so.6")
x.XOpenDisplay.restype=c.c_void_p
d=c.c_void_p(x.XOpenDisplay(b":0"))
if not d: raise SystemExit(1)
r=x.XDefaultRootWindow(d)
a,b=c.c_ulong(),c.c_ulong()
px,py,wx,wy,mask=[c.c_int() for _ in range(5)]
def streaming():
    for p in pathlib.Path('/proc').glob('[0-9]*/comm'):
        try:
            if p.read_bytes().strip() in (b'view',b'view_fast',b'view_sync'): return True
        except OSError: pass
    return False
blocked=False
flag=pathlib.Path("/run/user/10000/ags-panel")
last=None
alive=0
while True:
    if time.monotonic() >= alive:
        if not streaming():break
        alive=time.monotonic()+.4
    if not x.XQueryPointer(d,r,*[c.byref(i) for i in (a,b,px,py,wx,wy,mask)]): break
    down=int(bool(mask.value&256))
    if not down:blocked=False
    elif not last and not blocked:
        try: blocked=flag.read_text().strip()=="1"
        except OSError: blocked=False
        blocked=blocked or (px.value>=1210 and 80<=py.value<=145)
    if blocked:down=0
    if down or last!=down or time.monotonic()-stamp>.5:
        print(down,px.value,py.value,flush=True)
        stamp=time.monotonic()
    last=down
    time.sleep(.012)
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
