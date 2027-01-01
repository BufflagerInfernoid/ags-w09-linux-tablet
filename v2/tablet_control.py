"""Touch control center for the AGS-W09 XFCE session."""
import sys,socket
address="\0ags-control-"+str(__import__('os').getuid())
channel=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
action=sys.argv[1] if len(sys.argv)>1 else "open"
try:
    channel.bind(address)
except OSError:
    channel.sendto(action.encode(),address)
    sys.exit(0)
channel.setblocking(False)
import json, pathlib, subprocess, threading, urllib.request
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, GLib, Gdk

ROOT=pathlib.Path(__file__).parent
API=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BAT=pathlib.Path("/sys/class/power_supply/smb1360-battery")

def request(path,post=False):
    req=urllib.request.Request("http://172.16.42.2:8000/"+path,
                               data=b"" if post else None,headers={"X-AGS-Action":"1"})
    with API.open(req,timeout=3) as response:
        return json.load(response)

def command(*args):
    return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT,timeout=6).strip()

def background(work,done):
    def run():
        try: result=work()
        except Exception as error: result=str(error)
        GLib.idle_add(lambda:(done(result),False)[1])
    threading.Thread(target=run,daemon=True).start()

import sys, time, socket, math, cairo
from gi.repository import GdkPixbuf
css=Gtk.CssProvider()
css.load_from_data(b"""
window {background:#172338;color:#ffffff}
label {font: 16px sans-serif;color:#eef4ff}
#title {font:bold 24px sans-serif}
#small {font:14px sans-serif;color:#cbdaed}
button {background-image:none;background-color:rgba(206,226,255,.13);color:white;
 border:1px solid rgba(255,255,255,.10);border-radius:17px;box-shadow:none;
 padding:5px 10px;min-height:38px;text-shadow:none;transition:background-color 90ms ease-out}
button:active {background-color:#157c82}
button:hover {background-color:rgba(173,212,254,.25)}
#primary {background:#256e79}
#close {border-radius:22px;min-width:30px;background-color:rgba(255,255,255,.13)}
#orb {background-image:linear-gradient(145deg,#527998,#19324a);border-radius:28px;padding:0}
scale {padding:10px}
scale trough {background:#64758a;min-height:7px;border:none}
scale highlight {background:#8fe5d7}
scale slider {min-width:25px;min-height:25px;background:white;border-radius:15px}
""")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,800)
def surface(name):
    w=Gtk.Window(title=name)
    w.set_decorated(False)
    w.set_keep_above(True)
    w.set_skip_taskbar_hint(True)
    w.set_skip_pager_hint(True)
    w.set_type_hint(Gdk.WindowTypeHint.UTILITY)
    w.set_resizable(False)
    w.stick()
    return w
def rounded(w,r):
    a=w.get_allocated_width()
    b=w.get_allocated_height()
    if a<2:return
    region=cairo.Region()
    for y in range(b):
        d=max(0,r-min(y,b-1-y))
        pad=round(r-math.sqrt(max(0,r*r-d*d)))
        region.union(cairo.RectangleInt(pad,y,a-2*pad,1))
    w.shape_combine_region(region)
def text(label,name=None):
    l=Gtk.Label(label=label,xalign=0)
    if name:l.set_name(name)
    return l
def btn(title,fn,icon=None):
    b=Gtk.Button(label=title)
    if icon:
        b.set_image(Gtk.Image.new_from_icon_name(icon,Gtk.IconSize.LARGE_TOOLBAR))
        b.set_always_show_image(True)
    b.connect("clicked",lambda _:fn())
    return b
def spawn(*args):
    subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def runjob(fn):
    note.set_text("正在执行…")
    background(fn,lambda msg:note.set_text(str(msg or "已完成")[:55]))
def invoke(key):
    runjob(lambda:request(key,True).get('message','已发送'))
def toggle_bt():
    on="Powered: yes" in command("bluetoothctl","show")
    command("bluetoothctl","power","off" if on else "on")
    return "蓝牙已关闭" if on else "蓝牙已开启"
def network():
    on=command("nmcli","radio","wifi")=="enabled"
    command("nmcli","radio","wifi","off" if on else "on")
    return "Wi-Fi 已关闭" if on else "Wi-Fi 已开启"
EDGE_FLAG=pathlib.Path("/run/user/10000/ags-edge-mode")
EDGE_HIDDEN=pathlib.Path("/run/user/10000/ags-edge-hidden")
def leased():
    try:return EDGE_FLAG.read_text().strip()=="1" and -1<time.time()-EDGE_FLAG.stat().st_mtime<7
    except OSError:return False
def toggle_edge(force=None):
    on = not leased() if force is None else force
    return request("edge-mode/"+("on" if on else "off"),True).get("message","已发送")

def confirm(key):
    dialog=Gtk.MessageDialog(transient_for=panel,modal=True,buttons=Gtk.ButtonsType.OK_CANCEL,
        text="确认"+("重启" if key=="reboot" else "关机")+"平板？")
    ok=dialog.run()==Gtk.ResponseType.OK
    dialog.destroy()
    if ok:runjob(lambda:command("systemctl",key))
