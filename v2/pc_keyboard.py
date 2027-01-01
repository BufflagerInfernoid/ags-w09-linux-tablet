"""USB keyboard. Windows owns the SSH session, tablet renders only on explicit launch."""
import sys,os,json,time,subprocess as sp
from pathlib import Path

mods={'Ctrl':17,'Alt':18,'Shift':16,'Win':91}
vk={'Esc':27,'Tab':9,'Space':32,'Enter':13,'Back':8,'Caps':20,'Del':46,'Delete':46,'Ins':45,
    'Home':36,'End':35,'Left':37,'Right':39,'Up':38,'Down':40,'PgUp':33,'PgDn':34,
    'Prev':177,'Play':179,'Next':176,'Mute':173,'Vol-':174,'Vol+':175,
    **{'F'+str(i):111+i for i in range(1,13)}}
vk.update({ch:ord(ch.upper()) for ch in 'abcdefghijklmnopqrstuvwxyz0123456789'})
vk.update(dict(zip("-=[]\\;',./"+chr(96),[189,187,219,221,220,186,222,188,190,191,192])))

shifted_vk=dict(zip(chr(96)+"1234567890-=[];',./",'~!@#$%^&*()_+{}:"<>?'))
shifted_vk[chr(92)]='|'
rev_shift={v:k for k,v in shifted_vk.items()}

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
    return cn is None

def _ext_flag(code):
    return int(33<=code<=40 or code in (45,46,91) or 173<=code<=179)

class Injector:
    def __init__(self):
        self.held=set()
        self.key_vks={}
        self.extra_shift=set()

    def _codes_held(self):
        out=set()
        for v in self.key_vks.values():out.update(v)
        return out

    def _send(self,u,events):
        import ctypes as c
        from ags_text import Event
        n=len(events)
        if not n:return True
        arr=(Event*n)(*events)
        return u.SendInput(n,arr,c.sizeof(Event))==n

    def _vk_events(self,u,pairs):
        from ags_text import Event,Data,Key
        out=[]
        for code,up in pairs:
            flags=(2 if up else 0)|_ext_flag(code)
            out.append(Event(1,Data(key=Key(code,u.MapVirtualKeyW(code,0),flags,0,0))))
        return out

    def release_all(self):
        try:u=self._u()
        except Exception:return False
        codes=sorted(self._codes_held(),reverse=True)
        self.held.clear()
        self.key_vks.clear()
        self.extra_shift.clear()
        if not codes:return True
        try:return self._send(u,self._vk_events(u,[(c,True) for c in codes]))
        except Exception:return False

    def _u(self):
        import ctypes as c
        u=c.windll.user32
        u.GetForegroundWindow.restype=c.c_void_p
        return u

    def _base_for(self,key):
        if key==' ':key='Space'
        if key in rev_shift:return rev_shift[key],True
        return key,False

    def handle(self,packet):
        if not isinstance(packet,(list,tuple)) or not packet:return False
        tag=packet[0]
        global _en_direct
        if tag in ('IME-EN','IME-CN','IME'):
            if tag=='IME-EN':_en_direct=True;set_ime(False)
            elif tag=='IME-CN':_en_direct=False;set_ime(True)
            else:_en_direct=not _en_direct;set_ime(not _en_direct)
            return True
        if tag=='R':
            return self.release_all()
        u=self._u()
        if not u.GetForegroundWindow():return False
        if tag=='S' and len(packet)==3 and isinstance(packet[2],list):
            key,ms=packet[1],packet[2]
            if any(m not in mods for m in ms):return False
            base,need_shift=self._base_for(key)
            bvk=mods.get(base) or vk.get(base)
            if not bvk:return False
            codes=[mods[m] for m in ms]
            if need_shift and 16 not in codes:codes.append(16)
            seq=[(c,False) for c in codes]+[(bvk,False),(bvk,True)]+[(c,True) for c in reversed(codes)]
            return self._send(u,self._vk_events(u,seq))
        if tag=='D' and len(packet)==2 and isinstance(packet[1],str):
            key=packet[1]
            if key in self.held:return True
            base,need_shift=self._base_for(key)
            bvk=mods.get(base) or vk.get(base)
            if not bvk:return False
            codes=[]
            if need_shift and 16 not in self._codes_held():
                codes.append(16)
                self.extra_shift.add(key)
            codes.append(bvk)
            self.key_vks[key]=codes
            self.held.add(key)
            return self._send(u,self._vk_events(u,[(c,False) for c in codes]))
        if tag=='U' and len(packet)==2 and isinstance(packet[1],str):
            key=packet[1]
            codes=self.key_vks.pop(key,None)
            self.held.discard(key)
            self.extra_shift.discard(key)
            if not codes:return True
            return self._send(u,self._vk_events(u,[(c,True) for c in reversed(codes)]))
        if len(packet)==2 and isinstance(packet[1],list):
            key,held=packet
            if isinstance(key,str) and key in vk and all(m in mods for m in held):
                base,need_shift=self._base_for(key)
                codes=[mods[m] for m in held]+([16] if need_shift and 'Shift' not in held else [])+[vk[base]]
                seq=[(c,False) for c in codes]+[(c,True) for c in reversed(codes)]
                return self._send(u,self._vk_events(u,seq))
        return False

