"""Read the default Windows playback endpoint's mute bit without changing it."""
import ctypes as c
from uuid import UUID
P=c.c_void_p
def guid(s):return c.create_string_buffer(UUID(s).bytes_le)
def call(obj,i,types,*args):
    table=c.cast(obj,c.POINTER(c.POINTER(P))).contents
    hr=c.WINFUNCTYPE(c.c_long,P,*types)(table[i])(obj,*args)
    if hr<0:raise OSError(hr)

def muted():
    ole=c.windll.ole32
    initialized=ole.CoInitializeEx(None,0)>=0
    enum,device,volume=P(),P(),P()
    try:
        if ole.CoCreateInstance(guid('bcde0395-e52f-467c-8e3d-c4579291692e'),None,1,
                 guid('a95664d2-9614-4f35-a746-de8db63617e6'),c.byref(enum))<0:return False
        call(enum,4,[c.c_int,c.c_int,P],0,1,c.byref(device))
        call(device,3,[P,c.c_uint,P,P],guid('5cdf2c82-841e-4546-9722-0cf74078229a'),23,None,c.byref(volume))
        value=c.c_int()
        call(volume,15,[P],c.byref(value))
        return bool(value.value)
    except OSError:return False
    finally:
        for p in (volume,device,enum):
            if p:call(p,2,[])
        if initialized:ole.CoUninitialize()