panel=surface("AGS Control")
overlay=Gtk.Overlay()
panel.add(overlay)
W,H=424,548
back=Gtk.DrawingArea()
back.set_size_request(W,H)
overlay.add(back)
frost=None
def paint(widget,cr):
    if frost:
        cr.save()
        cr.scale(W/frost.get_width(),H/frost.get_height())
        Gdk.cairo_set_source_pixbuf(cr,frost,0,0)
        cr.get_source().set_extend(cairo.EXTEND_PAD)
        cr.paint()
        cr.restore()
    grad=cairo.LinearGradient(0,0,W,H)
    grad.add_color_stop_rgba(0,.09,.18,.25,.81)
    grad.add_color_stop_rgba(1,.065,.09,.16,.92)
    cr.set_source(grad)
    cr.paint()
back.connect("draw",paint)
layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=20)
overlay.add_overlay(layout)
header=Gtk.Box(spacing=10)
title=text("控制中心","title")
header.pack_start(title,True,True,0)
close=btn("×",lambda:hide())
close.set_name("close")
header.pack_end(close,False,False,0)
layout.pack_start(header,False,False,0)
info=text("","small")
layout.pack_start(info,False,False,0)
stack=Gtk.Stack()
stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
stack.set_transition_duration(110)
layout.pack_start(stack,True,True,0)
note=text("","small")
note.set_ellipsize(3)
layout.pack_start(note,False,False,0)
def page(name):
    grid=Gtk.Grid(row_spacing=9,column_spacing=10,column_homogeneous=True)
    stack.add_named(grid,name)
    return grid
def items(grid,entries):
    for i,(label,fn,icon) in enumerate(entries):
        grid.attach(btn(label,fn,icon),i%2,i//2,1,1)
controls=page("控制中心")
items(controls,[
 ("Wi-Fi",lambda:runjob(network),"network-wireless-symbolic"),
 ("蓝牙",lambda:runjob(toggle_bt),"bluetooth-active-symbolic"),
 ("电脑操作",lambda:show_page("电脑操作"),"computer-symbolic"),
 ("电脑监看",lambda:open_monitor(),"video-display-symbolic"),
 ("打开键盘",lambda:toggle_keyboard(),"input-keyboard-symbolic"),
 ("更多",lambda:show_page("更多"),"view-more-symbolic")])
from gi.repository import Gio
keyboard=controls.get_child_at(0,2)
kb_name="org.onboard.Onboard"
kb_path="/org/onboard/Onboard/Keyboard"
kb_iface=kb_name+".Keyboard"
kb=Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION,Gio.DBusProxyFlags.DO_NOT_AUTO_START,
    None,kb_name,kb_path,kb_iface,None)
dismiss=surface("AGS Keyboard Hide")
dismiss.set_accept_focus(False)
dismiss.set_focus_on_map(False)
dismiss_button=btn("收起键盘",lambda:toggle_keyboard(True),"go-down-symbolic")
dismiss.add(dismiss_button)
dismiss.connect("size-allocate",lambda w,_:rounded(w,20))
def keyboard_label():
    if not kb.get_name_owner():
        dismiss.hide()
        keyboard.set_label("打开键盘")
        return True
    def receive_visible(proxy,result):
        try:visible=proxy.call_finish(result).unpack()[0]
        except GLib.Error:return
        keyboard.set_label("收起键盘" if visible else ("副屏输入" if streaming else "打开键盘"))
        if visible and not dismiss.get_visible():
            dismiss.move(18,482)
            dismiss.show_all()
        elif not visible and dismiss.get_visible():
            dismiss.hide()
            if streaming:GLib.timeout_add(180,restore_viewer,animation)
    kb.call("org.freedesktop.DBus.Properties.Get",GLib.Variant("(ss)",(kb_iface,"Visible")),
            Gio.DBusCallFlags.NO_AUTO_START,650,None,receive_visible)
    return True
GLib.timeout_add(900,keyboard_label)
keyboard_label()
def open_entry():
    if not streaming:return
    serial=animation
    def ready(st):
        if not streaming or serial!=animation:return
        if isinstance(st,dict) and st.get("touch_mode"):
            start_entry()
        else:
            note.set_text("请先在电脑端开启平板触控")
            keyboard.set_label("需开启触控")
    background(lambda:request("status"),ready)
gi.require_version("Pango","1.0")
gi.require_version("PangoCairo","1.0")
from gi.repository import Pango, PangoCairo

KB_L_POS=(3,411,442,371)
KB_R_POS=(825,411,450,371)
KB_PANEL_R=27
_st_ime=[False]
_st_caps=[False]
_st_sym=[False]
_kb_owns_compositor=False
_kb_win_rect={'L':KB_L_POS,'R':KB_R_POS}

SYMBOLS={"1":"!","2":"@","3":"#","4":"$","5":"%","6":"^","7":"&","8":"*","9":"(","0":")",
         "q":"-","w":"=","e":"_","r":"+","t":"~","y":"[","u":"]","i":"{","o":"}","p":"|",
         "a":"\\","s":"/","d":"'","f":"\"","g":"*","h":"#","j":"%","k":"^","l":"&",
         "z":"(","x":")","c":"<","v":">","b":"@",";":":",",":"<",".":">","/":"?","-":"_"}

_ARC_X0=46.0
_ARC_PITCH=67.0
_ARC_STAG=[0.0,0.0,12.0,23.0,18.0]
_ARC_YROW=[459.0,519.0,593.0,667.0,742.0]
_ARC_TILT=[3.5,3.5,3.0,1.5,0.0]
_ARC_BOW=[15.0,15.0,13.0,9.0,0.0]

