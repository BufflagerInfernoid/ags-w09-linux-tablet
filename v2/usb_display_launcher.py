#!/usr/bin/env python3
"""USB display launcher for the tablet (Nura Linux, XFCE, GTK 3).

The Windows control agent listens on the USB NCM link at 172.16.42.2:8000.
Opening this launcher immediately starts the display if it is idle. The same
window also shows live state and can stop the session while it is visible.
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

API = "http://172.16.42.2:8000"
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ACTIVE = {"starting", "running", "reconnecting"}
FONT_HEAD = "<span size='xx-large' weight='bold'>USB 副屏</span>"
FONT_SUB = "<span foreground='#666666'>荣耀畅玩平板 2 · AGS-W09 · Nura Linux</span>"


def api(path, method="GET", timeout=2.0):
    req = urllib.request.Request(
        API + path,
        data=(b"" if method == "POST" else None),
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class USBDisplayWindow(Gtk.Window):
    def __init__(self, autostart=True):
        super().__init__(title="USB 副屏")
        self.set_default_size(430, 300)
        self.set_border_width(26)
        self.set_position(Gtk.WindowPosition.CENTER)
        try:
            self.set_icon_name("video-display")
        except Exception:
            pass

        self.state = "unknown"
        self.message = ""
        self.busy = False
        self.polling = False
        self.auto_pending = autostart

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(box)

        head = Gtk.Label()
        head.set_markup(FONT_HEAD)
        head.set_xalign(0)
        box.pack_start(head, False, False, 0)

        sub = Gtk.Label()
        sub.set_markup(FONT_SUB)
        sub.set_xalign(0)
        box.pack_start(sub, False, False, 0)

        box.pack_start(Gtk.Separator(), False, False, 6)

        self.status = Gtk.Label()
        self.status.set_xalign(0)
        self.status.set_line_wrap(True)
        self.status.set_markup("<span size='large' weight='bold'>正在检查电脑端…</span>")
        box.pack_start(self.status, False, False, 0)

        self.detail = Gtk.Label(label="")
        self.detail.set_xalign(0)
        self.detail.set_line_wrap(True)
        self.detail.set_max_width_chars(48)
        box.pack_start(self.detail, False, False, 0)

        self.button = Gtk.Button(label="请稍候…")
        self.button.set_sensitive(False)
        self.button.set_size_request(-1, 46)
        self.button.connect("clicked", self.on_button)
        box.pack_end(self.button, False, False, 0)

        self.connect("destroy", Gtk.main_quit)
        GLib.timeout_add(350, self.poll)

    # -- background helpers; Gtk is touched only in the main loop ----------
    def spawn(self, fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def poll(self):
        if not self.polling and not self.busy:
            self.polling = True
            self.spawn(self.poll_worker)
        return True

    def poll_worker(self):
        try:
            st = api("/status")
        except Exception as e:
            st = {"state": "offline", "message": str(e)}
        GLib.idle_add(self.poll_result, st)

    def poll_result(self, st):
        self.polling = False
        if not self.busy:
            self.render_state(st)
        return False

    def on_button(self, _button):
        if self.busy:
            return
        if self.state == "offline":
            if not self.polling:
                self.polling = True
                self.spawn(self.poll_worker)
            return
        if self.state == "stopping":
            return
        self.send_action("stop" if self.state in ACTIVE else "start")

    def send_action(self, action):
        if self.busy:
            return
        self.busy = True
        self.button.set_sensitive(False)
        self.detail.set_text("正在向电脑端发送请求…")
        self.spawn(self.action_worker, action)

    def action_worker(self, action):
        try:
            st = api("/" + action, method="POST", timeout=4.0)
            GLib.idle_add(self.action_result, st)
        except Exception as e:
            GLib.idle_add(self.action_error, str(e))

    def action_result(self, st):
        self.busy = False
        self.render_state(st)
        return False

    def action_error(self, message):
        self.busy = False
        self.state = "offline"
        self.message = message
        self.render()
        return False

    # -- view --------------------------------------------------------------
    STATE_VIEW = {
        "idle": ("已连接电脑端", "点击「开启副屏」即可直接连接，不需要再到电脑上确认。", "开启副屏"),
        "starting": ("正在准备副屏…", "正在唤醒接收端和视频编码器。", "关闭副屏"),
        "running": ("副屏已开启", "1280×800 · 通过 USB 数据线传输。", "关闭副屏"),
        "reconnecting": ("正在重新连接…", "视频流暂时中断，请稍候。", "关闭副屏"),
        "stopping": ("正在关闭副屏…", "正在恢复电脑原来的显示布局。", "请稍候…"),
        "error": ("没有开启成功", "", "重新尝试"),
        "offline": ("还没有连上电脑端", "请确认数据线已接好、电脑已登录 Windows。", "重试连接电脑端"),
    }

    def render_state(self, st):
        self.state = str(st.get("state", "unknown"))
        self.message = str(st.get("message", "") or "")
        self.render()
        if self.auto_pending:
            self.auto_pending = False
            if self.state in ("idle", "error"):
                self.send_action("start")

    def render(self):
        state = self.state
        title, hint, label = self.STATE_VIEW.get(
            state, ("正在检查电脑端…", "请稍候。", "请稍候…")
        )
        self.status.set_markup("<span size='large' weight='bold'>%s</span>" % GLib.markup_escape_text(title))
        if state == "error" and self.message:
            self.detail.set_text(self.message)
        elif state == "idle":
            self.detail.set_text(hint)
        elif state in ("starting", "reconnecting"):
            self.detail.set_text(self.message or hint)
        elif state == "running":
            self.detail.set_text(hint)
        elif state == "offline":
            self.detail.set_text(hint + "（" + self.message + "）" if self.message else hint)
        else:
            self.detail.set_text(self.message or hint)
        self.button.set_label(label)
        self.button.set_sensitive(not self.busy and state != "stopping")


def main():
    autostart = "--no-autostart" not in sys.argv
    win = USBDisplayWindow(autostart=autostart)
    win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
