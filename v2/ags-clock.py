"""Recover an unset RTC from the directly connected USB computer."""
import json,socket,time,subprocess,sys
def read_clock():
    with socket.socket() as sock:
        sock.settimeout(3)
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,b'usb0\0')
        sock.connect(('172.16.42.2',8000))
        sock.sendall(b'GET /clock HTTP/1.0\r\nHost: 172.16.42.2\r\n\r\n')
        data=sock.makefile('rb').read(2048)
    epoch=json.loads(data.split(b'\r\n\r\n',1)[1])['utc']
    if type(epoch)!=int or not 1767225600<=epoch<2082758400:raise ValueError(epoch)
    return epoch
if '--test' in sys.argv:print(read_clock())
else:
    while time.time()<1767225600:
        try:
            epoch=read_clock()
            if time.time()<1767225600:time.clock_settime(time.CLOCK_REALTIME,epoch)
            break
        except (ValueError,OSError,IndexError,KeyError,TypeError):time.sleep(20)