def _arc_left(cc,r):
    x=_ARC_X0+cc*_ARC_PITCH+_ARC_STAG[r]
    t=(cc-2.5)/2.5
    y=_ARC_YROW[r]+_ARC_TILT[r]*(cc-2.5)+_ARC_BOW[r]*(t*t)
    return x,y

_ARC_ROWS_L=[
    [(0,'1',46,36,'digit'),(1,'2',46,36,'digit'),(2,'3',46,36,'digit'),(3,'4',46,36,'digit'),(4,'5',46,36,'digit'),(5,'Esc',50,36,'fn')],
    [(0,'Tab',58,56,'fn'),(1,'q',58,56,'key'),(2,'w',58,56,'key'),(3,'e',58,56,'key'),(4,'r',58,56,'key'),(5,'t',58,56,'key')],
    [(0,'英文',58,56,'fn'),(1,'a',58,56,'key'),(2,'s',58,56,'key'),(3,'d',58,56,'key'),(4,'f',58,56,'key'),(5,'g',58,56,'key')],
    [(0,'Shift',58,56,'fn'),(1,'z',58,56,'key'),(2,'x',58,56,'key'),(3,'c',58,56,'key'),(4,'v',58,56,'key'),(5,'(',54,56,'key')],
    [(0,'#+=',58,52,'fn'),(1.65,'空格',156,52,'space'),(4.85,'收起',58,52,'fn')],
]
_ARC_ROWS_R=[
    [(0,'6',46,36,'digit'),(1,'7',46,36,'digit'),(2,'8',46,36,'digit'),(3,'9',46,36,'digit'),(4,'0',46,36,'digit'),(5,'退格',50,36,'fn')],
    [(0,'y',58,56,'key'),(1,'u',58,56,'key'),(2,'i',58,56,'key'),(3,'o',58,56,'key'),(4,'p',58,56,'key'),(5,'-',54,56,'key')],
    [(0,'h',58,56,'key'),(1,'j',58,56,'key'),(2,'k',58,56,'key'),(3,'l',58,56,'key'),(4,';',58,56,'key'),(5,'回车',56,56,'accent')],
    [(0,'b',58,56,'key'),(1,'n',58,56,'key'),(2,'m',58,56,'key'),(3,',',58,56,'key'),(4,'.',58,56,'key'),(5,'/',54,56,'key')],
    [(0.35,'空格',130,52,'space'),(2.15,'←',50,52,'fn'),(3.12,'↑',50,52,'fn'),(4.09,'↓',50,52,'fn'),(5.06,'→',50,52,'fn')],
]

def _build_keys(specs,side):
    out=[]
    wx,wy,ww,wh=_kb_win_rect[side]
    arrows={'←':'left','↑':'up','↓':'down','→':'right'}
    for r,row in enumerate(specs):
        for cc,base,bw,bh,tag in row:
            if r==0:bw,bh=56,44
            if side=='L':
                cx,cy=_arc_left(cc,r)
            else:
                lcx,lcy=_arc_left(5.0-cc,r)
                cx,cy=1280.0-lcx,lcy
            x,y=cx-wx-bw/2.0,cy-wy-bh/2.0
            if tag=='digit' or (len(base)==1 and base.isascii() and base.isalnum()):
                kind,kid='char','char:'+base
            elif tag=='space':
                kind,kid='space','space'
            elif base=='英文':
                kind,kid='toggle_ime','toggle_ime'
            elif base=='Shift':
                kind,kid='toggle_caps','toggle_caps'
            elif base=='#+=':
                kind,kid='toggle_sym','toggle_sym'
            elif base=='收起':
                kind,kid='hide','hide'
            elif base in arrows:
                kind,kid='key:'+arrows[base],'key:'+arrows[base]
            elif base=='Tab':
                kind,kid='key:tab','key:tab'
            elif base=='Esc':
                kind,kid='key:esc','key:esc'
            elif base=='退格':
                kind,kid='key:back','key:back'
            elif base=='回车':
                kind,kid='key:enter','key:enter'
            else:
                kind,kid='char','char:'+base
            out.append({'base':base,'tag':tag,'kind':kind,'id':kid,
                        'x':x,'y':y,'w':float(bw),'h':float(bh)})
    return out

_kb_keys={'L':_build_keys(_ARC_ROWS_L,'L'),'R':_build_keys(_ARC_ROWS_R,'R')}
_kb_pressed=set()
_kb_counts={}
_kb_touches={'L':[],'R':[]}
_kb_pango={}

def _font(px):
    if px not in _kb_pango:
        d=Pango.FontDescription.from_string('Sans Bold')
        d.set_absolute_size(float(px)*Pango.SCALE)
        _kb_pango[px]=d
    return _kb_pango[px]

def _kb_label(k):
    kind=k['kind']
    base=k['base']
    if kind=='toggle_ime':return '拼音' if _st_ime[0] else '英文'
    if kind=='toggle_sym':return 'ABC' if _st_sym[0] else '#+='
    if kind=='space':return '空格'
    if kind=='char':
        other=SYMBOLS.get(base,base)
        if _st_sym[0]:return other
        if _st_caps[0] and base.isalpha():return base.upper()
        if _st_ime[0] and base in (',','.'):return '，' if base==',' else '。'
        return base
    return base

