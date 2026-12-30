"""XFCE dock action. Reuse the browser and serialize cold starts."""
import fcntl, os, subprocess as sp, time
from pathlib import Path

def window():
    result=sp.run(['xdotool','search','--class','^firefox$'],capture_output=True,text=True)
    for wid in reversed(result.stdout.split()):
        sizes=sp.run(['xdotool','getwindowgeometry','--shell',wid],capture_output=True,text=True)
        size=dict(line.split('=',1) for line in sizes.stdout.splitlines() if '=' in line)
        if int(size.get('WIDTH',0))>120 and int(size.get('HEIGHT',0))>80:
            return wid

def main():
    with (Path(os.environ['XDG_RUNTIME_DIR'])/'ags-firefox.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        wid=window()
        if wid:
            if sp.call(['xdotool','windowactivate',wid])==0:return
        sp.Popen(['notify-send','-t','3000','-i','firefox','正在打开 Firefox','首次启动需要几秒钟'])
        sp.Popen(['firefox'],start_new_session=True,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        for _ in range(60):
            time.sleep(.25)
            if window():return
if __name__=='__main__':main()
