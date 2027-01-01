# -*- coding: utf-8 -*-
"""Adapted from round 2 for r4 semantics. Verification of the AGS-W09 gesture logic (offline, no hardware)."""
from __future__ import annotations

import ast
import math
import pathlib
import sys

RUNTIME_DIR=pathlib.Path(__file__).resolve().parent
REPO=RUNTIME_DIR.parent
TOUCH = REPO / "v2" / "usb_touch.py"
VIEW = REPO / "v2" / "view_fast.c"

fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (("  | " + detail) if detail else ""))
    if not ok:
        fails.append(name)


src = TOUCH.read_text(encoding="utf-8")
try:
    compile(src, str(TOUCH), "exec")
    print("PASS  usb_touch.py compiles")
except SyntaxError as exc:
    print(f"FAIL  usb_touch.py: {exc}")
    sys.exit(2)

source_text = None
for node in ast.parse(src).body:
    if isinstance(node, ast.Assign):
        for tgt in node.targets:
            if isinstance(tgt, ast.Name) and tgt.id == "SOURCE":
                source_text = ast.literal_eval(node.value)
compile(source_text, "SOURCE", "exec")
print(f"PASS  SOURCE compiles standalone ({len(source_text.splitlines())} lines)")
check("SOURCE has no nested triple quote", '"""' not in source_text)

for marker in ("right_tap", "C mute", "C zoom"):
    check(f"SOURCE still emits {marker}", marker in source_text)
for gone in ("C alt_tab", "C rclick", "C vdesleft", "C vdesright"):
    check(f"SOURCE no longer emits {gone}", gone not in source_text)
check("A3 dead zone removed", "DEAD_ZONE" not in source_text and "dz" not in source_text.split("def begin_stroke")[1][:400])
check("wheel flush interval is 12 ms", ".012" in source_text)

stree = ast.parse(source_text)
want = {"edge_strip", "multi_points", "begin_multi", "update_multi", "end_multi",
        "move_stroke", "end_stroke", "set_edge_active", "clear_edge_active",
        "check_long_press"}
ns: dict = {
    "math": math, "pathlib": pathlib, "time": None, "ctrl": None,
    "dbg_line": lambda m: None, "emit_pt": None, "edge_active": lambda: True,
    "EDGE_TARGET": pathlib.Path("/run/user/10000/ags-edge-target"),
    "EDGE_ACTIVE": pathlib.Path("/run/user/10000/ags-edge-active"),
    "IX0": 64, "IX1": 1216, "IY0": 40, "IY1": 760,
    "blocked": False, "touches": set(), "tpos": {}, "tstart": {}, "primary": None,
    "multi": None, "edge_grab": False, "left_button": False, "emitted": None,
    "px": 0, "py": 0, "stamp": 0.0, "alive": 0.0, "gest": None, "edge_stroke": False,
    "top_tap_at": 0.0, "left_tap_at": 0.0, "last_edge_on": False,
}
emitted: list[str] = []
ns["ctrl"] = lambda line: emitted.append(line)
ns["emit_pt"] = lambda pt, out, now: emitted.append(f"out{out} {pt}")
for node in stree.body:
    if isinstance(node, ast.FunctionDef) and node.name in want:
        exec(compile(ast.Module([node], []), "SOURCE", "exec"), ns)


import gesture_rules,json
ns.update(CFG=json.loads((RUNTIME_DIR/'gesture_config.json').read_text()),right_tap=gesture_rules.right_tap,zoom_steps=gesture_rules.zoom_steps)
def reset():
    emitted.clear()
    ns.update({"blocked": False, "touches": set(), "tpos": {}, "tstart": {}, "primary": None,
               "multi": None, "edge_grab": False, "gest": None, "edge_stroke": False,
               "px": 0, "py": 0, "emitted": None, "stamp": 0.0, "top_tap_at": 0.0})


def new_gest(strip, x, y, now):
    ns["gest"] = {"strip": strip, "sx": x, "sy": y, "lx": x, "ly": y, "t": now,
                  "acc": 0, "emit_t": now, "fired": False, "adjusted": False,
                  "maxd": 0, "gat": 0.0}


# A3 gone: a small movement scrolls right away
reset(); new_gest("right", 1240, 400, 10.0)
ns["move_stroke"](1240, 404, 10.05)
check("4 px jitter stays a tap", not emitted, str(emitted))
ns["move_stroke"](1240, 415, 10.07)
check("crossing tap slop keeps full distance", "G right 15" in emitted, str(emitted))

# wheel flushes within 12 ms
reset(); new_gest("right", 1240, 400, 11.0)
ns["move_stroke"](1240, 414, 11.002)
emitted.clear()
ns["move_stroke"](1240, 416, 11.009)
check("no early flush", not emitted, str(emitted))
ns["move_stroke"](1240, 417, 11.015)
check("wheel flushes at 12 ms", any(e.startswith("G right") for e in emitted), str(emitted))

# B4 tap: finger stays within 12 px
reset(); new_gest("right", 1240, 350, 20.0)
ns["move_stroke"](1241, 351, 20.1)
ns["end_stroke"](1241, 351, 20.2)
check("B4 right tap emits pageup", "C pageup" in emitted, str(emitted))

