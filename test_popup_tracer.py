#!/usr/bin/env python3
"""Unit tests for the pure (non-win32) logic in popup_tracer.py.

Runs on any platform, including Linux — no Windows APIs are touched.
Run:  python3 -m pytest test_popup_tracer.py -v
   or python3 -m unittest test_popup_tracer -v
"""
import unittest

from popup_tracer import (
    WindowInfo,
    format_report,
    format_window,
    parse_window_record,
    rank_windows,
    score_popup,
)


def ad_popup(**overrides):
    data = dict(
        hwnd=0x1234, title="恭喜你中奖了！免费领取", class_name="Chrome_WidgetWin_1",
        left=100, top=100, right=500, bottom=400, visible=True, pid=4242,
        exe=r"C:\Users\test\AppData\Roaming\adware\ad.exe",
        process_name="ad.exe", topmost=True, tool_window=True,
    )
    data.update(overrides)
    return WindowInfo(**data)


class TestScoring(unittest.TestCase):
    def test_ad_popup_scores_high(self):
        score, reasons = score_popup(ad_popup())
        self.assertGreaterEqual(score, 5)
        self.assertTrue(any("topmost" in r for r in reasons))

    def test_invisible_window_never_a_popup(self):
        score, _ = score_popup(ad_popup(visible=False))
        self.assertEqual(score, -100)

    def test_fullscreen_system_window_scores_low(self):
        score, _ = score_popup(ad_popup(
            title="Desktop", class_name="Progman", process_name="explorer.exe",
            topmost=False, tool_window=False, left=0, top=0, right=1920, bottom=1080,
        ))
        self.assertLess(score, 0)

    def test_small_topmost_window_beats_large_window(self):
        small = score_popup(ad_popup())[0]
        large = score_popup(ad_popup(topmost=False, tool_window=False,
                                     left=0, top=0, right=1920, bottom=1080))[0]
        self.assertGreater(small, large)

    def test_ranking_orders_most_popup_like_first(self):
        ranked = rank_windows([ad_popup(title="Notepad", topmost=False, tool_window=False),
                               ad_popup()])
        self.assertEqual(ranked[0][2].title, "恭喜你中奖了！免费领取")


class TestParsingAndFormatting(unittest.TestCase):
    def test_parse_window_record_coerces_types_and_ignores_unknown(self):
        w = parse_window_record({"hwnd": "4660", "pid": "4242", "title": "Hi",
                                 "visible": 1, "bogus_field": "ignored"})
        self.assertEqual((w.hwnd, w.pid, w.title, w.visible), (4660, 4242, "Hi", True))

    def test_parse_window_record_bad_numbers_default_to_zero(self):
        w = parse_window_record({"hwnd": "not-a-number", "pid": None})
        self.assertEqual((w.hwnd, w.pid), (0, 0))

    def test_format_window_contains_pid_title_and_exe(self):
        text = format_window(ad_popup(), score=9)
        self.assertIn("pid=4242", text)
        self.assertIn("ad.exe", text)
        self.assertIn("score=9", text)

    def test_format_report_empty_when_nothing_meets_min_score(self):
        text = format_report([ad_popup()], min_score=999)
        self.assertIn("No windows scored", text)

    def test_format_report_lists_candidates(self):
        text = format_report([ad_popup(), ad_popup(title="Calculator")])
        self.assertIn("2 window(s) shown", text)

    def test_window_dimensions(self):
        w = ad_popup()
        self.assertEqual((w.width, w.height, w.area), (400, 300, 120_000))


if __name__ == "__main__":
    unittest.main()