def _kb_active(k):
    kind=k['kind']
    return (kind=='toggle_ime' and _st_ime[0]) or (kind=='toggle_caps' and _st_caps[0]) or (kind=='toggle_sym' and _st_sym[0])

def _round_rect(cr,x,y,w,h,r):
    cr.new_sub_path()
    cr.arc(x+w-r,y+r,r,math.pi*1.5,2*math.pi)
    cr.arc(x+w-r,y+h-r,r,0,math.pi*0.5)
    cr.arc(x+r,y+h-r,r,math.pi*0.5,math.pi)
    cr.arc(x+r,y+r,r,math.pi,math.pi*1.5)
    cr.close_path()

def _kb_draw(side):
    ww,wh=_kb_win_rect[side][2],_kb_win_rect[side][3]
    def draw(widget,cr):
        # Clear previous frame, including rounded corners. Never sample our own pixels.
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(.04,.08,.14,0 if widget.get_screen().is_composited() else 1)
        cr.paint()
        cr.restore()
        grad=cairo.LinearGradient(0,0,0,wh)
        grad.add_color_stop_rgba(0,.05,.10,.18,.16)
        grad.add_color_stop_rgba(1,.07,.12,.21,.22)
        cr.set_source(grad)
        cr.paint()
        _round_rect(cr,.75,.75,ww-1.5,wh-1.5,KB_PANEL_R-1)
        cr.set_source_rgba(.60,.75,.94,.34)
        cr.set_line_width(1.4)
        cr.stroke()
        for k in _kb_keys[side]:
            x,y,w,h=k['x'],k['y'],k['w'],k['h']
            tag=k['tag']
            _round_rect(cr,x,y,w,h,12 if h<44 else 13)
            if k['id'] in _kb_pressed:
                cr.set_source_rgba(.28,.55,.84,.93)
            elif _kb_active(k):
                cr.set_source_rgba(.15,.42,.69,.88)
            elif tag=='accent':
                cr.set_source_rgba(.15,.39,.67,.88)
            elif tag in ('fn','space'):
                cr.set_source_rgba(.08,.13,.21,.94)
            elif tag=='digit':
                cr.set_source_rgba(.12,.19,.29,.94)
            else:
                cr.set_source_rgba(.11,.17,.25,.94)
            cr.fill_preserve()
            cr.set_source_rgba(.60,.73,.90,.42)
            cr.set_line_width(1.0)
            cr.stroke()
            label=_kb_label(k)
            if tag=='digit':px=18
            elif tag=='fn':px=14
            elif tag=='accent':px=16
            elif tag=='space':px=14
            elif label in ('←','↑','↓','→'):px=19
            else:px=21
            layout=PangoCairo.create_layout(cr)
            layout.set_font_description(_font(px))
            layout.set_text(label,-1)
            _,ink=layout.get_pixel_extents()
            tx=x+(w-ink.width)/2-ink.x
            ty=y+(h-ink.height)/2-ink.y
            cr.set_source_rgba(0,0,0,.7)
            cr.move_to(tx,ty+1)
            PangoCairo.show_layout(cr,layout)
            cr.set_source_rgba(.98,.99,1.0,1.0)
            cr.move_to(tx,ty)
            PangoCairo.show_layout(cr,layout)
        return True
    return draw

def keys_open():
    return entry_win.get_visible() or entry_r.get_visible()

def position_keys():
    for w,(x,y,ww,wh) in ((entry_win,KB_L_POS),(entry_r,KB_R_POS)):
        w.move(x,y)
        w.resize(ww,wh)
        rounded(w,KB_PANEL_R)
    return False

def _kb_composite(enable):
    # The video receiver owns the session preference. Borrow it only while typing.
    global _kb_owns_compositor
    args=('xfconf-query','-c','xfwm4','-p','/general/use_compositing')
    try:
        if enable and not _kb_owns_compositor and command(*args)=='false':
            command(*args,'-s','true')
            _kb_owns_compositor=True
        elif not enable and _kb_owns_compositor:
            if streaming and pathlib.Path('/run/user/10000/usb-display/compositor.orig').exists():
                command(*args,'-s','false')
            _kb_owns_compositor=False
    except (OSError,subprocess.SubprocessError) as exc:
        print('keyboard compositor:',exc,file=sys.stderr,flush=True)

def _kb_clear_touches(side=None):
    sides=[side] if side else ['L','R']
    for s in sides:
        for _,_,kid in _kb_touches[s]:
            _kb_counts[kid]=_kb_counts.get(kid,1)-1
            if _kb_counts[kid]<=0:
                _kb_counts.pop(kid,None)
                _kb_pressed.discard(kid)
        _kb_touches[s]=[]
    if side is None:_kb_pressed.clear()
    kb_da['L'].queue_draw()
    kb_da['R'].queue_draw()

def _kb_activate(k):
    global streaming
    kind=k['kind']
    if kind=='char':
        ch=_kb_label(k)
        type_char(ch)
    elif kind.startswith('key:'):
        send_key(kind[4:])
    elif kind=='toggle_ime':
        _st_ime[0]=not _st_ime[0]
        send_key('ime:cn' if _st_ime[0] else 'ime:en')
        _st_caps[0]=False
    elif kind=='toggle_caps':
        _st_caps[0]=not _st_caps[0]
    elif kind=='toggle_sym':
        _st_sym[0]=not _st_sym[0]
    elif kind=='space':
        type_char(' ')
    elif kind=='hide':
        hide()
        return
    kb_da['L'].queue_draw()
    kb_da['R'].queue_draw()