# B4: a real drag must not trigger pageup
reset(); new_gest("right", 1240, 400, 21.0)
ns["move_stroke"](1240, 430, 21.1)
ns["end_stroke"](1240, 430, 21.2)
check("B4 a 30 px drag does not emit pageup", "C pageup" not in emitted, str(emitted))

# B3 removed: the left strip tap does nothing
reset(); new_gest("left", 30, 400, 22.0)
ns["end_stroke"](31, 402, 22.2)
check("B3 left strip tap is gone", not any(e.startswith("C ") for e in emitted), str(emitted))

# B5: the long press must not swallow the volume adjustment
reset(); new_gest("top", 600, 20, 30.0)
ns["move_stroke"](620, 20, 30.2)
check("top strip swipe still adjusts", any(e.startswith("G top") for e in emitted), str(emitted))
ns["move_stroke"](620, 20, 31.5)
check("B5 mute does not fire after an adjustment", "C mute" not in emitted, str(emitted))

# B5: a real long press still mutes
reset(); new_gest("top", 600, 20, 33.0)
ns["check_long_press"](34.2)
check("B5 long press still mutes", "C mute" in emitted, str(emitted))
reset(); new_gest("top", 600, 20, 35.0)
ns["move_stroke"](620, 20, 35.2)
ns["check_long_press"](36.2)
check("B5 does not mute after the strip was dragged", "C mute" not in emitted, str(emitted))

# B6 pinch still works, B1/B2 are gone
reset()
ns["touches"] = {1, 2}
ns["tpos"] = {1: (600, 200), 2: (600, 400)}
ns["tstart"] = {1: (600, 200, 60.0), 2: (600, 400, 60.0)}
ns["begin_multi"](60.1)
ns["tpos"] = {1: (600, 100), 2: (600, 500)}
ns["update_multi"](60.2)
check("B6 pinch still emits zoom", any(e.startswith("C zoom") for e in emitted), str(emitted))
check("B1/B2 emit nothing", not any(e.startswith("C rclick") or e.startswith("C vdes") for e in emitted), str(emitted))

# ------------------------------------------------------------------ Bridge routing
sys.path.insert(0, str(RUNTIME_DIR))
import usb_touch as ut  # noqa: E402

keys: list[tuple] = []
class FakeUser:
    def GetForegroundWindow(self):return 123
    def keybd_event(self,*args):pass
class FakeDesktop:
    u=FakeUser()
    def vdd_screen(self):return ('test','Virtual Display Driver',1,(0,1600,1280,800,60))
    def orientation(self,name):return 0
ut.wd=FakeDesktop()
ut.focused=lambda:123
ut.key_combo = lambda *vks: keys.append(vks)
ut.send_input_ev = lambda data, flags: None
ut.inject = lambda pos, flags, v=None: None


def make_bridge(fg_class="", fg_title=""):
    keys.clear()
    b = object.__new__(ut.Bridge)
    b.tv_state = 0
    b.tv_at = 0.0
    b.last_fg = ("", "")
    b.edge_target = "volume"
    b.right_acc = b.bottom_acc = b.top_acc = 0
    b.wheel_at = b.top_at = 0.0
    b.status = ""
    b.last_error = ""
    b._log_at = 0.0
    b.forward_touch = True
    b.cancel = None
    b.notes = []
    b.log_note = lambda m: b.notes.append(m)
    b.log_error = lambda m: b.notes.append("ERR " + repr(m))
    ut.fg_window = lambda: (fg_class, fg_title)
    return b


b = make_bridge()
b.handle_cmd(["C", "pageup"])
check("B4 pageup maps to VK_PAGEUP", keys == [(0x21,)], str(keys))
b = make_bridge()
b.handle_cmd(["C", "mute"])
check("B5 mute maps to VK_VOLUME_MUTE", keys == [(0xAD,)], str(keys))
b = make_bridge()
b.handle_cmd(["C", "zoom", "2", "400", "300"])
check("B6 zoom is accepted", b.notes and "zoom" in b.notes[0], str(b.notes))

tv = {"v": True}
ut.visible_windows=lambda:["tasks" if tv["v"] else "app"]
b = make_bridge()
ut.fg_window = lambda: ("MultitaskingViewFrame" if tv["v"] else "", "")
b.tv_state = 1
b.handle_ctrl(["G", "left", "up"])
b.handle_ctrl(["G", "left", "down"])
check("left strip two step: Win+Tab then Esc", keys == [(0x5B, 0x09), (0x1B,)], str(keys))
tv["v"] = False
b.handle_ctrl(["G", "left", "down"])
check("left strip two step: then Win+D", keys[-1] == (0x5B, 0x44), str(keys))

# ------------------------------------------------------------------ viewer source
vsrc = VIEW.read_text(encoding="utf-8")
for marker in ("u_glow", "u_icon", "draw_strip", "build_prog", "sscanf", "ags-glow-10000"):
    check(f"view_fast.c has {marker}", marker in vsrc)
for gone in ("draw_edge_icon", "iprog"):
    check(f"view_fast.c dropped {gone}", gone not in vsrc)
check("view_fast.c reports shader failures", "GL_COMPILE_STATUS" in vsrc and "GL_LINK_STATUS" in vsrc)

print()
if fails:
    print(f"FAILURES: {len(fails)} -> {fails}")
    sys.exit(1)
print("ALL ADAPTED GESTURE CHECKS PASSED")


