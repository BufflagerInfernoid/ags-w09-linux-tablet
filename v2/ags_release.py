"""Python 3.12. build / deploy / rollback; all packages and backups stay local."""
from pathlib import Path
import subprocess as sp, base64, time, os, sys, json, shutil, hashlib, urllib.request, re
from ags_ssh import ssh_base
root=Path(__file__).resolve().parent
live=Path(os.environ.get("AGS_LIVE",str(root))).resolve()
pc="usb_display_agent.py usb_display_engine.py win32_display.py usb_touch.py ags_audio.py ags_text.py gesture_config.json gesture_rules.py".split()
tab={"tablet_control.py":"v2/tablet_control.py","usb_display_receiver.py":"v2/usb_display_receiver.py","view_fast.c":"view_sync.c"}
def ssh(cmd,data=None):
    return sp.run(ssh_base()+[cmd],input=data,check=True,timeout=330,stdout=sp.PIPE).stdout.decode().strip()
def remote(code):
    return ssh('python3 -c "import base64,sys;exec(base64.b64decode(sys.stdin.buffer.read()))"',base64.b64encode(code.encode()))
def api(name="status"):
    req=urllib.request.Request('http://127.0.0.1:8000/'+name,data=None if name=="status" else b"",headers={"X-AGS-Action":"1"})
    with urllib.request.urlopen(req,timeout=12) as r:return json.load(r)
def build(tag):
    if live==root:raise RuntimeError("set AGS_LIVE to a separate runtime directory")
    from usb_touch import PAYLOAD
    compile(PAYLOAD,"source","exec")
    for n in pc+list(tab):
        if n.endswith(".py"):compile((root/n).read_bytes(),n,"exec")
    local=live.parent/'releases'/tag
    local.mkdir(parents=True,exist_ok=False)
    (local/'old').mkdir()
    for n in pc+list(tab):
        shutil.copy2(root/n,local/n)
        if (live/n).is_file():shutil.copy2(live/n,local/'old'/n)
    d='venus60/releases/'+tag
    ssh('mkdir -p '+d+'/old')
    for n,target in tab.items():
        data=(root/n).read_bytes().replace(b'\r\n',b'\n')
        dest=d+'/'+n
        ssh('cat > '+dest,data)
        assert ssh('sha256sum '+dest).split()[0]==hashlib.sha256(data).hexdigest()
        ssh('cp -p venus60/'+target+' '+d+'/old/'+n)
    ssh('cp -p venus60/view_sync '+d+'/old/view_sync')
    installed=ssh('sha256sum venus60/view_sync.c').split()[0]
    if installed==hashlib.sha256((root/'view_fast.c').read_bytes().replace(b'\r\n',b'\n')).hexdigest():
        ssh('cp -p venus60/view_sync '+d+'/view_sync')
        print('unchanged C, reusing installed viewer')
    else:ssh('cd venus60 && gcc -O2 -Inative -Iheaders/usr/include releases/'+tag+'/view_fast.c -o releases/'+tag+'/view_sync -Lnative/libavcodec -Lnative/libavutil -lavcodec -lavutil -l:libSDL2-2.0.so.0 -l:libEGL.so.1 -l:libGLESv2.so.2')
    print("built",tag,local)
def switch(tag,rollback):
    import psutil
    if live==root:raise RuntimeError("set AGS_LIVE")
    src=live.parent/'releases'/tag
    if rollback:src=src/'old'
    suffix='releases/'+tag+('/old' if rollback else '')
    assert (src/'usb_display_agent.py').is_file()
    assert ssh('test -x venus60/'+suffix+'/view_sync && echo ready')=='ready'
    st=api()
    p=psutil.Process(st['agent_pid'])
    if (live/'usb_display_agent.py').resolve()!=Path(p.cmdline()[1]).resolve():raise RuntimeError('agent path')
    resume=st['state'] in ('running','starting','reconnecting')
    touch=st.get('touch_mode')
    api('stop')
    for _ in range(70):
        if api()['state']=='idle':break
        time.sleep(.4)
    else:raise RuntimeError('stop timeout')
    p.terminate()
    p.wait(8)
    print(remote("""from pathlib import Path
import os,subprocess as s,shutil,signal,time
os.chdir('venus60')
base=Path("""+repr(suffix)+""")
targets="""+repr({**tab,"view_sync":"view_sync"})+"""
for n,t in targets.items():
    if not (base/n).is_file():raise RuntimeError(n)
s.run(['systemctl','--user','stop','usb-display-receiver'],check=True)
if s.run(['systemctl','--user','is-active','ags-shell']).returncode==0:
    s.run(['systemctl','--user','stop','ags-shell'],check=True)
else:
    for f in Path('/proc').glob('[0-9]*/cmdline'):
        try:args=f.read_bytes().split(bytes([0]))
        except OSError:continue
        if args[1:3]==[b'/home/user/venus60/v2/tablet_control.py',b'background']:
            os.kill(int(f.parent.name),signal.SIGTERM)
time.sleep(.5)
for n,t in targets.items():
    shutil.copy2(base/n,t+'.ags-new')
    os.replace(t+'.ags-new',t)
s.run(['systemctl','--user','start','usb-display-receiver'],check=True)
s.run(['systemd-run','--user','--unit','ags-shell','--setenv=DISPLAY=:0','--setenv=XAUTHORITY=/home/user/.Xauthority','python3','/home/user/venus60/v2/tablet_control.py','background'],check=True)
"""))
    for n in pc+list(tab):
        if (src/n).is_file():shutil.copy2(src/n,live/n)
    sp.Popen([str(Path(sys.executable).with_name("pythonw.exe")),str(live/'usb_display_agent.py')],cwd=live,creationflags=sp.CREATE_NO_WINDOW,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    for _ in range(25):
        time.sleep(.4)
        try:api();break
        except OSError:pass
    print("installed",src,api()['state'])
    if resume:
        api('start')
        for _ in range(60):
            time.sleep(.5)
            st=api()
            if (st.get('engine_state') or {}).get('state')=='running':
                if touch:api("touch/on")
                print("stream resumed");return
        raise RuntimeError('verify stream')
if __name__=="__main__":
    mode,tag=sys.argv[1:]
    if not re.fullmatch('[A-Za-z0-9_-]+',tag):raise ValueError('tag')
    if mode=='build':build(tag)
    elif mode in ('deploy','rollback'):switch(tag,mode=='rollback')
    else:raise ValueError('mode')