def _kb_hit(side,x,y):
    for k in _kb_keys[side]:
        if k['x']<=x<=k['x']+k['w'] and k['y']<=y<=k['y']+k['h']:
            return k
    return None

def _kb_pressed_cb(side,g,n_press,x,y):
    k=_kb_hit(side,x,y)
    if not k:return
    _kb_touches[side].append((x,y,k['id']))
    kid=k['id']
    _kb_counts[kid]=_kb_counts.get(kid,0)+1
    if _kb_counts[kid]==1:
        _kb_pressed.add(kid)
        _kb_activate(k)
    kb_da[side].queue_draw()

def _kb_released_cb(side,g,n_press,x,y):
    ts=_kb_touches[side]
    if not ts:return
    idx=min(range(len(ts)),key=lambda i:(ts[i][0]-x)**2+(ts[i][1]-y)**2)
    _,_,kid=ts.pop(idx)
    _kb_counts[kid]=_kb_counts.get(kid,1)-1
    if _kb_counts[kid]<=0:
        _kb_counts.pop(kid,None)
        _kb_pressed.discard(kid)
    kb_da[side].queue_draw()

def start_entry():
    panel.hide()
    ball.hide()
    flag.write_text("2")
    spawn("busctl","--user","call",kb_name,kb_path,kb_iface,"Hide")
    dismiss.hide()
    _kb_composite(True)
    position_keys()
    entry_win.show_all()
    entry_r.show_all()
    position_keys()
    GLib.timeout_add(150,position_keys)

def send_key(key):
    if not streaming or not keys_open():return
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as pipe:
            pipe.settimeout(.1)
            pipe.sendto(("@"+key).encode(),chr(0)+"ags-entry-10000")
    except OSError:
        note.set_text("请开启电脑端触控")

def type_char(ch):
    if _st_ime[0] and ch.isascii() and (ch.islower() or ch.isdigit()):
        send_key('cn:'+ch)
    elif _st_ime[0] and ch==" ":
        send_key("space")
    else:
        send_key("text:"+ch)
    _st_caps[0]=False

def input_key(widget,event):
    name=Gdk.keyval_name(event.keyval)
    key={"BackSpace":"back","Delete":"delete","Return":"enter","KP_Enter":"enter",
         "Left":"left","Right":"right","Up":"up","Down":"down","Tab":"tab"}.get(name)
    if name=="Escape":hide();return True
    if key:send_key(key);return True
    if event.state & (Gdk.ModifierType.CONTROL_MASK|Gdk.ModifierType.MOD1_MASK):return True
    code=Gdk.keyval_to_unicode(event.keyval)
    if code and chr(code).isprintable():
        ch=chr(code)
        if _st_caps[0] and ch.isalpha():
            ch=ch.upper()
            _st_caps[0]=False
        type_char(ch)
        kb_da['L'].queue_draw()
        kb_da['R'].queue_draw()
    return True

kb_da={}
# GTK3 widgets do not own their gesture controllers. Keep both alive.
kb_gestures={}
for name,side in (("AGS Text","L"),("AGS Text R","R")):
    w=surface(name)
    w.set_type_hint(Gdk.WindowTypeHint.DIALOG)
    visual=w.get_screen().get_rgba_visual()
    if visual:w.set_visual(visual)
    w.set_app_paintable(True)
    w.connect("composited-changed",lambda win:win.queue_draw())
    w.set_accept_focus(False)
    w.set_focus_on_map(False)
    w.connect("size-allocate",lambda win,_:rounded(win,KB_PANEL_R))
    da=Gtk.DrawingArea()
    da.set_size_request(KB_L_POS[2] if side=='L' else KB_R_POS[2],KB_L_POS[3])
    da.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.BUTTON_RELEASE_MASK|Gdk.EventMask.TOUCH_MASK)
    da.connect("draw",_kb_draw(side))
    w.add(da)
    g=Gtk.GestureMultiPress.new(da)
    kb_gestures[side]=g
    g.set_button(0)
    g.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    g.connect("pressed",lambda gest,np,x,y,s=side:_kb_pressed_cb(s,gest,np,x,y))
    g.connect("released",lambda gest,np,x,y,s=side:_kb_released_cb(s,gest,np,x,y))
    w.connect("focus-out-event",lambda win,e,s=side:(_kb_clear_touches(s),False)[1])
    w.connect("delete-event",lambda *_:(hide(),True)[1])
    w.connect("key-press-event",input_key)
    kb_da[side]=da
    if side=="L":entry_win=w
    else:entry_r=w

def toggle_keyboard(hide_only=False):
    if keys_open():hide();return
    if streaming and not hide_only:
        open_entry()
        return
    keyboard.set_sensitive(False)
    def work():
        if hide_only:method="Hide"
        elif not kb.get_name_owner():
            spawn("onboard")
            for _ in range(40):
                time.sleep(.1)
                if kb.get_name_owner():break
            method="Show"
        else:
            method="ToggleVisible"
        command("busctl","--user","call",kb_name,kb_path,kb_iface,method)
        return True
    def done(result):
        keyboard.set_sensitive(True)
        keyboard_label()
        if result is True:hide()
        else:note.set_text("键盘未响应，请重试")
    background(work,done)
