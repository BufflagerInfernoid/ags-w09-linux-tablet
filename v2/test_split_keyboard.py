"""Offline split keyboard regression checks. No real SendInput or SSH."""
import ast
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import ags_text as host


def tablet():
    src = Path(__file__).with_name("tablet_control.py").read_text(encoding="utf8")
    layout = src[src.index("KB_L_POS="):src.index("def _font(")]
    env = {"send_key": Mock(), "kb_da": {"L": Mock(), "R": Mock()}}
    exec(layout, env)
    for node in ast.parse(src).body:
        if getattr(node, "name", "") in ("_kb_label", "_kb_activate", "type_char", "_kb_hit"):
            exec(compile(ast.Module([node], []), "tablet", "exec"), env)
    return env


class SplitKeyboard(unittest.TestCase):
    def test_digit_row(self):
        env = tablet()
        for side, keys in env["_kb_keys"].items():
            for a, b in zip(keys[:6], keys[6:12]):
                self.assertEqual(a["x"] + a["w"]/2, b["x"] + b["w"]/2)
                self.assertAlmostEqual(b["y"] - a["y"] - a["h"], 10)
                self.assertIs(env["_kb_hit"](side, a["x"]+28, a["y"]+22), a)

    def test_mode_packets(self):
        env = tablet()
        keys = {k["base"]: k for k in env["_kb_keys"]["L"]}
        for name in ("英文", "a", "1", "空格", "英文", "a"):
            env["_kb_activate"](keys[name])
        self.assertEqual([a.args[0] for a in env["send_key"].call_args_list],
                         ["ime:cn", "cn:a", "cn:1", "space", "ime:en", "text:a"])

    def test_ime_and_focus(self):
        with patch.object(host, "select_ime", return_value=True) as ime, patch.object(host, "focused", return_value=123) as focus, patch.object(host.wd.u, "GetForegroundWindow", return_value=123), patch.object(host.wd.u, "SendInput", return_value=2) as send:
            self.assertTrue(host.input_packet("@ime:cn"))
            ime.assert_called_with(True)
            self.assertTrue(host.input_packet("@cn:n"))
            self.assertEqual(send.call_count, 1)
            self.assertTrue(host.input_packet("@ime:en"))
            ime.assert_called_with(False)
            self.assertFalse(host.input_packet("@cn:hello"))
            focus.side_effect = [123, 456]
            self.assertFalse(host.input_packet("@cn:a"))
            self.assertEqual(send.call_count, 1)
