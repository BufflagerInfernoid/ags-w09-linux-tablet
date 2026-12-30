r"""Native Windows OpenSSH command line for the AGS-W09 USB NCM link.

The production GUI runs under pythonw.exe; launching wsl.exe from that process
is blocked by the local security policy (PermissionError [WinError 5]).
C:\Windows\System32\OpenSSH\ssh.exe works reliably and is used by both the
control agent and the tablet touch bridge.

Private keys are stored outside the Git repository (never commit them):
  <run-root>/ags-ssh/id_ed25519 and known_hosts_usb (ACL restricted to user),
  or %USERPROFILE%\.ssh\id_ed25519_ags_w09 / known_hosts_ags_w09.
Environment overrides AGS_SSH_KEY / AGS_SSH_KNOWN_HOSTS take precedence.
"""
from __future__ import annotations
import os
from pathlib import Path


def ssh_base() -> list[str]:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
    if not exe.is_file():
        raise FileNotFoundError("找不到 Windows 原生 OpenSSH: " + str(exe))
    run_root = Path(__file__).resolve().parent.parent
    candidates = [
        (os.environ.get("AGS_SSH_KEY"), os.environ.get("AGS_SSH_KNOWN_HOSTS")),
        (run_root / "ags-ssh" / "id_ed25519", run_root / "ags-ssh" / "known_hosts_usb"),
        (Path.home() / ".ssh" / "id_ed25519_ags_w09", Path.home() / ".ssh" / "known_hosts_ags_w09"),
    ]
    key = known = None
    for k, h in candidates:
        if k and h and Path(k).is_file() and Path(h).is_file():
            key, known = str(Path(k)), str(Path(h))
            break
    if not key:
        raise FileNotFoundError(
            "找不到平板 SSH 私钥 / known_hosts（应放在运行目录父级 ags-ssh\\ 或 ~/.ssh，勿入库）"
        )
    return [
        str(exe),
        "-i", key,
        "-o", "UserKnownHostsFile=" + known,
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=4",
        "-o", "StrictHostKeyChecking=yes",
        "user@172.16.42.1",
    ]