def slider(row,name,minimum,initial,callback):
    caption=text(f"{name}    {initial}%","small")
    controls.attach(caption,0,row,2,1)
    scale=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,minimum,100,1)
    scale.set_draw_value(False)
    scale.set_value(initial)
    pending=[0]
    def change(_):
        caption.set_text(f"{name}    {round(scale.get_value())}%")
        if pending[0]:GLib.source_remove(pending[0])
        def flush():
            pending[0]=0
            callback(round(scale.get_value()))
            return False
        pending[0]=GLib.timeout_add(65,flush)
    scale.connect("value-changed",change)
    controls.attach(scale,0,row+1,2,1)
    return scale
def level():return round(int(next(pathlib.Path('/sys/class/backlight').glob('*/brightness')).read_text())*100/255)
light=slider(3,"屏幕亮度",8,level(),lambda n:spawn("brightnessctl","set",f"{n}%"))
import re
def volume():
    try:return int(re.search(r"(\d+)%",command("pactl","get-sink-volume","@DEFAULT_SINK@")).group(1))
    except Exception:return 40
sound=slider(5,"音量",0,volume(),lambda n:spawn("pactl","set-sink-volume","@DEFAULT_SINK@",f"{n}%"))
usb=btn("连接电脑",lambda:invoke("stop" if streaming else "start"),"video-display-symbolic")
usb.set_name("primary")
controls.attach(usb,0,7,2,1)
pref=pathlib.Path.home()/".config"/"ags-appearance"
mode=pref.read_text().strip() if pref.exists() else "深色"
applied=None
def appearance(new=None):
    global mode,applied
    if new:
        mode=new
        pref.write_text(mode)
        show_page("更多")
    dark=mode=="深色" or (mode=="自动" and not 7<=time.localtime().tm_hour<19)
    name="Adwaita-dark" if dark else "Adwaita"
    if applied!=name:
        spawn("xfconf-query","-c","xsettings","-p","/Net/ThemeName","-s",name)
        applied=name
    return True
appearance()
GLib.timeout_add_seconds(60,appearance)
theme=page("系统外观")
items(theme,[(label,lambda k=label:appearance(k),None) for label in ("明亮","深色","自动")]+[("返回",lambda:show_page("更多"),None)])
theme.attach(text("自动模式在 07:00 至 19:00 使用明亮主题","small"),0,2,2,1)
more=page("更多")
items(more,[
 ("网络设置",lambda:spawn("nm-connection-editor"),None),
 ("蓝牙设备",lambda:spawn("blueman-manager"),None),
 ("节能亮度",lambda:light.set_value(min(18,light.get_value())),None),
 ("系统外观",lambda:show_page("系统外观"),None),
 ("重启",lambda:confirm("reboot"),None),("关机",lambda:confirm("poweroff"),None),
 ("重新连接",lambda:invoke("reconnect"),None),("返回",lambda:show_page("控制中心"),None)])
ctl=str(pathlib.Path.home()/".local/bin/ags-ctl")
def diagnose():
    show_page("系统体检")
    background(lambda:command(ctl,"doctor"),health.set_text)
more.attach(btn("系统体检",diagnose),0,4,1,1)
more.attach(btn("自定义快捷",lambda:show_page("自定义快捷")),1,4,1,1)
diag=page("系统体检")
health=text("正在检查…")
health.set_line_wrap(True)
health.set_max_width_chars(31)
diag.attach(health,0,0,2,1)
diag.attach(btn("刷新",diagnose),0,1,1,1)
diag.attach(btn("返回",lambda:show_page("更多")),1,1,1,1)
custom=page("自定义快捷")
def shortcuts():
    for child in custom.get_children():custom.remove(child)
    try:
        cfg=json.loads((pathlib.Path.home()/".config/ags-shortcuts.json").read_text())
        if not isinstance(cfg,dict):raise ValueError()
        def launch(k):
            hide()
            spawn(ctl,"run",k)
        items(custom,[(k[:8],lambda key=k:launch(key),None) for k in list(cfg)[:8]])
    except (ValueError,OSError):
        custom.attach(text("请检查快捷操作配置"),0,0,2,1)
    custom.attach(btn("返回",lambda:show_page("更多")),0,4,2,1)
    custom.show_all()
pc=page("电脑操作")
items(pc,[(name,lambda k=k:invoke("action/"+k),None) for name,k in
    [("PhoneBox","phonebox"),("任务管理器","task_manager"),("播放 · 暂停","play_pause"),("静音","mute"),
     ("上一首","previous"),("下一首","next"),("音量 −","volume_down"),("音量 +","volume_up")]]+
     [("全屏鼠标",lambda:runjob(toggle_edge),None),("返回",lambda:show_page("控制中心"),None)])
dashboard=None
def open_monitor():
    global dashboard,animation
    if dashboard is None:
        from tablet_dashboard import Dashboard
        dashboard=Dashboard(request,background,hide,BAT)
    if dashboard.win.get_visible():
        hide()
        return
    animation+=1
    flag.write_text("1")
    ball.hide()
    panel.hide()
    dashboard.show()

def show_page(name):
    if name=="自定义快捷":shortcuts()
    title.set_text(name)
    note.set_text(("当前外观    "+mode) if name=="系统外观" else "滑动标题栏收起")
    stack.set_visible_child_name(name)
