#!/usr/bin/env python3
"""Local panel flicker A/B card with synchronized backlight & current logging.

Runs locally on the tablet X11 display (not via PC streaming) so it can separate
panel/power flicker from video-link stutter. Never changes brightness or power
settings.

Usage on tablet:
    python3 ~/venus60/v2/flicker_ab.py            # touch/Space next, Esc quits
    python3 ~/venus60/v2/flicker_ab.py --auto --seconds 8
"""
import argparse
import csv
import glob
import json
import os
import pathlib
import statistics
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

BATT = pathlib.Path("/sys/class/power_supply/smb1360-battery")
BL_GLOB = "/sys/class/backlight/*/actual_brightness"

MODES = [
    ("white", "纯白 #FFFFFF"),
    ("gray", "中灰 50% #808080"),
    ("black", "纯黑 #000000"),
    ("checker", "棋盘格 16px"),
    ("stripe", "白底细横纹 2px"),
    ("motion", "动态灰块"),
]


class FlickerApp:
    def __init__(self, auto, seconds, all_modes, out_csv):
        self.auto = auto
        self.seconds = seconds
        self.indices = list(range(len(MODES))) if all_modes else [0, 1, 2, 5]
        self.pos = 0
        self.mode_idx = self.indices[0]
        self.mode_name = MODES[self.mode_idx][1]
        self.t0 = time.monotonic()
        self.mode_start = self.t0
        self.done = False
        self.lock = threading.Lock()
        self.csv_path = pathlib.Path(out_csv)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self.rows = []

        self.win = Gtk.Window(title="AGS 闪烁测试")
        self.win.set_app_paintable(True)
        self.win.fullscreen()
        self.win.stick()
        self.win.connect("destroy", self.on_close)
        self.win.connect("key-press-event", self.on_key)
        self.win.connect("button-press-event", self.on_button)

        self.da = Gtk.DrawingArea()
        self.da.set_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.da.connect("draw", self.on_draw)
        self.da.connect("button-press-event", self.on_button)
        self.win.add(self.da)
        self.win.show_all()

        self.da.queue_draw()
        self.tap_counter = 0
        print("模式顺序（交互）:", " -> ".join(m[1] for m in MODES), flush=True)
        print("交互操作：点击/触摸屏幕或空格=下一项，Esc/BackSpace=退出", flush=True)
        print("CSV:", self.csv_path, flush=True)
        self.announce_mode()

    def announce_mode(self):
        self.mode_idx = self.indices[self.pos]
        self.mode_name = MODES[self.mode_idx][0]
        self.mode_start = time.monotonic()
        self.tap_counter = 0
        print("[%.2f] mode=%s (%s)" % (time.monotonic() - self.t0, self.mode_idx, self.mode_name), flush=True)
        if self.win.get_window():
            disp = self.win.get_window().get_display()
            cur = Gdk.Cursor.new_for_display(disp, Gdk.CursorType.BLANK_CURSOR)
            self.win.get_window().set_cursor(cur)
        self.da.queue_draw()

    def next_mode(self):
        self.pos += 1
        if self.pos >= len(self.indices):
            self.close()
            return
        self.announce_mode()

    def on_key(self, widget, event):
        if event.keyval == Gdk.KEY_Escape or event.keyval == Gdk.KEY_BackSpace:
            self.close()
        else:
            self.next_mode()
        return True

    def on_button(self, *args):
        self.next_mode()
        return True

    def on_close(self, *args):
        self.done = True
        Gtk.main_quit()

    def close(self):
        if not self.done:
            self.done = True
            self.win.destroy()
            Gtk.main_quit()

    def on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        m = MODES[self.mode_idx][0]
        if m == "white":
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
        elif m == "gray":
            cr.set_source_rgb(0.5, 0.5, 0.5)
            cr.paint()
        elif m == "black":
            cr.set_source_rgb(0, 0, 0)
            cr.paint()
        elif m == "checker":
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cr.set_source_rgb(0, 0, 0)
            s = 16
            for y in range(0, h, s):
                for x in range((y // s % 2) * s, w, s * 2):
                    cr.rectangle(x, y, s, s)
            cr.fill()
        elif m == "stripe":
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cr.set_source_rgb(0, 0, 0)
            for y in range(0, h, 4):
                cr.rectangle(0, y, w, 2)
            cr.fill()
        else:  # motion
            cr.set_source_rgb(0.2, 0.2, 0.2)
            cr.paint()
            elapsed = time.monotonic() - self.mode_start
            x = int((w - 160) * (0.5 + 0.45 * __import__("math").sin(elapsed * 3)))
            cr.set_source_rgb(0.85, 0.85, 0.85)
            cr.rectangle(x, h // 2 - 80, 160, 160)
            cr.fill()
        return False

    def sample_loop(self):
        bl_files = [pathlib.Path(p) for p in glob.glob(BL_GLOB)]
        bl_path = bl_files[0] if bl_files else None
        with self.csv_path.open("w", newline="") as f:
            wcsv = csv.writer(f)
            wcsv.writerow(["wall_epoch", "elapsed_s", "mode_idx", "mode", "bl_actual", "current_ma", "voltage_v"])
            while not self.done:
                now = time.monotonic()
                try:
                    cur = int((BATT / "current_now").read_text().strip()) / 1000.0
                except OSError:
                    cur = float("nan")
                try:
                    vol = int((BATT / "voltage_now").read_text().strip()) / 1e6
                except OSError:
                    vol = float("nan")
                try:
                    bl = int(bl_path.read_text().strip()) if bl_path else -1
                except OSError:
                    bl = -1
                with self.lock:
                    self.rows.append((time.time(), round(now - self.t0, 3), self.mode_idx, self.mode_name, bl, cur, vol))
                    wcsv.writerow(self.rows[-1])
                    f.flush()
                time.sleep(0.2)

    def tick(self):
        now = time.monotonic()
        if self.auto and now - self.mode_start >= self.seconds:
            self.next_mode()
            return True
        if MODES[self.mode_idx][0] == "motion":
            self.da.queue_draw()
        # redraw motion continuously via timeout loop
        return not self.done

    def motion_tick(self):
        if self.done:
            return False
        if MODES[self.mode_idx][0] == "motion":
            self.da.queue_draw()
        return True

    def summary(self):
        print("\n=== 分段统计（当前值为 0.2s 采样，统计受整机负载影响，仅供对照） ===")
        for idx in self.indices:
            rows = [r for r in self.rows if r[2] == idx and r[1] > 1.0]
            if not rows:
                continue
            curs = [r[5] for r in rows if r[5] == r[5]]
            bls = [r[4] for r in rows]
            print("mode %d %-8s n=%d bl min/med/max=%d/%d/%d  current mA min/med/max=%.0f/%.0f/%.0f std=%.1f" % (
                idx, MODES[idx][0], len(rows),
                min(bls), int(statistics.median(bls)), max(bls),
                min(curs), statistics.median(curs), max(curs), statistics.pstdev(curs) if len(curs) > 1 else 0))
        print("结果文件:", self.csv_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true", help="自动播放后退出")
    ap.add_argument("--seconds", type=float, default=6.0, help="auto 模式每项秒数")
    ap.add_argument("--all", action="store_true", help="包含棋盘格与细条纹（默认 auto 只跑白/灰/黑/运动）")
    ap.add_argument("--out", default="", help="CSV 输出路径")
    args = ap.parse_args()
    out = args.out or os.path.expanduser("~/venus60/logs/flicker-%s.csv" % time.strftime("%Y%m%d-%H%M%S"))
    app = FlickerApp(args.auto, args.seconds, args.all, out)
    th = threading.Thread(target=app.sample_loop, daemon=True)
    th.start()
    GLib.timeout_add(100, app.tick)
    GLib.timeout_add(33, app.motion_tick)
    Gtk.main()
    app.done = True
    time.sleep(0.25)
    app.summary()


if __name__ == "__main__":
    main()
