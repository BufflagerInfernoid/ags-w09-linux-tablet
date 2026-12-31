"""USB keyboard. Windows owns the SSH session, tablet renders only on explicit launch."""
import sys,os,json,time,subprocess as sp
from pathlib import Path

mods={'Ctrl':17,'Alt':18,'Shift':16,'Win':91}
vk={'Esc':27,'Tab':9,'Space':32,'Enter':13,'Back':8,'Del':46,'Home':36,'End':35,
    'Left':37,'Right':39,'Up':38,'Down':40,'PgUp':33,'PgDn':34,'IME':16,
    'Prev':177,'Play':179,'Next':176,'Mute':173,'Vol-':174,'Vol+':175,
    **{'F'+str(i):111+i for i in range(1,13)}}
vk.update({ch:ord(ch.upper()) for ch in 'abcdefghijklmnopqrstuvwxyz0123456789'})
vk.update(dict(zip("-=[]\\;',./"+chr(96),[189,187,219,221,220,186,222,188,190,191,192])))
def inject(packet):
    import ctypes as c
    from ags_text import Event,Data,Key
    u=c.windll.user32
    u.GetForegroundWindow.restype=c.c_void_p
    h=u.GetForegroundWindow()
    if not h or any(u.GetAsyncKeyState(k)&32768 for k in (16,17,18,91,92)):return False
    key,held=packet
    if not isinstance(held,list) or len(held)>4 or len(set(held))!=len(held):return False
    codes=[mods[m] for m in held]+[vk[key]]
    events=[]
    for up in (0,2):
        for code in (reversed(codes) if up else codes):
            ext=int(33<=code<=40 or code in (46,91) or 173<=code<=179)
            events.append(Event(1,Data(key=Key(code,u.MapVirtualKeyW(code,0),up|ext,0,0))))
    n=len(events)
    return u.GetForegroundWindow()==h and u.SendInput(n,(Event*n)(*events),c.sizeof(Event))==n

