"""Apply a static, low-overhead desktop skin on the tablet, keeping originals."""
from pathlib import Path
import cairo, subprocess as sp, shutil
home=Path.home()
backup=home/'.local/share/ags-original'
backup.mkdir(parents=True,exist_ok=True)
def config(channel,key,typ,value):
    cmd=['xfconf-query','-c',channel,'-p','/'+key]
    prev=sp.run(cmd,capture_output=True,text=True)
    old=backup/(channel+'-'+key.replace('/','-'))
    if not old.exists():old.write_text(prev.stdout)
    sp.run(cmd+([] if prev.returncode==0 else ['-n','-t',typ])+['-s',str(value)],check=True)
wall=home/'.local/share/ags-tide.png'
im=cairo.ImageSurface(cairo.FORMAT_RGB24,1280,800)
c=cairo.Context(im)
g=cairo.LinearGradient(0,0,1140,780)
g.add_color_stop_rgb(0,.06,.11,.19)
g.add_color_stop_rgb(.6,.14,.3,.39)
g.add_color_stop_rgb(1,.35,.55,.61)
c.set_source(g);c.paint()
for i,(a,b,d) in enumerate([('9fdad0','27697e',0),('88c1d3','1b3c61',90),('407ba0','121e38',175),('243c63','101829',280)]):
    c.move_to(-40,445+d)
    c.curve_to(425,810+d,685,60+d,1320,150+d)
    c.line_to(1320,810);c.line_to(-40,810)
    g=cairo.LinearGradient(650,230+d,780,570+d)
    for t,col in enumerate((a,b)):g.add_color_stop_rgb(t,*(v/255 for v in bytes.fromhex(col)))
    c.set_source(g);c.fill()
im.write_to_png(str(wall))
for name in ['monitorDSI-1','monitor0']:
    config('xfce4-desktop','backdrop/screen0/'+name+'/workspace0/last-image','string',wall)
css=home/'.config/gtk-3.0/gtk.css'
if not (backup/'gtk.css').exists():shutil.copy2(css,backup/'gtk.css')
css.write_text((backup/'gtk.css').read_text()+"""
.xfce4-panel, .xfce4-panel.background { background: #142334; color: #f0f6ff; border: none; }
.xfce4-panel label, .xfce4-panel image { color:#eff6ff; }
.xfce4-panel button { border-radius: 12px; padding: 3px; }
.xfce4-panel button:hover { background: #294459; }
XfdesktopIconView.view, XfdesktopIconView.view label, xfdesktop-icon-view.view {
 background-color: transparent; color: white; text-shadow: 0 1px 3px #0e1826; }
XfdesktopIconView.view:selected { background-color: #275875; }
menuitem { padding: 8px 12px; }
headerbar button { min-height:32px; min-width:32px; border-radius:10px; }
scrollbar slider { min-width:9px; min-height:9px; }
""")
for key,typ,val in [('Net/ThemeName','string','Adwaita-dark'),('Net/IconThemeName','string','Adwaita'),('Gtk/FontName','string','Sans 11'),('Gtk/EnableAnimations','bool','true')]:
    config('xsettings',key,typ,val)
sp.run(['xfdesktop','--reload'])
for profile in (home/'.config/mozilla/firefox').glob('*.default-release'):
    prefs=profile/'user.js'
    if prefs.exists():continue
    shutil.copy2(profile/'prefs.js',backup/(profile.name+'-prefs.js'))
    prefs.write_text('''// AGS lightweight start page
user_pref("browser.startup.homepage", "about:blank");
user_pref("browser.newtabpage.enabled", false);
user_pref("browser.startup.page", 0);
user_pref("ui.prefersReducedMotion", 1);
user_pref("general.smoothScroll", true);
user_pref("browser.tabs.animate", false);
''')
