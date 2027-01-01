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
    u=wd.u
    u.GetForegroundWindow.restype=W.HWND
    hwnd=u.GetForegroundWindow()
    if not hwnd:return None
    h=W.HWND(hwnd)
    u.MonitorFromWindow.restype=W.HANDLE
    monitor=u.MonitorFromWindow(h,0)
    buf=c.create_string_buffer(104)
    c.c_uint32.from_buffer(buf).value=104
    if not monitor or not u.GetMonitorInfoW(W.HANDLE(monitor),buf):return None
    v=wd.vdd_screen()
    if v[1]!='Virtual Display Driver' or not v[3] or v[2]&4 or c.wstring_at(c.addressof(buf)+40)!=v[0]:return None
    name=c.create_unicode_buffer(128)
    u.GetClassNameW(h,name,128)
    if name.value.lower() in ('progman','workerw','shell_traywnd','shell_secondarytraywnd'):return None
    return hwnd

def deliver(text):
    if not text or len(text)>200 or not all(ch.isprintable() for ch in text):return False
    h=focused()
    if not h or any(wd.u.GetAsyncKeyState(i)&0x8000 for i in (17,18,91,92)):return False
    data=text.encode("utf-16-le")
    events=[Event(1,Data(key=Key(0,unit,f,0,0))) for unit in (W.WORD*(len(data)//2)).from_buffer_copy(data) for f in (4,6)]
    if wd.u.GetForegroundWindow()!=h:return False
    return wd.u.SendInput(len(events),(Event*len(events))(*events),c.sizeof(Event))==len(events)

def input_packet(packet):
    if not packet.startswith('@'):
        return False
    if packet.startswith('@text:'):
        return deliver(packet[6:])
    name=packet[1:]
    allowed={'back':8,'delete':46,'enter':13,'left':37,'right':39,'up':38,'down':40,'esc':27,'tab':9,'shift':0x10,'space':32}
    vk=allowed.get(name)
    if len(name)==1 and name.isascii() and name.isalnum():
        vk=ord(name.upper())
    if not vk:return False
    u=wd.u
    h=focused()
    if not h or any(u.GetAsyncKeyState(i)&0x8000 for i in (16,17,18,91,92)):return False
    ext=int(vk in (37,38,39,40,46))
    scan=u.MapVirtualKeyW(vk,0)
    pair=(Event*2)(*[Event(1,Data(key=Key(vk,scan,ext|f,0,0))) for f in (0,2)])
    return u.GetForegroundWindow()==h and u.SendInput(2,pair,c.sizeof(Event))==2
