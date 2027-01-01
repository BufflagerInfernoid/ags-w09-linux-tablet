"""USB keyboard. Windows owns the SSH session, tablet renders only on explicit launch."""
import sys,os,json,time,subprocess as sp
from pathlib import Path

mods={'Ctrl':17,'Alt':18,'Shift':16,'Win':91}
vk={'Esc':27,'Tab':9,'Space':32,'Enter':13,'Back':8,'Caps':20,'Del':46,'Home':36,'End':35,
    'Left':37,'Right':39,'Up':38,'Down':40,'PgUp':33,'PgDn':34,
    'Prev':177,'Play':179,'Next':176,'Mute':173,'Vol-':174,'Vol+':175,
    **{'F'+str(i):111+i for i in range(1,13)}}
vk.update({ch:ord(ch.upper()) for ch in 'abcdefghijklmnopqrstuvwxyz0123456789'})
vk.update(dict(zip("-=[]\\;',./"+chr(96),[189,187,219,221,220,186,222,188,190,191,192])))

def _ime_open():
    import ctypes as c,ctypes.wintypes as w
    u=c.windll.user32;imm=c.windll.imm32;k=c.windll.kernel32
    imm.ImmGetContext.restype=w.HANDLE
    imm.ImmGetContext.argtypes=[w.HWND]
    imm.ImmGetConversionStatus.argtypes=[w.HANDLE,c.POINTER(c.c_uint),c.POINTER(c.c_uint)]
    imm.ImmSetConversionStatus.argtypes=[w.HANDLE,c.c_uint,c.c_uint]
    imm.ImmSetConversionStatus.restype=w.BOOL
    hwnd=u.GetForegroundWindow()
    if not hwnd:return None
    tid=u.GetWindowThreadProcessId(hwnd,None)
    cur=k.GetCurrentThreadId()
    attached=bool(tid and tid!=cur and u.AttachThreadInput(cur,tid,True))
    h=(u.GetFocus() if (attached or tid==cur) else None) or hwnd
    himc=imm.ImmGetContext(h) or imm.ImmGetContext(hwnd)
    return u,imm,cur,tid,attached,himc

def _ime_close(u,cur,tid,attached):
    if attached:u.AttachThreadInput(cur,tid,False)

def ime_mode():
    try:
        import ctypes as c
        ctx=_ime_open()
        if not ctx or not ctx[-1]:
            if ctx:_ime_close(ctx[0],ctx[2],ctx[3],ctx[4])
            return None
        u,imm,cur,tid,attached,himc=ctx
        try:
            m=c.c_uint();s=c.c_uint()
            ok=imm.ImmGetConversionStatus(himc,c.byref(m),c.byref(s))
            return bool(m.value&1) if ok else None
        finally:_ime_close(u,cur,tid,attached)
    except Exception:return None

def set_ime(chinese):
    cn=ime_mode()
    if cn is not None and cn==chinese:return True
    try:
        ctx=_ime_open()
        if ctx and ctx[-1]:
            u,imm,cur,tid,attached,himc=ctx
            try:
                if imm.ImmSetConversionStatus(himc,1 if chinese else 0,0):time.sleep(.04)
            finally:_ime_close(u,cur,tid,attached)
        cn=ime_mode()
        if cn is not None and cn==chinese:return True
    except Exception:pass
    if cn!=chinese and cn is not None:
        try:
            import ctypes as c
            from ags_text import Event,Data,Key
            u=c.windll.user32
            sc=u.MapVirtualKeyW(16,0)
            down=(Event*1)(Event(1,Data(key=Key(16,sc,0,0,0))))
            up=(Event*1)(Event(1,Data(key=Key(16,sc,2,0,0))))
            u.SendInput(1,down,c.sizeof(Event))
            time.sleep(.065)
            u.SendInput(1,up,c.sizeof(Event))
            time.sleep(.05)
            cn=ime_mode()
        except Exception:pass
    return cn is None or cn==chinese

shifted_vk=dict(zip(chr(96)+"1234567890-=[];',./",'~!@#$%^&*()_+{}:"<>?'))
shifted_vk[chr(92)]='|'
direct_chars={chr(c):chr(c) for c in list(range(97,123))+list(range(48,58))}
for ch in "-=[];',./`"+chr(92):direct_chars[ch]=ch
direct_chars['Space']=' '
_en_direct=False

