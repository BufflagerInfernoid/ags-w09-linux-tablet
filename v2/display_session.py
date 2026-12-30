"""Manage just the MTT target, leaving the physical desktop untouched."""
import ctypes as C
import json
import struct
import time
import win32_display as wd

saved = wd.RUNTIME / "extended-layout.json"


def source(path):
    buf = C.create_string_buffer(84)
    struct.pack_into("II", buf, 0, 1, 84)
    buf[8:20] = path[:12]
    if wd.u.DisplayConfigGetDeviceInfo(buf):
        raise RuntimeError("unresolved DisplayConfig source")
    return C.wstring_at(C.addressof(buf)+20)


def physical(rows):
    return [list(r[:3])+[list(r[3])] for r in rows if r[1]!=wd.VDD_DESC and r[3]]


def remember():
    rows=wd.screens()
    v=wd.vdd_screen(rows)
    if v[2]&4 or not v[3] or v[3][2:]!=wd.expected_mode(v[0]):
        return
    record=dict(snapshot=wd.snapshot(),physical=physical(rows),name=v[0])
    tmp=saved.with_suffix(".tmp")
    tmp.write_text(json.dumps(record), encoding="utf8")
    tmp.replace(saved)


def park():
    rows=wd.screens()
    v=wd.vdd_screen(rows)
    if not v[3]:
        return
    if v[2]&4 or not physical(rows):
        raise RuntimeError("Refusing to detach primary display")
    count,nm,raw,modes=wd.query_active()
    paths=[raw[i:i+72] for i in range(0,len(raw),72)]
    keep=[p for p in paths if source(p)!=v[0]]
    if len(keep)!=count-1 or not keep:
        raise RuntimeError("ambiguous display paths")
    remember()
    # Only retain modes referenced by the remaining paths.
    compact=bytearray()
    out=bytearray()
    for path in keep:
        p=bytearray(path)
        for off in (12,32):
            i=struct.unpack_from("I",p,off)[0]
            if i>=nm:raise RuntimeError("invalid display mode")
            struct.pack_into("I",p,off,len(compact)//64)
            compact.extend(modes[64*i:64*i+64])
        out.extend(p)
    for flags in (0x60,0x2a0):
        rc=wd.u.SetDisplayConfig(len(keep),C.create_string_buffer(bytes(out)),
                                  len(compact)//64,C.create_string_buffer(bytes(compact)),flags)
        if rc:raise RuntimeError(f"MTT detach failed: {rc}")
    time.sleep(.45)
    if wd.vdd_screen()[3] or physical(wd.screens())!=physical(rows):
        raise RuntimeError("physical layout changed during detach")


def connect():
    rows=wd.screens()
    v=wd.vdd_screen(rows)
    if not v[3] and saved.exists():
        try:
            rec=json.loads(saved.read_text(encoding="utf8"))
            if rec["name"]==v[0] and rec["physical"]==physical(rows):
                wd.restore_snapshot(rec["snapshot"])
        except (RuntimeError,ValueError,KeyError,OSError):
            pass
    info=wd.prepare_vdd()
    if physical(wd.screens())!=physical(rows):
        raise RuntimeError("physical output changed")
    return info
