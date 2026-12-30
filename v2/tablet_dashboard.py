"""Touch-first 1280x800 monitor. Draw only on new samples or interaction."""
import math, time, cairo
from collections import deque
import gi
gi.require_version("PangoCairo","1.0")
from gi.repository import Gtk, Gdk, GLib, Pango, PangoCairo

WHITE='#f3f7ff'
DIM='#a8b7ca'
BLUE='#73beff'
MINT='#54e2bc'
LILAC='#b1a0ff'
GOLD='#ffbf7f'
TAU=math.tau

def rgb(s):
    return tuple(i/255 for i in bytes.fromhex(s[1:]))

def fmt(v,digits=0):
    return '—' if v is None else f'{v:.{digits}f}'

def speed(v):
    if v is None:return '—',''
    if v<1:return fmt(v*1000,1),'KB/s'
    return fmt(v,2),'MB/s'

class Dashboard:
    def __init__(self,fetch,worker,close,battery):
        self.fetch,self.worker,self.close,self.battery=fetch,worker,close,battery
        self.win=Gtk.Window(title='AGS Dashboard')
        self.win.set_decorated(False)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_keep_above(True)
        self.win.set_default_size(1280,800)
        self.win.fullscreen()
        self.win.connect('delete-event',lambda *_:(close(),True)[1])
        self.win.connect('key-press-event',lambda _,e:(close(),True)[1] if e.keyval==Gdk.KEY_Escape else False)
        self.area=Gtk.DrawingArea()
        self.win.add(self.area)
        self.area.connect('draw',self.draw)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
        self.area.connect('button-press-event',self.tap)
        self.series=deque(maxlen=165)
        self.range=60
        self.busy=False
        self.timer=None
        self.model={}
        self.status='连接中'
        self.fonts={}
        self.last=0
    def show(self):
        if time.monotonic()-self.last>6:
            self.series.clear()
            self.model={}
            self.status='连接中'
        self.win.show_all()
        self.win.present()
        if not self.timer:self.timer=GLib.timeout_add(2000,self.refresh)
        self.refresh()
    def hide(self):
        self.win.hide()
        if self.timer:GLib.source_remove(self.timer)
        self.timer=None
    def tap(self,widget,event):
        x=event.x*1280/widget.get_allocated_width()
        y=event.y*800/widget.get_allocated_height()
        if x<108 and y<99:self.close()
        elif 480<=x<800 and y<96:
            self.range=60 if x<640 else 300
            self.area.queue_draw()
        elif self.status=='已断开':self.refresh()
        return True
    def refresh(self):
        if not self.busy and self.win.get_visible():
            self.busy=True
            self.worker(lambda:self.fetch('metrics'),self.receive)
        return True
    def receive(self,value):
        self.busy=False
        if not self.win.get_visible():return
        now=time.monotonic()
        if self.last and now-self.last>6:self.series.clear()
        if not isinstance(value,dict) or not value.get('ram_total'):
            self.status='已断开'
            self.model={}
            self.series.clear()
        else:
            self.status='已连接'
            value['mem']=100*value['ram']/value['ram_total']
            self.model=value
            if not self.series or value.get('clock')!=self.series[-1][1].get('clock'):
                self.series.append((now,value))
            self.last=now
        self.area.queue_draw()
    def color(self,c,a=1):
        self.cr.set_source_rgba(*rgb(c),a)
    def box(self,x,y,w,h,r,c,alpha=1):
        cr=self.cr
        cr.new_sub_path()
        for i,(a,b) in enumerate(((x+w-r,y+r),(x+w-r,y+h-r),(x+r,y+h-r),(x+r,y+r))):
            cr.arc(a,b,r,(i-1)*TAU/4,i*TAU/4)
        cr.close_path()
        self.color(c,alpha)
        cr.fill()
    def txt(self,x,y,t,size=18,color=WHITE,bold=False,align=0):
        layout=self.layout
        key=(size,bold)
        if key not in self.fonts:
            font=Pango.FontDescription('Sans Bold' if bold else 'Sans')
            font.set_absolute_size(size*Pango.SCALE)
            self.fonts[key]=font
        layout.set_font_description(self.fonts[key])
        layout.set_text(str(t),-1)
        w,h=layout.get_pixel_size()
        self.color(color)
        self.cr.move_to(round(x-w*align),round(y-h/2))
        PangoCairo.show_layout(self.cr,layout)
        return w
    def line(self,x,y,x2,y2,c,alpha=1,width=1):
        cr=self.cr
        self.color(c,alpha)
        cr.set_line_width(width)
        cr.move_to(x,y);cr.line_to(x2,y2);cr.stroke()
    def card(self,x,y,w,h):
        self.box(x,y,w,h,26,WHITE,.09)
        self.box(x+1,y+1,w-2,h-2,25,'#152337')
    def chart(self,x,y,w,h,keys,cap):
        cr=self.cr
        for fraction in (0,.5,1):
            self.line(x,y+h*fraction,x+w,y+h*fraction,DIM,.16)
        for key,c in keys:
            pts=[(x+w*(1-(self.now-t)/self.range),y+h*(1-min(1,max(0,m[key]/cap))))
                 for t,m in self.samples if m.get(key) is not None]
            if not pts:continue
            cr.new_path()
            for px,py in pts:cr.line_to(px,py)
            cr.set_line_width(2.8)
            self.color(c);cr.stroke_preserve()
            cr.line_to(pts[-1][0],y+h);cr.line_to(pts[0][0],y+h);cr.close_path()
            fill=cairo.LinearGradient(0,y,0,y+h)
            fill.add_color_stop_rgba(0,*rgb(c),.35)
            fill.add_color_stop_rgba(1,*rgb(c),.03)
            cr.set_source(fill);cr.fill()
            self.color(c);cr.arc(*pts[-1],4.5,0,TAU);cr.fill()
    def tile(self,x,title,key,name,c):
        cr=self.cr
        self.card(x,112,390,314)
        val=self.model.get(key)
        self.txt(x+26,151,title,21,WHITE,True)
        self.txt(x+26,186,name,17,DIM)
        end=self.txt(x+23,244,fmt(val),62,c,True)
        self.txt(x+31+end,255,'%',25,c,True)
        for f,alpha in ((1,.15),((val or 0)/100,1)):
            if f<=0:continue
            cr.new_path()
            cr.arc(x+307,211,49,-TAU/4,TAU*(f-.25))
            self.color(c,alpha);cr.set_line_width(12);cr.stroke()
        if key=="mem" and val is not None and val>=90:
            self.txt(x+307,211,"偏高",17,GOLD,True,.5)
        self.chart(x+27,298,336,66,[(key,c)],100)
        values=[v[key] for _,v in self.samples if v.get(key)!=None]
        avg=sum(values)/len(values) if values else None
        self.txt(x+26,395,'平均  '+fmt(avg)+'%',17,DIM)
        self.txt(x+364,395,'峰值  '+fmt(max(values,default=None))+'%',17,DIM,False,1)
    def draw(self,widget,cr):
        self.cr=cr
        cr.scale(widget.get_allocated_width()/1280,widget.get_allocated_height()/800)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        self.layout=PangoCairo.create_layout(cr)
        self.now=time.monotonic()
        self.samples=[(t,m) for t,m in self.series if self.now-t<self.range]
        bg=cairo.LinearGradient(0,0,1280,800)
        bg.add_color_stop_rgb(0,.06,.12,.18);bg.add_color_stop_rgb(1,.035,.063,.113)
        cr.set_source(bg);cr.paint()
        self.box(34,26,58,58,29,WHITE,.09)
        self.line(68,44,56,55,WHITE,1,3)
        self.line(56,55,68,66,WHITE,1,3)
        self.txt(110,54,'电脑监看',29,WHITE,True)
        self.box(480,26,320,58,29,WHITE,.06)
        for i,d in enumerate([60,300]):
            if self.range==d:self.box(485+i*155,31,155,48,24,'#34506b')
            self.txt(562+i*155,55,'近 '+str(d//60)+' 分钟',18,WHITE if self.range==d else DIM,True,.5)
        self.box(868,50,11,11,5,MINT if self.status=='已连接' else GOLD)
        self.txt(891,55,'USB '+self.status,18)
        try:battery=(self.battery/'capacity').read_text().strip()+'%'
        except OSError:battery='—'
        self.txt(1024,55,'平板 '+battery,18,DIM)
        self.txt(1245,54,time.strftime('%H:%M'),28,WHITE,True,1)
        m=self.model
        self.tile(35,'处理器   CPU','cpu',m.get('processor','等待电脑数据')[:27],BLUE)
        self.tile(445,'显卡   GPU','gpu',m.get('graphics','等待电脑数据')[:25],MINT)
        self.tile(855,'内存   RAM','mem',fmt(m.get('ram'),1)+' / '+fmt(m.get('ram_total'),1)+' GiB',LILAC)
        self.card(35,446,800,318)
        self.txt(62,487,'网络速率',21,WHITE,True)
        self.txt(807,487,'不含 USB 投屏流量',16,DIM,False,1)
        for i,(key,color,label) in enumerate([('down',BLUE,'下载'),('up',MINT,'上传')]):
            x=62+i*386
            self.txt(x,549,label,19,color,True)
            v,unit=speed(m.get(key))
            width=self.txt(x+62,545,v,38,WHITE,True)
            self.txt(x+72+width,552,unit,17,DIM)
        cap=max([.01]+[v[k] for _,v in self.samples for k in ['up','down']])*1.1
        self.chart(64,598,743,105,[('down',BLUE),('up',MINT)],cap)
        self.txt(62,733,str(self.range//60)+' 分钟前',16,DIM)
        self.txt(807,733,'现在',16,DIM,False,1)
        self.card(855,446,390,318)
        self.txt(881,487,'显卡状态',21,WHITE,True)
        for i,(label,k,u) in enumerate([('核心温度','temp','°C'),('当前功耗','power','W')]):
            x=881+181*i
            self.txt(x,539,label,17,DIM)
            val=m.get(k)
            width=self.txt(x,581,fmt(val,i),34,GOLD if k=='temp' and (val or 0)>=85 else WHITE,True)
            self.txt(x+width+6,586,u,20,DIM)
        self.line(882,623,1218,623,DIM,.18)
        self.txt(882,661,'显存',18,DIM)
        used,total=m.get('vram'),m.get('vram_total')
        self.txt(1218,661,(f'{used/1024:.1f} / {total/1024:.1f} GiB' if total and used!=None else '暂无数据'),19,WHITE,True,1)
        self.box(882,703,336,12,6,WHITE,.12)
        if used and total:self.box(882,703,max(12,336*min(1,used/total)),12,6,MINT)
        if self.status=='已断开':
            self.box(340,365,600,70,22,'#293e54')
            self.txt(640,400,'电脑未连接，请检查 USB 数据线 · 轻触重试',21,WHITE,True,.5)
        self.cr=self.layout=None
        return False
