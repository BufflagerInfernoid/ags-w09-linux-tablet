"""Fixed media actions and explicitly configured local application launches."""
import ctypes as C
import json
import os
from pathlib import Path
import subprocess as sp

MEDIA={"play_pause":0xB3,"previous":0xB1,"next":0xB0,"volume_up":0xAF,"volume_down":0xAE,"mute":0xAD}
CONFIG=Path(__file__).parent/"runtime"/"host-actions.json"

def invoke(action):
    if action in MEDIA:
        key=MEDIA[action]
        C.windll.user32.keybd_event(key,0,0,0)
        C.windll.user32.keybd_event(key,0,2,0)
        return
    if action=="task_manager":
        sp.Popen([str(Path(os.environ["SystemRoot"])/"System32"/"Taskmgr.exe")])
        return
    cfg=json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    path=Path(cfg.get(action,""))
    if not path.is_absolute() or path.suffix.lower() not in (".exe",".lnk") or not path.is_file():
        raise ValueError("快捷入口未配置")
    os.startfile(path)
