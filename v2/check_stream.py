"""Read-only USB power and video sampler. Prints aggregates only."""
from ags_release import remote
import sys
seconds=int(sys.argv[1]) if len(sys.argv)>1 else 60
assert 5<=seconds<=300
print(remote("""from pathlib import Path
import time,statistics,json
b=Path('/sys/class/power_supply/smb1360-battery')
a=[]
for i in range("""+str(seconds)+"""):
    s=json.loads(Path('/run/user/10000/usb-display/receiver.state').read_text())
    a.append((s.get('pid'),s.get('frames'),s.get('skipped'),s.get('elapsed'),s.get('mbps'),int((b/'current_now').read_text())/1000,(b/'status').read_text().strip(),next(Path('/sys/class/udc').glob('*/state')).read_text().strip(),int((b/'capacity').read_text()),int((b/'temp').read_text())/10))
    time.sleep(1)
print(a[0],a[-1])
print('power',statistics.median(x[5] for x in a),min(x[5] for x in a),max(x[5] for x in a),'negative',sum(x[5]<0 for x in a),'states',set(x[6:8] for x in a))
if len(set(x[0] for x in a))==1 and all(x[3] for x in a):
 print('fps',1000*(a[-1][1]-a[0][1])/(a[-1][3]-a[0][3]),'skips',a[-1][2]-a[0][2])
"""))
