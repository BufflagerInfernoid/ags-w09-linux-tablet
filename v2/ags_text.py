"""Explicit one-shot text input to a foreground application on MTT only."""
import ctypes as c
from ctypes import wintypes as W
import win32_display as wd

class Key(c.Structure):
    _fields_=[('vk',W.WORD),('scan',W.WORD),('flags',W.DWORD),('time',W.DWORD),('extra',c.c_size_t)]
class Data(c.Union):
    _fields_=[('key',Key),('pad',c.c_byte*(32 if c.sizeof(c.c_void_p)==8 else 24))]
class Event(c.Structure):
    _fields_=[('kind',W.DWORD),('data',Data)]

def focused():
    # Foreground app on any monitor (main or VDD), excluding desktop shell windows.
    u=wd.u
    u.GetForegroundWindow.restype=W.HWND
    hwnd=u.GetForegroundWindow()
    if not hwnd:return None
    h=W.HWND(hwnd)
    name=c.create_unicode_buffer(128)
    u.GetClassNameW(h,name,128)
    if name.value.lower() in ('progman','workerw','shell_traywnd','shell_secondarytraywnd'):return None
    return hwnd

def deliver(text):
    if not text or len(text)>200 or not all(ch.isprintable() for ch in text):return False
    h=focused()
    if not h:return False
    data=text.encode("utf-16-le")
    events=[Event(1,Data(key=Key(0,unit,f,0,0))) for unit in (W.WORD*(len(data)//2)).from_buffer_copy(data) for f in (4,6)]
    if wd.u.GetForegroundWindow()!=h:return False
    return wd.u.SendInput(len(events),(Event*len(events))(*events),c.sizeof(Event))==len(events)

def select_ime(chinese):
    """Use the focused control's IME window. Never toggle Shift blindly."""
    h=focused()
    if not h:return False
    u=wd.u
    class Info(c.Structure):
        _fields_=[("size",W.DWORD),("flags",W.DWORD),
                  ("active",W.HWND),("focus",W.HWND),("capture",W.HWND),
                  ("menu",W.HWND),("move",W.HWND),("caret",W.HWND),("rect",W.RECT)]
    info=Info()
    info.size=c.sizeof(info)
    target=(info.focus if u.GetGUIThreadInfo(0,c.byref(info)) else None) or h
    get_ime=c.windll.imm32.ImmGetDefaultIMEWnd
    get_ime.argtypes=[W.HWND]
    get_ime.restype=W.HWND
    ime=get_ime(target)
    if not ime:return False
    def control(op,value=0):
        result=c.c_size_t()
        if u.GetForegroundWindow()!=h:return None
        if not u.SendMessageTimeoutW(W.HWND(ime),0x0283,op,value,2,150,c.byref(result)):
            return None
        return result.value
    # WM_IME_CONTROL: preserve unrelated conversion bits and check readback.
    if chinese and control(5)==0:control(6,1)
    mode=control(1)
    if mode is None:return False
    desired=(mode|1) if chinese else (mode&~1)
    if desired!=mode:control(2,desired)
    actual=control(1)
    return actual is not None and bool(actual&1)==chinese and (not chinese or control(5)==1)

def input_packet(packet):
    if not packet.startswith('@'):
        return False
    if packet.startswith('@text:'):
        return deliver(packet[6:])
    if packet in ('@ime:en','@ime:cn'):
        input_packet.cn_target=None
        return select_ime(packet=='@ime:cn')
    if packet.startswith('@cn:'):
        name=packet[4:]
        if len(name)!=1 or name not in 'abcdefghijklmnopqrstuvwxyz0123456789':return False
        # Reapply once on focus change. Never interrupt an active composition.
        target=focused()
        if not target:return False
        if getattr(input_packet,'cn_target',None)!=target:
            if select_ime(True):input_packet.cn_target=target
        if focused()!=target:return False
    else:
        name=packet[1:]
    allowed={'back':8,'delete':46,'enter':13,'left':37,'right':39,'up':38,'down':40,'esc':27,'tab':9,'shift':0x10,'space':32,'home':36,'end':35,'pgup':33,'pgdn':34}
    vk=allowed.get(name)
    if len(name)==1 and name.isascii() and name.isalnum():
        vk=ord(name.upper())
    if not vk:return False
    u=wd.u
    h=focused()
    if not h or (packet.startswith('@cn:') and target!=h):return False
    ext=int(vk in (37,38,39,40,46))
    scan=u.MapVirtualKeyW(vk,0)
    pair=(Event*2)(*[Event(1,Data(key=Key(vk,scan,ext|f,0,0))) for f in (0,2)])
    return u.GetForegroundWindow()==h and u.SendInput(2,pair,c.sizeof(Event))==2
