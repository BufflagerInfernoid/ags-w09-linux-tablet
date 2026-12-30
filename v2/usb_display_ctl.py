#!/usr/bin/env pythonw
"""Windows launcher and tiny status window for the ags-w09 USB display.

Double-clicking USB-Display.cmd starts the agent if necessary, then sends
POST /start. The tablet may also POST /start over USB; both end up in the
same Windows agent. Closing this window asks before stopping the display.
For automation: --status | --start | --stop | --wait-for-start
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT = ROOT / "usb_display_agent.py"
AGENT_URL = "http://127.0.0.1:8000"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(path, method="GET", timeout=6):
    data = b"" if method == "POST" else None
    req = urllib.request.Request(AGENT_URL + path, data=data, method=method)
    with HTTP.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def alive():
    try:
        return api("/status", timeout=1.5)
    except Exception:
        return None


def pythonw_exe():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def ensure_agent():
    st = alive()
    if st is not None:
        return st
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([str(pythonw_exe()), str(AGENT)], cwd=str(ROOT),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        time.sleep(0.25)
        st = alive()
        if st is not None:
            return st
    raise RuntimeError("无法启动电脑端后台服务（端口 8000 被占用，或后台脚本启动失败）。")


def summary(st):
    es = st.get("engine_state") or {}
    state = st.get("state", "idle")
    if state == "running" and es.get("state") in ("starting", "reconnecting"):
        state = es["state"]
    message = es.get("message") or st.get("message") or ""
    if state == "running":
        target = es.get("target") or [0, 0, 1280, 800, 60]
        message = f"副屏已开启 · {target[2]}×{target[3]} · {target[4]} Hz"
    return state, message


def cli_action(action):
    if action == "status":
        st = alive()
        if st is None:
            print("agent_offline")
            return 1
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0
    try:
        st = ensure_agent()
        if action == "start":
            st = api("/start", "POST")
        elif action == "stop":
            st = api("/stop", "POST")
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0
    except Exception as e:
        print("ERROR:", e, file=sys.stderr)
        return 1


def run_gui():
    import tkinter as tk
    from tkinter import messagebox

    # Single UI instance per user session.
    import ctypes
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\AgsW09UsbDisplayCtl")
    if kernel32.GetLastError() == 183:
        return 0

    root = tk.Tk()
    root.title("USB 副屏")
    root.geometry("535x425")
    root.minsize(535, 425)
    root.configure(bg="#f3f4f6")
    try:
        import tkinter.font as tkfont
        for name in ("TkDefaultFont", "TkHeadingFont", "TkTextFont"):
            tkfont.nametofont(name).configure(family="Microsoft YaHei UI", size=10)
    except Exception:
        pass

    frm = tk.Frame(root, bg="#f3f4f6", padx=24, pady=18)
    frm.pack(fill="both", expand=True)
    heading = tk.Label(frm, text="USB 副屏", font=("Microsoft YaHei UI", 17, "bold"), bg="#f3f4f6", fg="#111827", anchor="w")
    heading.pack(fill="x")
    compact=tk.Toplevel(root)
    compact.withdraw()
    compact.attributes("-topmost",True)
    compact.overrideredirect(True)
    compact.geometry(f"186x54+{root.winfo_screenwidth()-206}+80")
    def floating():
        root.withdraw()
        compact.deiconify()
    def expand():
        compact.withdraw()
        root.deiconify()
    mini=tk.Button(compact,text="USB 副屏",command=lambda:on_button(),
                   fg="white",bg="#1d4ed8",relief="flat",font=("Microsoft YaHei UI",10))
    mini.pack(side="left",expand=True,fill="both")
    tk.Button(compact,text="展开",command=expand,relief="flat").pack(side="right",fill="y")
    tk.Button(frm,text="悬浮",command=floating,relief="flat",bg="#dbeafe").place(relx=.86,y=0,anchor="ne")
    dot = tk.Label(frm, text="●", font=("Microsoft YaHei UI", 11), bg="#f3f4f6", fg="#9ca3af")
    dot.place(relx=1.0, rely=0.0, anchor="ne")
    status = tk.Label(frm, text="正在连接…", font=("Microsoft YaHei UI", 12), bg="#f3f4f6", fg="#1f2937",
                      anchor="w", justify="left", wraplength=405)
    status.pack(fill="x", pady=(16, 4))
    detail = tk.Label(frm, text="正在请求电脑端后台服务…", bg="#f3f4f6", fg="#6b7280", anchor="w", justify="left", wraplength=405)
    detail.pack(fill="x", pady=(0, 8))
    from usb_touch import Bridge
    bridge = None
    enabled = tk.BooleanVar(value=False)
    edge = tk.BooleanVar(value=False)

    def stop_bridge():
        nonlocal bridge
        if bridge:
            bridge.stop()
            bridge = None

    def disable_touch():
        enabled.set(False)
        edge.set(False)
        stop_bridge()
        touch_status.configure(text="已关闭")

    def sync_bridge():
        nonlocal bridge
        if ui["state"] != "running" or (not enabled.get() and not edge.get()):
            stop_bridge()
            touch_status.configure(text="已关闭")
            return
        if bridge is None:
            bridge = Bridge(forward_touch=enabled.get())
        else:
            bridge.forward_touch = enabled.get()
        touch_status.configure(text=bridge.status)

    def toggle_touch():
        sync_bridge()

    def toggle_edge():
        on = edge.get() and ui["state"] == "running"
        try:
            api("edge-mode/" + ("on" if on else "off"), "POST")
        except Exception:
            pass
        sync_bridge()

    row = tk.Frame(frm, bg="#f3f4f6")
    row.pack(fill="x", pady=6)
    toggle = tk.Checkbutton(row, text="平板触控", variable=enabled, command=toggle_touch,
                            state="disabled", bg="#f3f4f6", activebackground="#f3f4f6")
    toggle.pack(side="left")
    edge_toggle = tk.Checkbutton(row, text="全屏鼠标", variable=edge, command=toggle_edge,
                                 state="disabled", bg="#f3f4f6", activebackground="#f3f4f6")
    edge_toggle.pack(side="left", padx=(10, 0))
    touch_status = tk.Label(row, text="已关闭", bg="#f3f4f6", fg="#475569")
    touch_status.pack(side="left", padx=12)
    profiles={"省电 5M":"eco","均衡 8M":"balanced","清晰 10M":"fine","高画质 12M":"max"}
    quality=ROOT/"runtime"/"quality.txt"
    code=quality.read_text().strip() if quality.exists() else "balanced"
    selected=tk.StringVar(value=next((x for x,y in profiles.items() if y==code),"均衡 8M"))
    bar=tk.Frame(frm,bg="#f3f4f6")
    bar.pack(fill="x",pady=5)
    tk.Label(bar,text="画质",bg="#f3f4f6").pack(side="left")
    def change(label):
        quality.write_text(profiles[label],encoding="ascii")
        if ui["state"]=="running":
            api("/reconnect","POST")
    tk.OptionMenu(bar,selected,*profiles,command=change).pack(side="left")
    tk.Label(bar,text="Ctrl + Alt + F9  开关副屏",bg="#f3f4f6",fg="#475569").pack(side="right")
    btn = tk.Button(frm, text="请稍候…", font=("Microsoft YaHei UI", 10), width=16, height=2, relief="flat",
                    bg="#2563eb", fg="white", activebackground="#1d4ed8", activeforeground="white",
                    command=lambda: on_button())
    btn.pack(side="left", pady=(15, 0))
    note = tk.Label(frm, text="", bg="#f3f4f6", fg="#6b7280", anchor="w")
    note.pack(side="left", padx=(12, 0), pady=(15, 0))

    ui = {"state": "unknown", "busy": False, "stop_after": False, "starting": False, "last_error": ""}
    alive_counter = [0]

    def color_for(s):
        if s == "running": return "#16a34a"
        if s == "error": return "#dc2626"
        if s in ("starting", "reconnecting", "stopping"): return "#d97706"
        return "#9ca3af"

    def apply_status(st):
        stt, msg = summary(st)
        ui["state"] = stt
        toggle.configure(state="normal" if stt == "running" else "disabled")
        edge_toggle.configure(state="normal" if stt == "running" else "disabled")
        if stt == "running":
            want_edge = bool(st.get("edge_mode"))
            if edge.get() != want_edge:
                edge.set(want_edge)
            sync_bridge()
            if bridge and not bridge.thread.is_alive():
                enabled.set(False)
        elif bridge or edge.get():
            disable_touch()
        mini.configure(text="断开副屏" if stt in ("running","reconnecting") else "连接副屏" if stt in ("idle","error") else "处理中",
                       bg=color_for(stt))
        dot.configure(fg=color_for(stt))
        root.title("USB 副屏 · " + ("已开启" if stt == "running" else "已断开" if stt == "idle" else "处理中" if stt in ("starting", "reconnecting", "stopping") else "错误"))
        if stt == "running":
            status.configure(text="副屏已开启，可以正常使用了", fg="#166534")
            detail.configure(text=msg)
            btn.configure(text="关闭副屏", state="normal", bg="#dc2626", activebackground="#b91c1c")
            note.configure(text="关闭窗口前会询问")
        elif stt == "starting":
            status.configure(text="正在连接…", fg="#92400e")
            detail.configure(text=msg)
            btn.configure(text="取消", state="normal", bg="#6b7280", activebackground="#4b5563")
        elif stt == "reconnecting":
            status.configure(text="连接中断，正在自动重连…", fg="#92400e")
            detail.configure(text=msg)
            btn.configure(text="关闭副屏", state="normal", bg="#dc2626", activebackground="#b91c1c")
        elif stt == "stopping":
            status.configure(text="正在关闭副屏…", fg="#92400e")
            detail.configure(text=msg)
            btn.configure(text="正在恢复布局…", state="disabled")
        elif stt == "error":
            status.configure(text="没有连上副屏", fg="#b91c1c")
            detail.configure(text=msg)
            btn.configure(text="重试", state="normal", bg="#2563eb", activebackground="#1d4ed8")
        else:
            status.configure(text="副屏未开启", fg="#374151")
            detail.configure(text=msg)
            btn.configure(text="开启副屏", state="normal", bg="#2563eb", activebackground="#1d4ed8")
        if ui["stop_after"] and stt in ("idle",) and not compact.winfo_viewable():
            root.after(150, root.destroy)

    def poll():
        try:
            st = alive()
            if st is None:
                alive_counter[0] += 1
                disable_touch()
                if alive_counter[0] > 8:
                    ui["state"] = "error"
                    status.configure(text="后台服务未响应", fg="#b91c1c")
                    detail.configure(text="请关闭窗口后重新双击 USB 副屏（或者重新运行 USB-Display.cmd）。")
                    btn.configure(text="重试连接", state="normal")
                else:
                    detail.configure(text="正在重新连接电脑端后台服务…")
            else:
                alive_counter[0] = 0
                apply_status(st)
        except Exception as e:
            detail.configure(text="状态读取失败：" + str(e))
        root.after(700, poll)

    def do_start():
        ui["busy"] = True
        status.configure(text="正在唤醒平板接收端…", fg="#92400e")
        detail.configure(text="无需在平板上操作，后台服务会经数据线启动它。")
        btn.configure(state="disabled")
        root.update_idletasks()

        def th():
            try:
                st = alive()
                if st is None:
                    st = ensure_agent()
                st = api("/start", "POST", timeout=10)
                err = None
            except Exception as e:
                err = str(e)
            root.after(0, lambda: started(err))
        import threading
        threading.Thread(target=th, daemon=True).start()

    def started(err):
        ui["busy"] = False
        if err:
            ui["state"] = "error"
            status.configure(text="启动失败", fg="#b91c1c")
            detail.configure(text=err[:300])
            btn.configure(text="重试", state="normal", bg="#2563eb")
        else:
            poll_now()

    def poll_now():
        try:
            st = alive()
            if st is not None:
                apply_status(st)
        except Exception:
            pass

    def on_button():
        disable_touch()
        s = ui["state"]
        if ui["busy"]:
            return
        if s in ("error", "idle"):
            do_start()
        elif s in ("running", "starting", "reconnecting"):
            ui["busy"] = True
            ui["stop_after"] = not compact.winfo_viewable()
            btn.configure(state="disabled", text="正在关闭…")
            try:
                api("/stop", "POST")
            except Exception as e:
                detail.configure(text="关闭请求发送失败：" + str(e))
            ui["busy"] = False

    def on_close():
        disable_touch()
        s = ui["state"]
        if s in ("running", "starting", "reconnecting", "stopping"):
            if not messagebox.askyesno("USB 副屏", "要断开平板并收起虚拟副屏吗？"):
                return
            try:
                api("/stop", "POST")
            except Exception:
                pass
        root.destroy()

    btn.configure(command=on_button)
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(150, do_start)
    root.after(700, poll)
    root.mainloop()
    if bridge:
        bridge.stop()
    return 0


def main():
    global HTTP
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--start", action="store_true")
    ap.add_argument("--stop", action="store_true")
    a = ap.parse_args()
    if a.status or a.start or a.stop:
        action = "status" if a.status else "start" if a.start else "stop"
        return cli_action(action)
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