ball=surface("AGS Orb")
ball.set_accept_focus(False)
ball.set_focus_on_map(False)
def independent_keys():
    try:return '@ags-fullkeys-'+str(__import__('os').getuid()) in pathlib.Path('/proc/net/unix').read_text()
    except OSError:return False
def sync_orb():
    visible=not (panel.get_visible() or keys_open() or
                 (dashboard and dashboard.win.get_visible()) or independent_keys())
    if not visible:
        if ball.get_visible():ball.hide()
        return
    if not ball.get_visible() or not ball.get_mapped():
        ball.move(Gdk.Screen.width()-65,85)
        ball.show_all()
        ball.queue_draw()
    if streaming and ball.get_window():ball.get_window().raise_()
orb=btn("",lambda:open_panel(),"open-menu-symbolic")
orb.set_name("orb")
orb.set_size_request(54,54)
ball.add(orb)
streaming=False
last_viewer_pid=0
animation=0
flag=pathlib.Path("/run/user/10000/ags-panel")
local_flag=pathlib.Path("/run/user/10000/ags-local-app")
def restore_viewer(serial):
    # XFWM may restore focus but leave its panels above the fullscreen SDL window.
    if serial!=animation or not streaming or dismiss.get_visible():
        return False
    expected="1" if panel.get_visible() else "0"
    def repair():
        if local_flag.exists():return
        state=json.loads(pathlib.Path("/run/user/10000/usb-display/receiver.state").read_text())
        pid=int(state.get("pid",0))
        if pid<=0 or state.get("state") not in ("streaming","holding"):return
        viewer=command("xdotool","search","--onlyvisible","--all","--pid",str(pid),"--class","^view_sync$")
        if not viewer.isdecimal():return
        if "_NET_WM_STATE_FULLSCREEN" not in command("xprop","-id",viewer,"_NET_WM_STATE"):return
        stack=[int(x,16) for x in re.findall(r"0x[0-9a-fA-F]+",command("xprop","-root","_NET_CLIENT_LIST_STACKING"))]
        if int(viewer) not in stack:return
        docks=command("xdotool","search","--onlyvisible","--class","^Xfce4-panel$").split()
        if not any(int(x) in stack[stack.index(int(viewer))+1:] for x in docks):return
        if animation!=serial or flag.read_text()!=expected:return
        command("xdotool","windowraise",viewer)
        GLib.idle_add(sync_orb)
    background(repair,lambda _:None)
    return False

def hide():
    global animation
    animation+=1
    if dashboard is not None:dashboard.hide()
    if keys_open():
        _st_caps[0]=False
        _st_sym[0]=False
        _st_ime[0]=False
        _kb_clear_touches()
        entry_win.hide()
        entry_r.hide()
        _kb_composite(False)
        spawn("busctl","--user","call",kb_name,kb_path,kb_iface,"Hide")
    flag.write_text("0")
    panel.hide()
    sync_orb()
    if streaming:GLib.timeout_add(180,restore_viewer,animation)
def open_panel(name="控制中心"):
    global frost,animation
    if keys_open():hide()
    if dashboard is not None:dashboard.hide()
    if panel.get_visible() and name=="控制中心":
        hide()
        return
    animation+=1
    serial=animation
    flag.write_text("1")
    ball.hide()
    x=Gdk.Screen.width()-W-14
    y=62
    bg=Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(),x,y,W,H)
    frost=bg.scale_simple(23,34,GdkPixbuf.InterpType.BILINEAR) if bg else None
    note.set_text("向右滑动收起")
    panel.set_accept_focus(not streaming)
    panel.move(x+48,y-36)
    panel.show_all()
    panel.present()
    show_page(name)
    rounded(panel,26)
    update()
    start=time.monotonic()
    def tick():
        if serial!=animation:return False
        t=min(1,(time.monotonic()-start)/.16)
        panel.move(x+round(48*(1-t)**3),y-round(36*(1-t)**3))
        return t<1
    GLib.timeout_add(16,tick)
    if streaming:GLib.timeout_add(180,restore_viewer,serial)
panel.connect("delete-event",lambda *_:(hide(),True)[1])
panel.connect("key-press-event",lambda _,e:(hide(),True)[1] if e.keyval==Gdk.KEY_Escape else False)
ball.connect("size-allocate",lambda w,_:rounded(w,27))
def swipe(widget,callback):
    drag=Gtk.GestureDrag.new(widget)
    drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    def end(_,dx,dy):
        if dx>65 or dy>48:callback(dx,dy)
    drag.connect("drag-end",end)
    return drag
gestures=[swipe(orb,lambda x,y:open_panel() if not panel.get_visible() else None),
          swipe(header,lambda x,y:hide()),swipe(back,lambda x,y:hide())]
