#!/usr/bin/env python3
"""Windows display helpers for the ags-w09 USB display.

Only changes the virtual display arrangement while streaming, and persists the
original active DisplayConfig snapshot so it can be restored after a crash.
"""
from __future__ import annotations
import base64
import ctypes as C
import json
import struct
import time
import uuid
from pathlib import Path

u = C.windll.user32
try:
    u.SetProcessDpiAwarenessContext(-4)
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
RUNTIME.mkdir(exist_ok=True)
PENDING = RUNTIME / "pending_restore.json"
VDD_DESC = "Virtual Display Driver"


def _devices():
    for i in range(32):
        b = C.create_string_buffer(840)
        struct.pack_into("I", b, 0, 840)
        if not u.EnumDisplayDevicesW(None, i, b, 0):
            break
        name = C.wstring_at(C.addressof(b) + 4)
        desc = C.wstring_at(C.addressof(b) + 68)
        flags = struct.unpack_from("I", b, 324)[0]
        if flags & 1 or desc == VDD_DESC:
            yield name, desc, flags


def _mode(name, index):
    b = C.create_string_buffer(220)
    struct.pack_into("H", b, 68, 220)
    if u.EnumDisplaySettingsW(name, index, b):
        return b
    return None


def _geom(b):
    return struct.unpack_from("ii", b, 76) + struct.unpack_from("II4xI", b, 172)


def screens():
    """Active displays and the VDD (active or not): (name, desc, flags, geom)."""
    out = []
    for name, desc, flags in _devices():
        g = _geom(_mode(name, -1)) if flags & 1 else None
        out.append((name, desc, flags, g))
    return out


def primary_screen(scr=None):
    rows = screens() if scr is None else scr
    for r in rows:
        if r[2] & 1 and r[2] & 4:
            return r
    raise RuntimeError("no primary display found")


def vdd_screen(scr=None):
    rows = screens() if scr is None else scr
    vs = [r for r in rows if r[1] == VDD_DESC]
    if not vs:
        raise RuntimeError("MTT Virtual Display Driver not found")
    return vs[0]


def _call(ptr, idx, *args):
    fn = C.cast(ptr, C.POINTER(C.POINTER(C.c_void_p)))[0][idx]
    return C.WINFUNCTYPE(C.c_long, C.c_void_p, *[C.c_void_p] * len(args))(fn)(ptr, *args)


def dxgi_outputs():
    """All DXGI outputs as (adapter_index, output_index, linear_index, device_name)."""
    factory = C.c_void_p()
    hr = C.windll.dxgi.CreateDXGIFactory1(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le, C.byref(factory))
    if hr:
        raise RuntimeError(f"CreateDXGIFactory1 failed hr=0x{hr & 0xffffffff:08x}")
    rows = []
    linear = 0
    for a in range(8):
        adapter = C.c_void_p()
        if _call(factory, 12, a, C.byref(adapter)):
            break
        for o in range(8):
            out = C.c_void_p()
            if _call(adapter, 7, o, C.byref(out)):
                break
            desc = C.create_string_buffer(272)
            if _call(out, 7, desc):
                continue
            name = C.wstring_at(C.addressof(desc))
            if name:
                rows.append((a, o, linear, name))
            linear += 1
    return rows


def dxgi_index_for(device_name):
    rows = dxgi_outputs()
    for a, o, linear, name in rows:
        if name == device_name:
            return {"adapter": a, "output": o, "linear": linear, "name": name, "all": rows}
    raise RuntimeError(f"DXGI output for {device_name} not found: {rows}")


def query_active():
    a = C.c_uint()
    b = C.c_uint()
    for attempt in range(8):
        hr = u.GetDisplayConfigBufferSizes(2, C.byref(a), C.byref(b))
        if hr:
            raise RuntimeError(f"GetDisplayConfigBufferSizes hr=0x{hr & 0xffffffff:08x}")
        paths = C.create_string_buffer(72 * a.value)
        modes = C.create_string_buffer(64 * b.value)
        hr = u.QueryDisplayConfig(2, C.byref(a), paths, C.byref(b), modes, None)
        if hr == 0:
            return a.value, b.value, paths.raw[: 72 * a.value], modes.raw[: 64 * b.value]
        if hr != 122:  # ERROR_INSUFFICIENT_BUFFER
            raise RuntimeError(f"QueryDisplayConfig hr=0x{hr & 0xffffffff:08x}")
        time.sleep(0.2)
    raise RuntimeError("QueryDisplayConfig kept returning insufficient buffer")


