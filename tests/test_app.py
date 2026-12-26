# -*- coding: utf-8 -*-
"""
test_app.py — GUI 預覽階段的重名偵測（隱藏 Tk 視窗；無顯示環境自動 skip）

不碰硬碟：tagger.read_tags 以 mock 提供標籤，路徑皆為虛構。
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk  # noqa: E402

import app  # noqa: E402

FAKE_DIR = os.path.join(os.path.abspath(os.sep), "fake_music", "tag")
TAGS = {
    # 天空 的標籤歌名誤標為「小船」→ 會與真正的 小船 撞名。
    "163braces-天空.flac": ("163braces", "小船"),
    "163braces-小船.flac": ("163braces", "小船"),
    "孟维来 - 野人.flac": ("孟维来", "野人"),
}


def _fake_read_tags(path):
    return TAGS[os.path.basename(path)]


class TestDuplicateDetection(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - 無顯示環境
            self.skipTest(f"無 Tk 顯示環境：{exc}")
        self.root.withdraw()
        self.ui = app.AudioTagSurgeonApp(self.root)
        paths = [os.path.join(FAKE_DIR, n) for n in TAGS]
        with mock.patch.object(app.tagger, "read_tags", side_effect=_fake_read_tags):
            self.ui.add_paths(paths)

    def tearDown(self):
        self.root.destroy()

    def _row(self, name):
        return next(r for r in self.ui.rows if os.path.basename(r["path"]) == name)

    def test_duplicates_marked_and_unchecked(self):
        for name in ("163braces-天空.flac", "163braces-小船.flac"):
            row = self._row(name)
            self.assertEqual(row["status"], app.ST_DUPLICATE, name)
            self.assertFalse(row["selected"], name)
            self.assertEqual(self.ui.tree.set(row["tree_id"], "status"), app.ST_DUPLICATE)
        # 不相干的檔不受影響，仍可寫入。
        other = self._row("孟维来 - 野人.flac")
        self.assertEqual(other["status"], app.ST_PENDING)
        self.assertTrue(other["selected"])
        self.assertEqual(str(self.ui.confirm_btn.cget("state")), "normal")

    def test_toggle_all_ignores_duplicates(self):
        # 全選/全不選不可把重名列勾回來。
        self.ui.on_toggle_all()
        self.ui.on_toggle_all()
        for name in ("163braces-天空.flac", "163braces-小船.flac"):
            self.assertFalse(self._row(name)["selected"], name)

    def test_manual_edit_resolves_duplicate(self):
        # 手動把 天空 的歌名改回「天空」→ 兩列皆解除重名、回到待修改並勾選。
        self.ui.apply_manual_edit(self._row("163braces-天空.flac"), "title", "天空")
        for name in ("163braces-天空.flac", "163braces-小船.flac"):
            row = self._row(name)
            self.assertEqual(row["status"], app.ST_PENDING, name)
            self.assertTrue(row["selected"], name)

    def test_clearing_duplicate_restores_user_uncheck(self):
        # 使用者先取消勾選 野人；改名使其重名、再改回 → 解除後仍維持「未勾選」。
        other = self._row("孟维来 - 野人.flac")
        other["selected"] = False
        dup_maker = self._row("163braces-小船.flac")
        self.ui.apply_manual_edit(dup_maker, "artist", "孟維來")
        self.ui.apply_manual_edit(dup_maker, "title", "野人")
        self.assertEqual(other["status"], app.ST_DUPLICATE)
        self.ui.apply_manual_edit(dup_maker, "title", "小船")
        self.assertEqual(other["status"], app.ST_PENDING)
        self.assertFalse(other["selected"])
        self.assertEqual(self.ui.tree.set(other["tree_id"], "sel"), "☐")

    def test_confirm_never_writes_duplicates(self):
        # 確認修改只處理待修改且勾選者；重名列絕不送進 tagger.apply。
        with mock.patch.object(app.messagebox, "askyesno", return_value=True), \
             mock.patch.object(app.messagebox, "showinfo"), \
             mock.patch.object(app.tagger, "apply",
                               return_value=app.tagger.ApplyResult(
                                   app.tagger.STATUS_OK, os.path.join(FAKE_DIR, "x.flac"))) as ap:
            self.ui.on_confirm()
        called = [os.path.basename(c.args[0]) for c in ap.call_args_list]
        self.assertEqual(called, ["孟维来 - 野人.flac"])

    def test_confirm_button_stays_usable_for_remaining_items(self):
        # 只處理部分勾選後，剩下的待修改項仍可接著確認。
        self.ui.apply_manual_edit(self._row("163braces-天空.flac"), "title", "天空")
        self._row("孟维来 - 野人.flac")["selected"] = False
        with mock.patch.object(app.messagebox, "askyesno", return_value=True), \
             mock.patch.object(app.messagebox, "showinfo"), \
             mock.patch.object(app.tagger, "apply",
                               return_value=app.tagger.ApplyResult(
                                   app.tagger.STATUS_OK, os.path.join(FAKE_DIR, "x.flac"))):
            self.ui.on_confirm()
        self.assertEqual(str(self.ui.confirm_btn.cget("state")), "normal")


class TestCollisionWithUnchangedFile(unittest.TestCase):
    """待修改檔的目標名 = 清單中「無須修改」檔的現有檔名 → 預覽即標重名。"""

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - 無顯示環境
            self.skipTest(f"無 Tk 顯示環境：{exc}")
        self.root.withdraw()
        self.ui = app.AudioTagSurgeonApp(self.root)
        tags = {
            "163braces - 小船.flac": ("163braces", "小船"),   # 已正確 → 無須修改
            "163braces-天空.flac": ("163braces", "小船"),     # 標籤寫錯 → 目標撞上上面那檔
        }
        paths = [os.path.join(FAKE_DIR, n) for n in tags]
        with mock.patch.object(app.tagger, "read_tags",
                               side_effect=lambda p: tags[os.path.basename(p)]):
            self.ui.add_paths(paths)

    def tearDown(self):
        self.root.destroy()

    def test_marked_duplicate(self):
        by_name = {os.path.basename(r["path"]): r for r in self.ui.rows}
        self.assertEqual(by_name["163braces - 小船.flac"]["status"], app.ST_SKIP)
        self.assertEqual(by_name["163braces-天空.flac"]["status"], app.ST_DUPLICATE)
        self.assertFalse(by_name["163braces-天空.flac"]["selected"])
        self.assertEqual(str(self.ui.confirm_btn.cget("state")), "disabled")


if __name__ == "__main__":
    unittest.main()
