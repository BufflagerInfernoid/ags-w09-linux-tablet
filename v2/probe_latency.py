import usb_display_engine as e,win32_display as w,subprocess as sp,time,tkinter as tk,base64,statistics,sys,threading
code="""
import ctypes as c,sys
l=c.CDLL('libX11.so.6')
p=c.c_void_p
l.XOpenDisplay.restype=l.XGetImage.restype=p
d=p(l.XOpenDisplay(b':0'))
r=l.XDefaultRootWindow(d)
for line in sys.stdin:
 im=p(l.XGetImage(d,r,384,400,512,1,-1,2))
 print(sum((int((l.XGetPixel(im,i*32+16,0)&255)>127)<<i) for i in range(16)),flush=True)
 l.XDestroyImage(im)
"""
ssh=["wsl.exe","-d","Ubuntu-24.04","-u","builder","--","ssh","-o","BatchMode=yes","-o","ConnectTimeout=4","-o","StrictHostKeyChecking=yes","-o","UserKnownHostsFile=/home/builder/.ssh/known_hosts_usb","-i","/home/builder/.ssh/id_ed25519","user@172.16.42.1"]
q=sp.Popen(ssh+["python3 -u -c \"import base64;exec(base64.b64decode('"+base64.b64encode(code.encode()).decode()+"'))\""],stdin=sp.PIPE,stdout=sp.PIPE)
def read():
 q.stdin.write(b'x\n');q.stdin.flush();return int(q.stdout.readline())
read()
snap=w.snapshot()
v=w.vdd_screen()
x,y,width,height,hz=v[3]
assert (width,height,hz)==(1280,800,60) and not v[2]&4
root=tk.Tk();root.overrideredirect(True);root.geometry('640x180+0+0');root.attributes('-topmost',True)
cv=tk.Canvas(root,width=640,height=180,bg='#183450',highlightthickness=0);cv.pack()
bits=[cv.create_rectangle(64+i*32,40,96+i*32,140,outline='') for i in range(16)]
root.update()
def move(x,y):
 root.geometry(f'640x180+{x+320}+{y+310}')
 root.update()
 print('probe position',root.winfo_rootx(),root.winfo_rooty(),flush=True)
move(x,y)
samples=[];times={};stop=False
def sample():
 while not stop:
  t=time.monotonic();n=read();end=time.monotonic()
  if n in times:samples.append((round(t-start,2),round(1000*((t+end)/2-times[n])),round(1000*(end-t))))
  time.sleep(.12)
proc=None
try:
 if 'move' in sys.argv:
  e.STOP_FILE=e.RUNTIME/'probe-only.stop'
  th=threading.Thread(target=e.run,args=(19,));th.start()
 else:
  proc,box,args=e.start_encoder(e.find_ffmpeg(),w.dxgi_index_for(v[0])['output'])
 start=time.monotonic();j=0
 reader=threading.Thread(target=sample,daemon=True);reader.start()
 for n in range(1001,5000):
  dt=time.monotonic()-start
  if dt>(60 if 'long' in sys.argv else 18):break
  if 'move' in sys.argv and j<2 and dt>6*(1+j):
   pos=[(-1280,0),(x,y)][j];j+=1
   print('moving',w.configure_vdd(v[0],(*pos,1280,800,60)),flush=True);move(*pos)
  for i,obj in enumerate(bits):cv.itemconfigure(obj,fill='white' if n>>i&1 else 'black')
  times[n]=time.monotonic();root.update();time.sleep(.016)
 stop=True;reader.join(2)
 for k in range(0,60 if 'long' in sys.argv else 18,6):
  a=[s for s in samples if k<=s[0]<k+6 and s[2]<50]
  if a:print(k,len(a),statistics.median(s[1] for s in a),sorted(s[1] for s in a)[int(.95*len(a))],a[-1])
 print('samples',len(samples),flush=True)
finally:
 stop=True
 if proc:e.stop_encoder(proc)
 else:e.INTERRUPTED=True;th.join(12)
 root.destroy();q.stdin.close();q.wait(5)
 if w.vdd_screen()!=v:w.restore_snapshot(snap)
 print(w.screens())
