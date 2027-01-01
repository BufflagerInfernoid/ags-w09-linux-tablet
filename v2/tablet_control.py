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
KB_W,KH_ROW,KB_MARGIN,KSP=444,50,8,6
KB_IN=KB_W-2*KB_MARGIN
KB_H=5*KH_ROW+4*KSP+2*KB_MARGIN

def keys_open():
    return entry_win.get_visible() or entry_r.get_visible()

def position_keys():
    sw=Gdk.Screen.width()
    sh=Gdk.Screen.height()
    y=max(0,sh-KB_H-2)
    entry_win.resize(KB_W,KB_H)
    entry_win.move(2,y)
    entry_r.resize(KB_W,KB_H)
    entry_r.move(sw-2-KB_W,y)
    return False

def start_entry():
    panel.hide()
    ball.hide()
    flag.write_text("2")
    spawn("busctl","--user","call",kb_name,kb_path,kb_iface,"Hide")
    dismiss.hide()
    position_keys()
    entry_win.show_all()
    entry_r.show_all()
    position_keys()
    entry_win.present()
    GLib.timeout_add(150,position_keys)
    def refocus():
        if keys_open() and not panel.get_visible():
            entry_win.get_window().focus(Gdk.CURRENT_TIME)
        return False
    GLib.timeout_add(450,refocus)

def send_key(key):
    if not streaming or not keys_open():return
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as pipe:
            pipe.settimeout(.1)
            pipe.sendto(("@"+key).encode(),chr(0)+"ags-entry-10000")
    except OSError:
        space.set_label("请开启电脑端触控")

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
        if caps.get_active() and ch.isalpha():
            ch=ch.upper()
            caps.set_active(False)
        if ime.get_active() and ch==' ':send_key("space")
        elif ime.get_active() and ch.isascii() and ch.isalnum():send_key(ch)
        else:send_key("text:"+ch)
    return True

rgba=Gdk.Screen.get_default().get_rgba_visual()
for name in ("AGS Text","AGS Text R"):
    w=surface(name)
    w.set_type_hint(Gdk.WindowTypeHint.DIALOG)
    w.set_name("usbkeys")
    if rgba is not None:w.set_visual(rgba)
    if name=="AGS Text":entry_win=w
    else:entry_r=w

keys_css=Gtk.CssProvider()
keys_css.load_from_data(b"""
#usbkeys {background-color:rgba(16,23,35,0.52);border-radius:14px}
#usbkeys button {background-color:rgba(54,70,94,0.80);border:1px solid rgba(255,255,255,0.08);border-radius:10px;min-height:0;min-width:0;padding:0;box-shadow:none}
#usbkeys label {font:21px sans-serif;color:#f4f7ff}
#usbkeys .function {background-color:rgba(36,49,69,0.84)}
#usbkeys .function label {font:17px sans-serif;color:#d8e5fa}
#usbkeys .compact label {font:14px sans-serif}
#usbkeys .accent, #usbkeys button:checked {background-color:rgba(35,93,149,0.92)}
#usbkeys button:active {background-color:rgba(71,148,193,0.95)}
""")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),keys_css,810)

deck_l=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=KSP,margin=KB_MARGIN)
deck_r=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=KSP,margin=KB_MARGIN)
entry_win.add(deck_l)
entry_r.add(deck_r)
letters=[]
SYMBOLS={"1":"!","2":"@","3":"#","4":"$","5":"%","6":"^","7":"&","8":"*","9":"(","0":")",
         "q":"-","w":"=","e":"_","r":"+","t":"~","y":"[","u":"]","i":"{","o":"}","p":"|",
         "a":"\\","s":"/","d":"'","f":"\"","g":"*","h":"#","j":"%","k":"^","l":"&",
         "z":"(","x":")","c":"<","v":">","b":"@",";":":",",":"<",".":">","/":"?","-":"_"}

def G(label,x,w,style="",kind=None,val=None):
    return (label,x,w,style,kind,val)

