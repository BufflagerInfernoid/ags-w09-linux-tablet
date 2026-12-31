"""Capture only the tablet's top gesture strip, never the Windows desktop."""
from ags_release import api,remote
import base64,time
from pathlib import Path
assert api()["state"]=="running" and not api()["edge_mode"]
try:
    assert api('edge-mode/on')['ok']
    time.sleep(3)
    data=remote("""import gi,os,base64,time,socket
from pathlib import Path
os.environ['DISPLAY']=':0'
gi.require_version('Gdk','3.0')
from gi.repository import Gdk
assert Path('/run/user/10000/ags-edge-mode').read_text()=='1'
assert Path('/run/user/10000/ags-edge-hidden').read_text().strip()
s=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
for x in (530,740):
 s.sendto(('top %d 20'%x).encode(),chr(0)+'ags-glow-10000')
 time.sleep(.1)
 im=Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(),460,0,360,40)
 ok,png=im.save_to_bufferv('png',[],[])
 print(base64.b64encode(png).decode())
s.sendto(b'- 0 0',chr(0)+'ags-glow-10000')
""")
    for i,line in enumerate(data.splitlines()):Path('runtime',f'strip-{i}.png').write_bytes(base64.b64decode(line))
finally:api('edge-mode/off')