def _uni_char(ch):
    import ctypes as c
    from ags_text import Event,Data,Key
    u=c.windll.user32
    cp=ord(ch)
    evs=[Event(1,Data(key=Key(0,cp,4,0,0))),Event(1,Data(key=Key(0,cp,6,0,0)))]
    return u.SendInput(2,(Event*2)(*evs),c.sizeof(Event))==2

def inject(packet):
    import ctypes as c
    from ags_text import Event,Data,Key
    u=c.windll.user32
    u.GetForegroundWindow.restype=c.c_void_p
    h=u.GetForegroundWindow()
    if not h or any(u.GetAsyncKeyState(k)&32768 for k in (16,17,18,91,92)):return False
    if not isinstance(packet,(list,tuple)) or len(packet)!=2:return False
    key,held=packet
    if not isinstance(held,list) or len(held)>4 or len(set(held))!=len(held):return False
    if any(not isinstance(m,str) or m not in mods for m in held):return False
    if not isinstance(key,str):return False
    global _en_direct
    if key in ('IME-EN','IME-CN','IME'):
        _en_direct=(key=='IME-EN') if key!='IME' else not _en_direct
        return True
    if key not in vk:return False
    if _en_direct and key in direct_chars and not (set(held)&{'Ctrl','Alt','Win'}):
        ch=direct_chars[key]
        if 'Shift' in held:
            ch=ch.upper() if ch.isalpha() else shifted_vk.get(ch,ch)
        ok=(u.GetForegroundWindow()==h and _uni_char(ch) and u.GetForegroundWindow()==h)
        return bool(ok)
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
    global _en_direct
    _en_direct=(ime_mode() is False)
    with agent.lock:
        if agent.state!='idle' or agent.want or agent.cleanup or getattr(agent,'keyboard',None):return False
        args=ssh_base()
        args[-1:-1]=['-o','ServerAliveInterval=2','-o','ServerAliveCountMax=2']
        proc=sp.Popen(args+['python3 -u ~/venus60/v2/pc_keyboard.py relay'],stdin=sp.PIPE,
            stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
        agent.keyboard=proc
    def run():
        last_ime=0.0
        try:
            for line in proc.stdout:
                if len(line)>256:break
                stamp,packet=json.loads(line)
                now=time.monotonic()
                is_ime=isinstance(packet,list) and bool(packet) and isinstance(packet[0],str) and packet[0] in ('IME-EN','IME-CN','IME')
                if packet is not None and 0<=now-stamp<.85:
                    with agent.lock:
                        if agent.keyboard is not proc or agent.state!='idle':break
                        inject(packet)
                if packet is None or is_ime or now-last_ime>2.0:
                    proc.stdin.write(('%f M%d\n'%(now,0 if _en_direct else 1)).encode())
                    proc.stdin.flush()
                    last_ime=now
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
    bar=Gtk.Box(spacing=10)
    box.pack_start(bar,False,False,0)
    title=Gtk.Label(label="全屏键盘")
    title.set_name("title")
    bar.pack_start(title,False,False,6)
    state=Gtk.Label(label="正在连接电脑…")
    state.set_name("state")
    bar.pack_start(state,False,False,6)
    conn=None
    stamp=last=0
    ime_cn=None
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
    header('退出',end,84)
    for name,k in [('音量+','Vol+'),('音量−','Vol-'),('静音','Mute'),('下一首','Next'),('播放','Play'),('上一首','Prev')]:
        header(name,lambda k=k:send([k,[]]),74 if k=='Play' else 68)
    grid=Gtk.Grid(column_homogeneous=True,row_homogeneous=True,column_spacing=3,row_spacing=9)
    box.pack_start(grid,True,True,0)
    held={}
    letters={}
    def press(k):
        send([k,[m for m,b in held.items() if b.get_active()]])
        for b in held.values():b.set_active(False)
        refresh()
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
        refresh()
        send([k,m.split('+')])
    for i,(name,m,k) in enumerate(quick):
        b=button(name+'\n'+m+'+'+k.upper(),lambda m=m,k=k:shortcut(m,k),'quick')
        b.get_child().set_justify(Gtk.Justification.CENTER)
        grid.attach(b,i*6,0,6,1)
    put(0,1,4,'Esc','Esc')
    for i in range(1,13):put(i*4,1,4,'F'+str(i),'F'+str(i))
    put(52,1,4,'Home','Home')
    put(56,1,4,'End','End')
    def chars(x,y,keys):
        for i,ch in enumerate(keys):
            letters[ch]=put(x+4*i,y,4,ch,ch,'')
    chars(0,2,chr(96)+'1234567890-=')
    put(52,2,8,'退格  ←','Back')
    put(0,3,6,'Tab','Tab')
    chars(6,3,'qwertyuiop[]')
    slash=put(54,3,6,'\\','\\','')
    put(0,4,7,'Caps','Caps')
    chars(7,4,"asdfghjkl;'")
    put(51,4,9,'回车  ↵','Enter','accent')
    shifted=dict(zip(chr(96)+"1234567890-=[];',./",'~!@#$%^&*()_+{}:"<>?'))
    def refresh():
        ctrl=held['Ctrl'].get_active()
        shift=held['Shift'].get_active()
        slash.set_label('|' if shift else chr(92))
        hints={k:n for n,m,k in quick if m=='Ctrl'}
        for ch,b in letters.items():
            label=shifted.get(ch,ch.upper()) if shift else ch
            b.set_label(hints.get(ch,label) if ctrl else label)
    for m,x,y,w in [('Shift',0,5,9),('Ctrl',0,6,6),('Win',6,6,4),('Alt',10,6,5)]:
        held[m]=button(m,refresh,'fn',True)
        held[m].get_child().set_justify(Gtk.Justification.CENTER)
        grid.attach(held[m],x,y,w,1)
    chars(9,5,'zxcvbnm,./')
    put(52,5,4,'↑','Up','')
    put(15,6,21,'空格','Space','')
    def ime_press(english):
        for b in held.values():b.set_active(False)
        refresh()
        send(['IME-EN' if english else 'IME-CN',[]])
    en_btn=button('英',lambda:ime_press(True),'')
    cn_btn=button('中',lambda:ime_press(False),'')
    grid.attach(en_btn,36,6,6,1)
    grid.attach(cn_btn,42,6,6,1)
    put(48,6,4,'←','Left','')
    put(52,6,4,'↓','Down','')
    put(56,6,4,'→','Right','')
    def update_ime_ui():
        for b,on in ((en_btn,ime_cn is False),(cn_btn,ime_cn is True)):
            ctx=b.get_style_context()
            if on:ctx.add_class('accent')
            else:ctx.remove_class('accent')
        if grid.get_sensitive():
            tag='英文' if ime_cn is False else '中文' if ime_cn is True else '检测中'
            state.set_text('● USB 已连接 · '+tag)
    pad=Gtk.Grid(column_homogeneous=True,row_homogeneous=True,column_spacing=10,row_spacing=10)
    box.pack_start(pad,True,True,0)
    for y,row in enumerate([['Home','7','8','9','/','Back'],['End','4','5','6','*','Del'],
                            ['PgUp','1','2','3','-','Enter'],['PgDn','0','.','=','+','Space']]):
        for x,k in enumerate(row):
            fn=(lambda k=k:shortcut("Shift",{"*":"8","+":"="}[k])) if k in ("*","+") else lambda k=k:press(k)
            style='' if k.isdigit() else 'accent' if k=='Enter' else 'fn'
            pad.attach(button(k,fn,style),x,y,1,1)
    def change():
        for b in held.values():b.set_active(False)
        refresh()
        numeric=grid.get_visible()
        grid.set_visible(not numeric)
        pad.set_visible(numeric)
        mode.set_label("字母" if numeric else "数字")
    mode=header("数字",change,76)
    mode.set_sensitive(False)
    def receive(sock,condition):
        nonlocal stamp,last,ime_cn
        try:data=sock.recv(1024)
        except OSError:return end()
        if not data:return end()
        lines=[l for l in data.decode(errors='ignore').splitlines() if l.strip()]
        try:stamp=float(lines[-1].split()[0])
        except (ValueError,IndexError):return end()
        for tok in lines[-1].split()[1:]:
            if tok.startswith('M'):
                try:
                    v=int(tok[1:])
                    cn=None if v<0 else bool(v)
                    if cn!=ime_cn:
                        ime_cn=cn
                        update_ime_ui()
                except ValueError:pass
        last=time.monotonic()
        if not grid.get_sensitive():
            grid.set_sensitive(True)
            mode.set_sensitive(True)
            update_ime_ui()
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
