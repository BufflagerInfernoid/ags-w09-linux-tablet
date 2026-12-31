"""Interactive smoke check using only a disposable MTT input field."""
import tkinter as tk, ctypes as c, subprocess as sp, time
from ags_ssh import ssh_base
import ags_text,win32_display as wd
from ags_release import api
def tablet(cmd):
    return sp.check_output(ssh_base()+['export DISPLAY=:0; '+cmd],timeout=6).decode().strip()
def test():
    v=wd.vdd_screen()
    assert v[3] and not v[2]&4 and api()['touch_mode']
    x,y,w,h,_=v[3]
    assert x>=0 and y>=0
    root=tk.Tk()
    root.withdraw()
    root.title('AGS test')
    root.geometry(f'440x160+{x+150}+{y+120}')
    tk.Label(root,text='USB keyboard test',font=('Segoe UI',14)).pack()
    field=tk.Entry(root,font=('Segoe UI',16))
    field.pack()
    root.deiconify()
    root.update()
    field.focus_force()
    root.update()
    root.attributes("-topmost",True)
    root.lift()
    root.update()
    own=wd.u.GetAncestor(field.winfo_id(),2)
    wd.u.SetForegroundWindow(own)
    field.focus_force()
    for _ in range(8):root.update();time.sleep(.05)
    print("foreground",wd.u.GetForegroundWindow(),"virtual",v[0])
    if ags_text.focused()!=own:
        from ctypes import wintypes as W
        pt=W.POINT(field.winfo_rootx()+20,field.winfo_rooty()+10)
        if wd.u.GetAncestor(wd.u.WindowFromPoint(pt),2)==own and x<=pt.x<x+w and y<=pt.y<y+h:
            saved=W.POINT()
            wd.u.GetCursorPos(c.byref(saved))
            wd.u.SetCursorPos(pt.x,pt.y)
            if wd.u.GetAncestor(wd.u.WindowFromPoint(pt),2)==own:
                wd.u.mouse_event(2,0,0,0,0)
                wd.u.mouse_event(4,0,0,0,0)
            wd.u.SetCursorPos(saved.x,saved.y)
            for _ in range(6):root.update();time.sleep(.04)
    print("own",own,"fg",ags_text.focused(),"pos",root.winfo_rootx(),root.winfo_rooty(),field.focus_get()==field)
    try:
        assert ags_text.focused()==own and own and field.focus_get()==field
        print(tablet('python3 ~/venus60/v2/tablet_control.py entry; sleep .8; cat /run/user/10000/ags-panel'))
        assert tablet('cat /run/user/10000/ags-panel')=='2'
        assert ags_text.focused()==own and field.focus_get()==field
        tablet('xdotool type --delay 65 AGS42; sleep .3; xdotool search --onlyvisible --name "^AGS Text$" getwindowgeometry')
        print(tablet('xdotool search --onlyvisible --name "^AGS Text$" getwindowgeometry'))
        for i in range(60):
            root.update()
            if field.get()=='AGS42':break
            time.sleep(.03)
        assert field.get()=='AGS42'
        for stroke,expected in [('BackSpace','AGS4'),('Left Delete','AGS'),('BackSpace','AG')]:
            assert ags_text.focused()==own
            tablet('xdotool key --delay 120 '+stroke)
            for _ in range(50):
                root.update()
                if field.get()==expected:break
                time.sleep(.03)
            assert field.get()==expected,stroke
            print(stroke,'ok')
        print('test field matched',True)
    finally:
        tablet('~/.local/bin/ags-ctl hide')
        root.destroy()
if __name__=='__main__':test()