def snapshot():
    np, nm, p, m = query_active()
    return {
        "npaths": np,
        "nmodes": nm,
        "paths_b64": base64.b64encode(p).decode("ascii"),
        "modes_b64": base64.b64encode(m).decode("ascii"),
        "screens": [list(r) for r in screens()],
        "taken": time.time(),
    }


def snapshot_exists():
    return PENDING.exists()


def save_pending(snap):
    tmp = RUNTIME / "pending_restore.tmp"
    tmp.write_text(json.dumps(snap), encoding="utf-8")
    tmp.replace(PENDING)


def clear_pending():
    if PENDING.exists():
        PENDING.replace(RUNTIME / "last_restored.json")


def restore_snapshot(snap):
    p = base64.b64decode(snap["paths_b64"])
    m = base64.b64decode(snap["modes_b64"])
    pb = C.create_string_buffer(p, len(p))
    mb = C.create_string_buffer(m, len(m))
    hr = u.SetDisplayConfig(int(snap["npaths"]), pb, int(snap["nmodes"]), mb, 0xa0)
    if hr:
        raise RuntimeError(f"SetDisplayConfig restore hr=0x{hr & 0xffffffff:08x}")
    time.sleep(1.0)
    return screens()


def recover_pending():
    """Restore a snapshot left behind by an interrupted engine, if present."""
    if not PENDING.exists():
        return False
    try:
        snap = json.loads(PENDING.read_text(encoding="utf-8"))
        after = restore_snapshot(snap)
        clear_pending()
        return True
    except Exception:
        return False


def configure_vdd(name, target):
    """Set mode/position on an already active VDD (target=x,y,w,h,hz)."""
    b = _mode(name, -2)
    if b is None:
        b = C.create_string_buffer(220)
        struct.pack_into("H", b, 68, 220)
    struct.pack_into("Iii", b, 72, 0x180020 | 0x400000, int(target[0]), int(target[1]))
    struct.pack_into("II4xI", b, 172, int(target[2]), int(target[3]), int(target[4]))
    r = u.ChangeDisplaySettingsExW(name, b, None, 0, None)
    if r:
        raise RuntimeError(f"ChangeDisplaySettingsExW failed code {r}")
    for _ in range(20):
        time.sleep(0.25)
        g = _geom(_mode(name, -1))
        if tuple(g) == tuple(target):
            return g
    return _geom(_mode(name, -1))


def orientation(name):
    mode = _mode(name, -1)
    if mode is None:
        raise RuntimeError("虚拟副屏未启用")
    return struct.unpack_from("I", mode, 84)[0]


def expected_mode(name):
    return (800, 1280, 60) if orientation(name) % 2 else (1280, 800, 60)


def prepare_vdd():
    """Keep Windows' current extended desktop coordinates, including negatives."""
    scr = screens()
    vdd = vdd_screen(scr)
    if not (vdd[2] & 1):
        r = u.SetDisplayConfig(0, None, 0, None, 0x84)
        if r:
            raise RuntimeError(f"SetDisplayConfig extend failed code {r}")
        time.sleep(2)
        scr = screens()
        vdd = vdd_screen(scr)
    if not vdd[3] or vdd[2] & 4:
        raise RuntimeError("请将 MTT 设为扩展副屏")
    target = (*vdd[3][:2], *expected_mode(vdd[0]))
    if tuple(vdd[3]) != tuple(target):
        g = configure_vdd(vdd[0], target)
        if tuple(g) != tuple(target):
            raise RuntimeError(f"VDD geometry {g} != target {target}")
    final = screens()
    p = primary_screen(final)
    v = vdd_screen(final)
    if not (v[2] & 1) or tuple(v[3]) != tuple(target):
        raise RuntimeError(f"unexpected screen layout after arrange: {final}")
    return {"target": target, "screens": [list(r) for r in final], "primary": p[0], "vdd": v[0]}


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print(json.dumps({"screens": [list(r) for r in screens()], "dxgi": dxgi_outputs()}, ensure_ascii=False, indent=2))
    elif cmd == "snapshot":
        print(json.dumps(snapshot(), ensure_ascii=False, indent=2))
    elif cmd == "recover":
        print("recovered:", recover_pending())
    else:
        print("unknown command")

def recover_or_archive():
    """Archive only after confirming the virtual display can be safely parked."""
    if not PENDING.exists() or recover_pending():return
    import display_session,time
    display_session.park()
    if vdd_screen()[3] or not display_session.physical(screens()):
        raise RuntimeError("无法确认物理屏布局，保留恢复记录")
    if PENDING.exists():
        PENDING.rename(RUNTIME / f"pending_restore.stale_{time.time_ns()}.json")