_en_direct=False
_inj=Injector()

def inject(packet):
    return _inj.handle(packet)

def host(agent):
    from ags_ssh import ssh_base
    import threading
    global _en_direct,_inj
    _en_direct=(ime_mode() is False)
    _inj=Injector()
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
                is_rel=isinstance(packet,list) and bool(packet) and packet[0] in ('U','R')
                if packet is not None and (is_rel or 0<=now-stamp<(3.0 if is_ime else .85)):
                    with agent.lock:
                        if agent.keyboard is not proc or agent.state!='idle':break
                        inject(packet)
                if packet is None or is_ime or now-last_ime>2.0:
                    proc.stdin.write(('%f M%d\n'%(now,0 if _en_direct else 1)).encode())
                    proc.stdin.flush()
                    last_ime=now
        except (ValueError,KeyError,TypeError,OSError):pass
        finally:
            _inj.release_all()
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
    import socket,urllib.request,threading,gi,math,cairo
    gi.require_version("Gtk","3.0")
    gi.require_version("Pango","1.0")
    gi.require_version("PangoCairo","1.0")
    from gi.repository import Gtk,Gdk,GLib,Pango,PangoCairo

    listener=socket.socket(socket.AF_UNIX)
    try:listener.bind(address)
    except OSError:return
    listener.listen(1)

    SW,SH=1280,800
    win=Gtk.Window(title='AGS Full Keyboard')
    win.set_decorated(False)
    win.set_keep_above(True)
    win.fullscreen()
    win.set_app_paintable(True)
    win.connect('destroy',lambda *_:end())

    state_text="正在连接电脑…"
    connected=False
    conn=None
    stamp=last=0.0
    ime_cn=None
    numeric=False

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

    def row_items(specs,x,y,w,h,gap=8):
        total=sum(it[2] for it in specs)
        avail=w-gap*(len(specs)-1)
        out=[]
        cx=x
        acc=0
        for i,(label,key,weight) in enumerate(specs):
            if i==len(specs)-1:
                nx=round(x+w)
            else:
                acc+=weight
                nx=round(x+avail*acc/total)+gap*i
            out.append({'label':label,'key':key,'x':float(cx),'y':float(y),'w':float(nx-cx),'h':float(h),'tag':'key'})
            cx=nx+gap
        return out

    header_keys=row_items([
        ('上一首',('media','Prev'),1),('播放',('media','Play'),1),('下一首',('media','Next'),1),
        ('音量−',('media','Vol-'),1),('静音',('media','Mute'),1),('音量+',('media','Vol+'),1),
        ('数字',('mode',None),1.15),('退出',('quit',None),1.05)],540,12,722,54,8)
    for k in header_keys:k['tag']='fn'
    quick_keys=[dict(b,tag='quick') for b in row_items(
        [(n+'\n'+m+'+'+k.upper(),('short',(m,k)),1) for n,m,k in quick],18,76,1244,50,8)]
    frow_keys=[dict(b,tag='fn') for b in row_items(
        [('Esc',('k','Esc'),1.35)]+[('F'+str(i),('k','F'+str(i)),1.0) for i in range(1,13)]+
        [(name,('k',name),1.28) for name in ('Home','End','Delete')],18,134,1244,44,6)]

    bot_items=row_items([
        ('Ctrl',('hold','Ctrl'),1.4),('Win',('hold','Win'),1.1),('Alt',('hold','Alt'),1.3),
        ('空格',('k','Space'),5.2),('英',('ime_en',None),1.2),('中',('ime_cn',None),1.2),
        ('←',('k','Left'),1.15),('↓',('k','Down'),1.15),('→',('k','Right'),1.15)],18,668,1244,108,8)
    ar_l,ar_d,ar_r=bot_items[6],bot_items[7],bot_items[8]
    up_key={'label':'↑','key':('k','Up'),'x':ar_d['x'],'y':548.0,'w':ar_d['w'],'h':108.0,'tag':'key'}

    dig_keys=row_items([(c,('k',c),1) for c in '`1234567890-=']+
                       [('退格',('k','Back'),1.7)],18,188,1244,108,6)
    q_keys=row_items([('Tab',('k','Tab'),1.5)]+[(c,('k',c),1) for c in 'qwertyuiop[]']+[(chr(92),('k',chr(92)),1.5)],18,308,1244,108,6)
    a_keys=row_items([('Caps',('k','Caps'),1.8)]+[(c,('k',c),1) for c in "asdfghjkl;'"]+[('回车',('k','Enter'),2.2)],18,428,1244,108,6)
    z_left_w=(ar_l['x']-8)-18
    z_keys=row_items([('Shift',('hold','Shift'),2.2)]+[(c,('k',c),1) for c in 'zxcvbnm,./'],18,548,z_left_w,108,6)
    for r in (dig_keys,q_keys,a_keys,z_keys):
        for b in r:
            b['tag']='fn' if b['key'][1] in ('Back','Delete','Tab','Caps') else 'key'
    a_keys[-1]['tag']='accent'
    for b in bot_items:b['tag']='fn'

    pad_specs=[['Home','7','8','9','/','Back'],['End','4','5','6','*','Del'],
               ['PgUp','1','2','3','-','Enter'],['PgDn','0','.','=','+','Space']]
    pad_keys=[]
    for r,row in enumerate(pad_specs):
        specs=[]
        for c in row:
            lbl={'Back':'退格','Del':'Delete','Enter':'回车','Space':'空格'}.get(c,c)
            act=('short',('Shift','8')) if c=='*' else ('short',('Shift','=')) if c=='+' else ('k',c)
            specs.append((lbl,act,1))
        for b in row_items(specs,18,188+r*146,1244,130,12):
            b['tag']='accent' if b['label']=='回车' else 'key' if b['label'].isdigit() or b['label']=='.' else 'fn'
            pad_keys.append(b)

    pages={'main':dig_keys+q_keys+a_keys+z_keys+[up_key]+bot_items,'pad':pad_keys}
    all_static=header_keys+quick_keys+frow_keys

    for page in ('main','pad'):
        keys=pages[page]+all_static
        for k in keys:
            assert k['x']>=0 and k['y']>=0 and k['x']+k['w']<=SW+0.5 and k['y']+k['h']<=SH+0.5,(k['label'],k)
        for i,a in enumerate(keys):
            for b in keys[i+1:]:
                ox=min(a['x']+a['w'],b['x']+b['w'])-max(a['x'],b['x'])
                oy=min(a['y']+a['h'],b['y']+b['h'])-max(a['y'],b['y'])
                assert not (ox>0.5 and oy>0.5),('overlap',a['label'],b['label'],ox,oy)

    _fonts={}
    def font(px,bold=False):
        fk=(px,bold)
        if fk not in _fonts:
            d=Pango.FontDescription.from_string('Sans Bold' if bold else 'Sans')
            d.set_absolute_size(float(px)*Pango.SCALE)
            _fonts[fk]=d
        return _fonts[fk]

    def rrect(cr,x,y,w,h,r):
        cr.new_sub_path()
        cr.arc(x+w-r,y+r,r,math.pi*1.5,2*math.pi)
        cr.arc(x+w-r,y+h-r,r,0,math.pi*0.5)
        cr.arc(x+r,y+h-r,r,math.pi*0.5,math.pi)
        cr.arc(x+r,y+r,r,math.pi,math.pi*1.5)
        cr.close_path()

    pressed_vis=set()
    flash={}
    touches=[]
    key_refs={}
    da=Gtk.DrawingArea()
    def hide_pointer(widget):
        widget.get_window().set_cursor(Gdk.Cursor.new_for_display(
            widget.get_display(),Gdk.CursorType.BLANK_CURSOR))
    da.connect('realize',hide_pointer)
    da.set_size_request(SW,SH)
    da.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.BUTTON_RELEASE_MASK|Gdk.EventMask.TOUCH_MASK)
    win.add(da)

    def shift_on():
        return 'Shift' in key_refs

    def key_label(k):
        act=k['key']
        if act[0]=='mode':return '字母' if numeric else '数字'
        lbl=k['label']
        if act[0]=='k' and shift_on() and len(lbl)==1:
            if lbl.isalpha():return lbl.upper()
            return shifted_vk.get(lbl,lbl)
        return lbl

    def is_active(k):
        act=k['key']
        if act[0]=='hold' and act[1] in key_refs:return True
        if act[0]=='ime_en' and connected and ime_cn is False:return True
        if act[0]=='ime_cn' and connected and ime_cn is True:return True
        if act[0]=='mode' and numeric:return True
        return False

    def draw(widget,cr):
        g=cairo.LinearGradient(0,0,SW,SH)
        g.add_color_stop_rgb(0,.075,.12,.18)
        g.add_color_stop_rgb(1,.05,.08,.13)
        cr.set_source(g)
        cr.paint()
        layout=PangoCairo.create_layout(cr)
        layout.set_font_description(font(23,True))
        layout.set_text('全屏键盘',-1)
        cr.set_source_rgb(.92,.96,1.0)
        cr.move_to(20,16)
        PangoCairo.show_layout(cr,layout)
        layout.set_font_description(font(16,False))
        layout.set_text(state_text,-1)
        if connected:cr.set_source_rgb(.42,.86,.75)
        else:cr.set_source_rgb(1.0,.76,.35)
        cr.move_to(20,46)
        PangoCairo.show_layout(cr,layout)

        left,top,right,bottom=cr.clip_extents()
        for k in all_static+pages['pad' if numeric else 'main']:
            x,y,w,h=k['x'],k['y'],k['w'],k['h']
            if x>right+1 or y>bottom+1 or x+w<left-1 or y+h<top-1:continue
            lbl=key_label(k)
            tag=k['tag']
            rrect(cr,x,y,w,h,11 if tag=='fn' else 13)
            if k['id'] in pressed_vis or k['id'] in flash:
                cr.set_source_rgba(.27,.56,.85,1.0)
            elif is_active(k):
                cr.set_source_rgba(.16,.43,.66,1.0)
            elif tag=='fn':
                cr.set_source_rgba(.16,.23,.32,1.0)
            elif tag=='quick':
                cr.set_source_rgba(.13,.23,.32,1.0)
            elif tag=='accent':
                cr.set_source_rgba(.16,.42,.66,1.0)
            else:
                cr.set_source_rgba(.22,.28,.37,1.0)
            cr.fill_preserve()
            cr.set_source_rgba(.36,.50,.68,.65)
            cr.set_line_width(1.0)
            cr.stroke()
            layout=PangoCairo.create_layout(cr)
            if '\n' in lbl:px=14
            elif tag=='fn' or tag=='quick':px=15 if len(lbl)<=4 else 13
            elif len(lbl)<=1:px=26
            else:px=20 if len(lbl)<=5 else 16
            layout.set_font_description(font(px,False))
            layout.set_text(lbl,-1)
            rect=layout.get_extents()[1]
            tw=rect.width/Pango.SCALE
            th=rect.height/Pango.SCALE
            tx=x+(w-tw)/2-rect.x/Pango.SCALE
            ty=y+(h-th)/2-rect.y/Pango.SCALE
            cr.set_source_rgb(.94,.97,1.0)
            cr.move_to(tx,ty)
            PangoCairo.show_layout(cr,layout)
        return True

    for i,k in enumerate(all_static+dig_keys+q_keys+a_keys+z_keys+[up_key]+bot_items+pad_keys):
        k['id']=i
    da.connect('draw',draw)

    def raw_send(packet,force=False):
        if conn and (packet is None or force or time.monotonic()-last<.8):
            try:conn.sendall((json.dumps([stamp,packet])+'\n').encode())
            except OSError:end()

    def release_all_local():
        raw_send(['R'],force=True)
        touches.clear()
        key_refs.clear()
        pressed_vis.clear()
        flash.clear()
        da.queue_draw()

    def end(*_):
        nonlocal conn
        try:release_all_local()
        except Exception:pass
        if conn:
            try:conn.close()
            except OSError:pass
            conn=None
        Gtk.main_quit()
        return False

    def update_ime_label():
        nonlocal state_text
        previous=state_text
        if connected:
            tag='英文' if ime_cn is False else '中文' if ime_cn is True else '检测中'
            state_text='● USB 已连接 · '+tag
        if previous!=state_text:da.queue_draw()

    def do_action(act):
        nonlocal numeric,ime_cn
        kind,val=act
        if kind=='quit':end();return
        if kind=='mode':
            numeric=not numeric
            da.queue_draw()
            return
        if kind=='media':
            raw_send(['D',val],True)
            raw_send(['U',val],True)
            return
        if kind=='short':
            m,k=val
            raw_send(['S',k,m.split('+')],True)
            return
        if kind in ('ime_en','ime_cn'):
            en=kind=='ime_en'
            raw_send(['IME-EN' if en else 'IME-CN'],True)
            ime_cn=not en
            update_ime_label()

    def item_at(x,y):
        for k in all_static+pages['pad' if numeric else 'main']:
            if k['x']<=x<=k['x']+k['w'] and k['y']<=y<=k['y']+k['h']:
                return k
        return None

    def hold_key_of(k):
        act=k['key']
        if act[0] in ('k','hold'):return act[1]
        return None

    def redraw_key(k):
        if k['key'][1]=='Shift':
            da.queue_draw()
        else:
            da.queue_draw_area(int(k['x'])-2,int(k['y'])-2,int(k['w'])+4,int(k['h'])+4)

    def finish_flash(k,token):
        kid=k['id']
        if flash.get(kid) is token:
            del flash[kid]
            redraw_key(k)
        return False

    def on_press(g,n_press,x,y):
        k=item_at(x,y)
        if not k:return
        act=k['key']
        touches.append([x,y,k])
        pressed_vis.add(k['id'])
        # Keep quick taps visible across frames without delaying key-up.
        token=object()
        flash[k['id']]=token
        GLib.timeout_add(110,finish_flash,k,token)
        hold_key=hold_key_of(k)
        if hold_key:
            n=key_refs.get(hold_key,0)
            key_refs[hold_key]=n+1
            if n==0:raw_send(['D',hold_key],True)
        if act[0] in ('quit','mode','media','short','ime_en','ime_cn'):
            if act[0]=='quit' or connected:do_action(act)
        redraw_key(k)

    def on_release(g,n_press,x,y):
        if not touches:return
        idx=min(range(len(touches)),key=lambda i:(touches[i][0]-x)**2+(touches[i][1]-y)**2)
        _,_,k=touches.pop(idx)
        if not any(t[2]['id']==k['id'] for t in touches):pressed_vis.discard(k['id'])
        hold_key=hold_key_of(k)
        if hold_key:
            n=key_refs.get(hold_key,1)-1
            if n<=0:
                key_refs.pop(hold_key,None)
                raw_send(['U',hold_key],True)
            else:key_refs[hold_key]=n
        redraw_key(k)

    mg=Gtk.GestureMultiPress.new(da)
    mg.set_button(0)
    mg.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    mg.connect('pressed',on_press)
    mg.connect('released',on_release)
    win.connect('focus-out-event',lambda *_:(release_all_local(),False)[1])
    win.connect('key-press-event',lambda w,e:True)

    css=Gtk.CssProvider()
    css.load_from_data(b"window {background:#0d1420}")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,800)

    def receive(sock,condition):
        nonlocal stamp,last,ime_cn,connected
        try:data=sock.recv(1024)
        except OSError:
            end();return False
        if not data:
            end();return False
        lines=[l for l in data.decode(errors='ignore').splitlines() if l.strip()]
        try:stamp=float(lines[-1].split()[0])
        except (ValueError,IndexError):
            end();return False
        for tok in lines[-1].split()[1:]:
            if tok.startswith('M'):
                try:
                    v=int(tok[1:])
                    cn=None if v<0 else bool(v)
                    if cn!=ime_cn:ime_cn=cn
                except ValueError:pass
        last=time.monotonic()
        connected=True
        update_ime_label()
        return True

    def tick():
        if conn:
            if time.monotonic()-last>2:
                end();return False
            raw_send(None)
        return True

    def attach(sock):
        nonlocal conn,last
        conn=sock
        last=time.monotonic()
        GLib.io_add_watch(sock.fileno(),GLib.IO_IN|GLib.IO_HUP,lambda *_:receive(sock,None))
        tick()
        return False

    def fail():
        nonlocal state_text
        state_text="请先断开副屏并检查 USB 连接"
        da.queue_draw()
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

    def notify_shell(action):
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as signal:
            try:signal.sendto(action,chr(0)+'ags-control-'+str(os.getuid()))
            except OSError:pass

    win.show_all()
    win.present()
    GLib.timeout_add(300,tick)
    threading.Thread(target=connect,daemon=True).start()
    notify_shell(b'keys-open')
    try:Gtk.main()
    finally:
        try:release_all_local()
        except Exception:pass
        listener.close()
        notify_shell(b'keys-closed')

if __name__=='__main__':
    if sys.argv[1:]==['relay']:relay()
    else:tablet()