def letters_row(text,x0,w=59,pitch=65):
    return [G(ch,x0+i*pitch,w,"","char",SYMBOLS.get(ch,ch)) for i,ch in enumerate(text)]

def add_grid_row(box,specs,h=KH_ROW):
    row=Gtk.Fixed()
    row.set_size_request(KB_IN,h)
    box.pack_start(row,False,False,0)
    made=[]
    for label,x,w,style,kind,val in specs:
        b=Gtk.ToggleButton(label=label) if kind=="toggle" else Gtk.Button(label=label)
        b.set_can_focus(False)
        b.set_size_request(w,h)
        for cls in style.split():
            b.get_style_context().add_class(cls)
        if kind=="char":
            other=val if val is not None else label
            letters.append((b,label,other))
            b.connect("clicked",lambda btn:type_char(btn.get_label()))
        elif kind=="key":
            b.connect("clicked",lambda _,k=val:send_key(k))
        elif kind=="fn":
            b.connect("clicked",lambda _,fn=val:fn())
        row.put(b,x,0)
        made.append(b)
    return made

def type_char(ch):
    if ime.get_active() and ch.isascii() and ch.isalnum() and not ch.isupper():
        send_key(ch)
    elif ime.get_active() and ch==" ":send_key("space")
    else:send_key("text:"+ch)
    if caps.get_active():caps.set_active(False)

add_grid_row(deck_l,letters_row("12345",16)+[G("Esc",341,87,"function","key","esc")])
add_grid_row(deck_l,[G("Tab",0,43,"function compact","key","tab")]+letters_row("qwert",49))
ime=add_grid_row(deck_l,[G("英文",0,59,"function compact","toggle")]+letters_row("asdfg",65))[0]
caps=add_grid_row(deck_l,[G("⇧",0,92,"function","toggle")]+letters_row("zxcv",98))[0]
row4_l=add_grid_row(deck_l,[G("#+=",0,92,"function","toggle"),G("空格",98,330,"","fn",lambda:type_char(" "))])
symbols=row4_l[0]
space=row4_l[1]

add_grid_row(deck_r,letters_row("67890",0)+[G("退格",328,100,"function","key","back")])
add_grid_row(deck_r,letters_row("yuiop",32)+[G("-",357,71,"","char","_")])
add_grid_row(deck_r,letters_row("hjkl;",49)+[G("回车",374,54,"accent compact","key","enter")])
add_grid_row(deck_r,letters_row("bnm,./",16))
row4_r=add_grid_row(deck_r,[
    G("空格",0,148,"","fn",lambda:type_char(" ")),
    G("←",154,64,"function","key","left"),
    G("↑",224,64,"function","key","up"),
    G("↓",294,64,"function","key","down"),
    G("→",364,64,"function","key","right"),
])
space_r=row4_r[0]

def redraw_keys(*_):
    for b,ch,other in letters:
        if symbols.get_active():label=other
        elif caps.get_active():label=ch.upper() if ch.isalpha() else {",": "<",".":">","/":"?","-":"_"}.get(ch,other)
        elif ime.get_active():label="，" if ch=="," else "。" if ch=="." else ch
        else:label=ch
        b.set_label(label)
    symbols.set_label("ABC" if symbols.get_active() else "#+=")
    space.set_label("空格选字" if ime.get_active() else "空格")
    space_r.set_label("空格选字" if ime.get_active() else "空格")
    ime.set_label("拼音" if ime.get_active() else "英文")
ime.connect("toggled",redraw_keys)
caps.connect("toggled",redraw_keys)
symbols.connect("toggled",redraw_keys)
redraw_keys()
for w in (entry_win,entry_r):
    w.connect("delete-event",lambda *_:(hide(),True)[1])
    w.connect("key-press-event",input_key)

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
        caps.set_active(False)
        symbols.set_active(False)
        space.set_label("空格")
        entry_win.hide()
        entry_r.hide()
        ime.set_active(False)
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
Gtk.main()