def host(agent):
    from ags_ssh import ssh_base
    import threading
    with agent.lock:
        if agent.state!='idle' or agent.want or agent.cleanup or getattr(agent,'keyboard',None):return False
        args=ssh_base()
        args[-1:-1]=['-o','ServerAliveInterval=2','-o','ServerAliveCountMax=2']
        proc=sp.Popen(args+['python3 -u ~/venus60/v2/pc_keyboard.py relay'],stdin=sp.PIPE,
            stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
        agent.keyboard=proc
    def run():
        try:
            for line in proc.stdout:
                if len(line)>256:break
                stamp,packet=json.loads(line)
                now=time.monotonic()
                if packet is not None and 0<=now-stamp<.85:
                    with agent.lock:
                        if agent.keyboard is not proc or agent.state!='idle':break
                        inject(packet)
                if packet is None:
                    proc.stdin.write(('%f\n'%now).encode())
                    proc.stdin.flush()
        except (ValueError,KeyError,TypeError,OSError):pass
        finally:
            if proc.poll() is None:proc.terminate()
            with agent.lock:
                if agent.keyboard is proc:agent.keyboard=None
    threading.Thread(target=run,daemon=True).start()
    return True

address=chr(0)+'ags-fullkeys-10000'
def relay():
    import socket,select
    with socket.socket(socket.AF_UNIX) as sock:
        sock.connect(address)
        while True:
            ready=select.select([sock,0],[],[],3)[0]
            if not ready:return
            for src in ready:
                data=sock.recv(4096) if src==sock else os.read(0,4096)
                if not data:return
                if src==sock:sys.stdout.buffer.write(data);sys.stdout.flush()
                else:sock.sendall(data)

def tablet():
    import socket,urllib.request,threading,gi
    gi.require_version("Gtk","3.0")
    from gi.repository import Gtk,Gdk,GLib
    listener=socket.socket(socket.AF_UNIX)
    try:listener.bind(address)
    except OSError:return
    listener.listen(1)
    win=Gtk.Window(title='AGS Full Keyboard')
    win.set_decorated(False)
    win.set_keep_above(True)
    win.fullscreen()
    win.connect('destroy',lambda *_:Gtk.main_quit())
    win.connect('key-press-event',lambda w,e:Gtk.main_quit() if e.keyval==Gdk.KEY_Escape else False)
    css=Gtk.CssProvider()
    css.load_from_data(b"""
    window {background:linear-gradient(145deg,#182433,#0d141f)}
    label {font:20px sans-serif;color:#e6edf7}
    #title {font:bold 23px sans-serif}
    #state {color:#69dbc0;font:16px sans-serif}
    button {border:0;border-radius:13px;background:#344255;box-shadow:0 3px #080f18;
            padding:0;min-height:0;min-width:0;transition:background 75ms ease-out}
    button label {font:24px sans-serif}
    .fn {background:#223042}
    .fn label {font:17px sans-serif;color:#d1e2fa}
    .quick {background:#21354a}
    .quick label {font:16px sans-serif;color:#bde0ff}
    .accent,button:checked {background:#276da3}
    .accent label {font:19px sans-serif}
    button:active {background:#438fd0;box-shadow:none}
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,800)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10,margin=16)
    win.add(box)
    bar=Gtk.Box(spacing=12)
    box.pack_start(bar,False,False,0)
    title=Gtk.Label(label="全屏键盘")
    title.set_name("title")
    bar.pack_start(title,False,False,8)
    state=Gtk.Label(label="正在连接电脑…")
    state.set_name("state")
    bar.pack_start(state,False,False,12)
    conn=None
    stamp=last=0
    def end(*_):
        if conn:conn.close()
        Gtk.main_quit()
        return False
    def send(packet):
        if conn and (packet is None or time.monotonic()-last<.8):
            try:conn.sendall((json.dumps([stamp,packet])+'\n').encode())
            except OSError:end()
    def button(label,cb,style='fn',toggle=False):
        b=Gtk.ToggleButton(label=label) if toggle else Gtk.Button(label=label)
        b.set_can_focus(False)
        if style:b.get_style_context().add_class(style)
        b.connect("clicked",lambda _:cb())
        return b
    def header(label,cb,width):
        b=button(label,cb)
        b.set_size_request(width,46)
        bar.pack_end(b,False,False,0)
        return b
    header('退出',end,90)
    for name,k in [('音量 +','Vol+'),('音量 −','Vol-'),('静音','Mute'),('下一首','Next'),('播放 / 暂停','Play'),('上一首','Prev')]:
        header(name,lambda k=k:send([k,[]]),108 if k=='Play' else 84)
    grid=Gtk.Grid(column_homogeneous=True,row_homogeneous=True,column_spacing=3,row_spacing=10)
    box.pack_start(grid,True,True,0)
    held={}
    letters={}
    def press(k):
        send([k,[m for m,b in held.items() if b.get_active()]])
        for b in held.values():b.set_active(False)
    def put(x,y,w,label,k,style='fn'):
        b=button(label,lambda:press(k),style)
        grid.attach(b,x,y,w,1)
        return b
    quick=[('全选','Ctrl','a'),('复制','Ctrl','c'),('粘贴','Ctrl','v'),('剪切','Ctrl','x'),
           ('撤销','Ctrl','z'),('重做','Ctrl','y'),('保存','Ctrl','s'),('查找','Ctrl','f'),
           ('切换窗口','Alt','Tab'),('截图','Win+Shift','s')]
    custom=Path.home()/'.config/ags-keyboard.json'
    if custom.is_file():
        try:
            for i,(name,m,k) in enumerate(json.loads(custom.read_text())[:10]):
                if k in vk and all(p in mods for p in m.split('+')) and isinstance(name,str):
                    quick[i]=(name[:6],m,k)
        except (ValueError,TypeError,OSError,AttributeError):pass
    def shortcut(m,k):
        for b in held.values():b.set_active(False)
        send([k,m.split('+')])
    for i,(name,m,k) in enumerate(quick):
        b=button(name+'\n'+m+'+'+k.upper(),lambda m=m,k=k:shortcut(m,k),'quick')
        b.get_child().set_justify(Gtk.Justification.CENTER)
        grid.attach(b,i*6,0,6,1)
    for i,k in enumerate(['Esc']+['F'+str(i) for i in range(1,13)]+['Home','End']):
        put(i*4,1,4,k,k)
    def chars(x,y,keys):
        for i,ch in enumerate(keys):
            letters[ch]=put(x+4*i,y,4,ch,ch,'')
    chars(0,2,chr(96)+'1234567890-=')
    put(52,2,8,'退格  ←','Back')
    put(0,3,6,'Tab','Tab')
    chars(6,3,'qwertyuiop[]')
    slash=put(54,3,6,'\\','\\','')
    put(0,4,7,'中 / 英','IME')
    chars(7,4,"asdfghjkl;'")
    put(51,4,9,'回车  ↵','Enter','accent')
    chars(9,5,'zxcvbnm,./')
    put(49,5,5,'↑','Up')
    put(54,5,6,'删除','Del')
    shifted=dict(zip(chr(96)+"1234567890-=[];',./",'~!@#$%^&*()_+{}:"<>?'))
    def refresh():
        ctrl=held['Ctrl'].get_active()
        shift=held['Shift'].get_active()
        slash.set_label('|' if shift else chr(92))
        hints={k:n for n,m,k in quick if m=='Ctrl'}
        for ch,b in letters.items():
            label=shifted.get(ch,ch.upper()) if shift else ch
            b.set_label(hints.get(ch,label) if ctrl else label)
    for m,x,y,w in [('Ctrl',0,6,6),('Win',6,6,6),('Alt',12,6,6),('Shift',0,5,9)]:
        held[m]=button(m,refresh,'fn',True)
        grid.attach(held[m],x,y,w,1)
    put(18,6,21,'空格','Space','')
    put(39,6,5,'PgDn','PgDn')
    put(44,6,5,'←','Left')
    put(49,6,5,'↓','Down')
    put(54,6,6,'→','Right')
    pad=Gtk.Grid(column_homogeneous=True,row_homogeneous=True,column_spacing=12,row_spacing=12)
    box.pack_start(pad,True,True,0)
    for y,row in enumerate([['Home','7','8','9','/','Back'],['End','4','5','6','*','Del'],
                            ['PgUp','1','2','3','-','Enter'],['PgDn','0','.','=','+','Space']]):
        for x,k in enumerate(row):
            fn=(lambda k=k:shortcut("Shift",{"*":"8","+":"="}[k])) if k in ("*","+") else lambda k=k:press(k)
            pad.attach(button(k,fn,'' if k.isdigit() else 'accent' if k=='Enter' else 'fn'),x,y,1,1)
    def change():
        for b in held.values():b.set_active(False)
        numeric=grid.get_visible()
        grid.set_visible(not numeric)
        pad.set_visible(numeric)
        mode.set_label("字母" if numeric else "数字")
    mode=header("数字",change,84)
    mode.set_sensitive(False)
    def receive(sock,condition):
        nonlocal stamp,last
        try:data=sock.recv(512)
        except OSError:return end()
        if not data:return end()
        try:stamp=float(data.splitlines()[-1])
        except ValueError:return end()
        last=time.monotonic()
        if not grid.get_sensitive():
            state.set_text("●  USB 已连接")
            grid.set_sensitive(True)
            mode.set_sensitive(True)
        return True
    def tick():
        if conn:
            if time.monotonic()-last>2:return end()
            send(None)
        return True
    def attach(sock):
        nonlocal conn,last
        conn=sock
        last=time.monotonic()
        GLib.io_add_watch(sock.fileno(),GLib.IO_IN|GLib.IO_HUP,lambda *_:receive(sock,None))
        tick()
        return False
    def fail():
        state.set_text("请先断开副屏并检查 USB 连接")
        GLib.timeout_add(3500,end)
        return False
    def connect():
        try:
            req=urllib.request.Request("http://172.16.42.2:8000/keyboard",data=b'',headers={"X-AGS-Action":"1"})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=4):pass
            listener.settimeout(7)
            sock,_=listener.accept()
            if int.from_bytes(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12)[4:8],sys.byteorder)!=os.getuid():
                sock.close()
                raise OSError()
            GLib.idle_add(attach,sock)
        except OSError:GLib.idle_add(fail)
    grid.set_sensitive(False)
    win.show_all()
    pad.hide()
    win.present()
    GLib.timeout_add(300,tick)
    threading.Thread(target=connect,daemon=True).start()
    def notify_shell(action):
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as signal:
            try:signal.sendto(action,chr(0)+'ags-control-'+str(os.getuid()))
            except OSError:pass
    notify_shell(b'keys-open')
    try:Gtk.main()
    finally:
        listener.close()
        notify_shell(b'keys-closed')

if __name__=='__main__':
    if sys.argv[1:]==['relay']:relay()
    else:tablet()
