"""Offline tests: do not send input, connect, or change the layout."""
import ast,math,time,unittest
from unittest.mock import patch
from pathlib import Path
import usb_touch as t
from gesture_rules import right_tap,zoom_steps,volume_delta
from usb_display_agent import Agent
import ags_text

class Regression(unittest.TestCase):
    def test_source(self):
        compile(t.PAYLOAD,'embedded','exec')
        self.assertLess(len(t.SSH[-1]),30000)
        self.assertIn("if et in (22, 23)",t.SOURCE)
    def test_taps(self):
        self.assertEqual(right_tap(399,4,.2,t.CFG),'pageup')
        self.assertEqual(right_tap(400,4,.2,t.CFG),'pagedown')
        self.assertIsNone(right_tap(390,30,.1,t.CFG))
        self.assertIsNone(right_tap(410,0,1,t.CFG))
    def test_zoom(self):
        self.assertEqual(zoom_steps(1.12,1,t.CFG),1)
        self.assertEqual(zoom_steps(.88,1,t.CFG),-1)
        self.assertEqual(zoom_steps(1.02,1,t.CFG),0)
    def test_bridge(self):
        b=object.__new__(t.Bridge)
        b.top_at=b.wheel_at=b.top_acc=b.bottom_acc=b.right_acc=b.tv_state=b.tv_at=0
        b.log_note=lambda msg:None
        b.last_fg=('','')
        b.edge_target='volume'
        b.right_window=lambda:123
        with patch.object(t,'focused',return_value=123),patch.object(t.wd.u,'GetForegroundWindow',return_value=123),patch.object(t,'key_combo') as keys,patch.object(t,'send_input_ev') as wheel,patch.object(t,'visible_windows',return_value=['app']) as win:
            for dy in (-20,20):
                b.handle_ctrl(['G','right',str(dy)])
                wheel.assert_called_with((-6*dy)&0xffffffff,0x800)
            keys.assert_not_called()
            wheel.reset_mock()
            for strip,amt,key in [('top',18,0xaf)]:
                b.handle_ctrl(['G',strip,str(amt)])
                keys.assert_called_with(key)
            wheel.assert_not_called()
            b.handle_ctrl(['G','bottom','40'])
            wheel.assert_called_once_with(120,0x1000)
            for cmd,vk in [('pageup',33),('pagedown',34),('mute',173)]:
                b.handle_ctrl(['C',cmd]);keys.assert_called_with(vk)
            b.handle_ctrl(['G','left','up']);keys.assert_called_with(91,9)
            b.handle_ctrl(['G','left','down']);keys.assert_called_with(27)
            b.handle_ctrl(['G','left','down']);keys.assert_called_with(91,68)
            win.return_value=[]
            b.handle_ctrl(['G','left','up']);keys.assert_called_with(91,68)
    def test_gesture(self):
        events=[]
        ns=dict(CFG=t.CFG,right_tap=right_tap,ctrl=events.append,dbg_line=lambda x:None,
                emit_pt=lambda *a:None,clear_edge_active=lambda:None,top_tap_at=0,left_tap_at=0)
        node=next(n for n in ast.parse(t.SOURCE).body if getattr(n,'name','')=='end_stroke')
        exec(compile(ast.Module([node],[]),'source','exec'),ns)
        for y,dist in [(200,2),(560,1),(210,50)]:
            ns['gest']=dict(strip='right',sx=1250,sy=y,maxd=dist,t=2)
            ns['end_stroke'](1250,y,2.2)
        self.assertEqual(events,['C pageup','C pagedown'])
    def test_video_tap(self):
        from unittest.mock import MagicMock
        target=MagicMock()
        target.read_text.return_value="video"
        events=[]
        ns=dict(CFG=t.CFG,ctrl=events.append,dbg_line=lambda x:None,EDGE_TARGET=target,
                emit_pt=lambda *a:None,clear_edge_active=lambda:None,top_tap_at=0,left_tap_at=0,
                edge_active=lambda:True,typing=lambda:False,streaming=lambda:True,multi=None)
        nodes=[n for n in ast.parse(t.SOURCE).body if getattr(n,'name','') in ('end_stroke','flush_top_tap')]
        exec(compile(ast.Module(nodes,[]),'source','exec'),ns)
        def tap(at,d=1,fired=False):
            ns['gest']=dict(strip='top',sx=600,sy=20,maxd=d,t=at,fired=fired)
            ns['end_stroke'](600,20,at+.08)
        flush=ns['flush_top_tap']
        tap(1);flush(1.2)
        self.assertFalse(events)
        flush(1.5);flush(1.6)
        self.assertEqual(events,['C playpause'])
        events.clear()
        tap(2);tap(2.25);flush(3)
        self.assertEqual(events,['T volume'])
        events.clear()
        tap(4,40);flush(5);tap(6,1,True);flush(7)
        tap(8);ns['edge_active']=lambda:False;flush(9)
        ns['edge_active']=lambda:True
        target.read_text.return_value='volume'
        tap(10);flush(11)
        self.assertFalse(events)
        b=object.__new__(t.Bridge)
        with patch.object(t,'key_combo') as key:
            for b.edge_target in ('volume','video'):b.handle_cmd(['C','playpause'])
            key.assert_called_once_with(0xB3)

    def test_text(self):
        with patch.object(ags_text,'focused',return_value=None),patch.object(t.wd.u,'SendInput') as inject:
            self.assertFalse(ags_text.deliver('test'))
            self.assertFalse(ags_text.deliver('test\n'))
            inject.assert_not_called()
    def test_render_hint(self):
        from unittest.mock import MagicMock
        node=next(n for n in ast.parse(Path(__file__).with_name("usb_display_receiver.py").read_bytes()).body if getattr(n,"name","")=="RenderDemand")
        runner=MagicMock()
        ns=dict(subprocess=runner,log=MagicMock())
        exec(compile(ast.Module([node],[]),"receiver","exec"),ns)
        view=MagicMock(pid=456)
        view.poll.return_value=None
        d=ns["RenderDemand"](view)
        d.sample(0,0,0)
        d.sample(1,1,60)
        self.assertFalse(d.enabled)
        d.sample(2,4,55)
        self.assertTrue(d.enabled)
        d.sample(5,4,60)
        self.assertTrue(d.enabled)
        d.sample(6,4,60)
        self.assertFalse(d.enabled)
        self.assertEqual([x.args[0][2] for x in runner.run.call_args_list],["768","0"])

    def test_power_hint(self):
        from unittest.mock import MagicMock
        from collections import deque
        node=next(n for n in ast.parse(Path(__file__).with_name("tablet_control.py").read_bytes()).body if getattr(n,"name","")=="power_hint")
        clock=MagicMock()
        bat=MagicMock()
        data={"capacity":"100","current_now":"-8000","online":"1"}
        bat.__truediv__.side_effect=lambda name:MagicMock(read_text=lambda:data[name])
        ns=dict(BAT=bat,time=clock,current_samples=deque(maxlen=31))
        exec(compile(ast.Module([node],[]),"power","exec"),ns)
        clock.monotonic.return_value=0
        self.assertIn("接近满电",ns["power_hint"]())
        data["current_now"]="-200000"
        for i in range(2,34,2):
            clock.monotonic.return_value=i
            hint=ns["power_hint"]()
        self.assertIn("净放电",hint)
        for i,value in [(34,"0"),(36,"1")]:
            data["online"]=value
            clock.monotonic.return_value=i
            hint=ns["power_hint"]()
        self.assertIn("供电波动",hint)

    def test_stop(self):
        a=Agent()
        a.want=True
        a.state='error'
        self.assertFalse(a.stop()['resume_pending'])
        self.assertEqual(a.start(retry=True)['state'],'idle')
if __name__=='__main__':unittest.main()