local_check_busy=False
def check_local_mode():
    # Local app (e.g. Firefox) is in front of a still-running stream. Return to
    # fullscreen viewer only when the user activates viewer or desktop.
    if not streaming or not local_flag.exists() or panel.get_visible():
        return
    act=command("xprop","-root","_NET_ACTIVE_WINDOW")
    m=re.search(r"0x[0-9a-fA-F]+",act)
    aw=int(m.group(0),16) if m else 0
    state=json.loads(pathlib.Path("/run/user/10000/usb-display/receiver.state").read_text())
    pid=int(state.get("pid",0))
    if pid<=0:return
    viewer=command("xdotool","search","--onlyvisible","--all","--pid",str(pid),"--class","^view_sync$").split()
    vwid=int(viewer[0]) if viewer else 0
    back=False
    if aw and aw==vwid:
        back=True
    elif aw:
        back="xfdesktop" in command("xprop","-id",str(aw),"WM_CLASS").lower()
    if back:
        local_flag.unlink(missing_ok=True)
        if vwid:
            command("xdotool","windowstate","--add","FULLSCREEN",str(vwid))
        command("busctl","--user","call","org.onboard.Onboard","/org/onboard/Onboard/Keyboard",
                "org.onboard.Onboard.Keyboard","Hide")
        GLib.timeout_add(350,restore_viewer,animation)
    elif vwid and "_NET_WM_STATE_FULLSCREEN" in command("xprop","-id",str(vwid),"_NET_WM_STATE"):
        command("xdotool","windowstate","--remove","FULLSCREEN",str(vwid))

edge_shown=EDGE_HIDDEN.exists() and bool(EDGE_HIDDEN.read_text().strip())
def sync_edge_panels(live):
    global edge_shown
    # XFWM can stack its docks above a fullscreen client even after windowraise.
    # Use the existing receiver recovery list in both viewer modes.
    on=live and not local_flag.exists()
    if EDGE_FLAG.exists() and EDGE_FLAG.read_text().strip()=="1" and not leased():
        EDGE_FLAG.write_text("0")
    if on==edge_shown:return
    edge_shown=on
    if on:
        wins=[]
        for args in (("--onlyvisible","--class","^xfce4-panel$"),):
            try:wins+=command("xdotool","search",*args).split()
            except Exception:pass
        EDGE_HIDDEN.write_text(" ".join(wins))
        for w in wins:
            try:command("xdotool","windowunmap",w)
            except Exception:pass
        command("busctl","--user","call","org.onboard.Onboard","/org/onboard/Onboard/Keyboard",
                "org.onboard.Onboard.Keyboard","Hide")
    else:
        for w in (EDGE_HIDDEN.read_text().split() if EDGE_HIDDEN.exists() else []):
            try:command("xdotool","windowmap",w)
            except Exception:pass
        EDGE_HIDDEN.write_text("")
        if streaming:GLib.timeout_add(300,restore_viewer,animation)

from collections import deque
current_samples=deque(maxlen=15)
def power_hint():
    try:
        ma=int((BAT/"current_now").read_text())//1000
        level=(BAT/"capacity").read_text().strip()
        current_samples.append(ma)
        draining=len(current_samples)==15 and max(current_samples)<-30
        return f"电量 {level}%   {ma:+} mA"+("  持续净放电" if draining else "")
    except (ValueError,OSError):return "电池数据暂缺"
def update():
    power=power_hint()
    global streaming,last_viewer_pid,animation
    try:state=json.loads(pathlib.Path("/run/user/10000/usb-display/receiver.state").read_text())
    except Exception:state={}
    live=state.get("state") in ("streaming","holding")
    try:pid=int(state.get("pid",0)) if live else 0
    except Exception:pid=0
    if streaming!=live:
        streaming=live
        last_viewer_pid=pid
        usb.set_label("断开副屏" if live else "连接电脑")
        hide()
        ball.queue_draw()
    elif live and pid>0 and last_viewer_pid and pid!=last_viewer_pid:
        # view_sync was replaced while streaming stayed True: XFCE panels may cover it again.
        last_viewer_pid=pid
        animation+=1
        GLib.timeout_add(400,restore_viewer,animation)
    try:sync_edge_panels(live and abs(time.time()-state.get("time",0))<9)
    except Exception as exc:print("Panel restore:",exc,flush=True)
    if not live and local_flag.exists():
        try:local_flag.unlink()
        except OSError:pass
    elif live and local_flag.exists():
        global local_check_busy
        if not local_check_busy:
            local_check_busy=True
            def local_done(_):
                global local_check_busy
                local_check_busy=False
            background(check_local_mode,local_done)
    sync_orb()
    if panel.get_visible():
        if live and "frames" in state and keyboard.get_label()!="需开启触控":
            note.set_text(f"{state.get('fps',0):.1f} fps   ·   跳过 {state.get('skipped',0)} 帧   ·   {state.get('mbps',0):.1f} Mbps")
        info.set_text(time.strftime("%H:%M")+"   "+power+"   "+("USB 副屏" if streaming else "本机桌面"))
    return True
def dispatch(key):
    if key=="keys-open":hide()
    elif key=="keys-closed":sync_orb()
    elif key=="entry":open_entry()
    elif key=="hide":hide()
    elif key=="usb":
        if not panel.get_visible():open_panel()
        invoke("stop" if streaming else "start")
    elif key=="doctor":
        open_panel("系统体检")
        diagnose()
    elif key=="theme":open_panel("系统外观")
    elif key=="monitor":open_monitor()
    elif key=="open":open_panel()
    elif key in ("start","stop","reconnect"):invoke(key)
def receive(*_):
    dispatch(channel.recv(64).decode())
    return True
GLib.io_add_watch(channel.fileno(),GLib.IO_IN,receive)
GLib.timeout_add_seconds(2,update)
hide()
update()
if action!="background":
    dispatch(action)
    update()
# Release the temporary compositor setting on orderly shutdown or service restart.
import signal
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,Gtk.main_quit)
try:
    Gtk.main()
finally:
    _kb_composite(False)
