"""USB dashboard. Shared counters across ThreadingHTTPServer request threads."""
import time, threading, subprocess, psutil, shutil, winreg

lock = threading.Lock()
cached = {}
previous = None
try:
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        processor = winreg.QueryValueEx(key, "ProcessorNameString")[0].split(" with ")[0].strip()
except OSError:
    processor = "CPU"

def snapshot():
    usb = {name for name, addrs in psutil.net_if_addrs().items()
           if any(a.address == "172.16.42.2" for a in addrs)}
    net = {k:v for k,v in psutil.net_io_counters(pernic=True).items() if k not in usb}
    return time.monotonic(), psutil.cpu_times(), net

def metrics():
    global previous
    with lock:
        if previous and time.monotonic()-previous[0] < 1.6:
            return dict(cached)
        if not previous or time.monotonic()-previous[0] > 6:
            previous = snapshot()
            time.sleep(.22)
        now, cpu, net = snapshot()
        stamp, old, prevnet = previous
        previous = now, cpu, net
        busy = cpu.user-old.user + cpu.system-old.system
        total = busy + cpu.idle-old.idle
        def rate(field):
            delta = sum(max(0,getattr(net[k],field)-getattr(prevnet[k],field))
                        for k in net.keys() & prevnet.keys())
            return round(delta/max(.01,now-stamp)/1e6, 4)
        mem = psutil.virtual_memory()
        cached.update(cpu=round(100*busy/total,1) if total>0 else None,
                      processor=processor,threads=psutil.cpu_count(),ram=round(mem.used/2**30,2),
                      ram_total=round(mem.total/2**30,2),down=rate('bytes_recv'),up=rate('bytes_sent'),
                      gpu=None,vram=None,vram_total=None,temp=None,power=None,graphics="GPU")
        try:
            output=subprocess.check_output([shutil.which("nvidia-smi") or "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits"],stderr=subprocess.DEVNULL,timeout=1.5,
                creationflags=subprocess.CREATE_NO_WINDOW)
            name,*values=output.decode().splitlines()[0].split(", ")
            cached["graphics"]=name.replace("NVIDIA GeForce ","").replace(" Laptop GPU","")
            for k,v in zip(("gpu","vram","vram_total","temp","power"),values):
                try:cached[k]=round(float(v),1)
                except ValueError:pass
        except (OSError,subprocess.SubprocessError,ValueError,IndexError):
            pass
        cached['clock']=time.time()
        return dict(cached)
