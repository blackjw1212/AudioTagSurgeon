# -*- coding: utf-8 -*-
"""
test_tagger.py — tagger.apply 衝突預檢測試（以暫存目錄中的 dummy 檔進行）

執行： python -m pytest tests/
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tagger  # noqa: E402
from mutagen.easyid3 import EasyID3  # noqa: E402


def _make_dummy_mp3(path):
    # 以 MPEG frame sync 位元組構成一個 mutagen 可接受的最小 MP3（同 manual_e2e）。
    with open(path, "wb") as f:
        f.write(b"\xff\xfb\x90\x00" + b"\x00" * 800)


class TestApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ats_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_conflict_writes_nothing(self):
        # 目標檔名已被其他檔佔用 → 回 CONFLICT，且「標籤完全不寫」、原檔不動。
        src = os.path.join(self.tmp, "蔡依林-说爱你.mp3")
        occupied = os.path.join(self.tmp, "蔡依林 - 說愛你.mp3")
        _make_dummy_mp3(src)
        _make_dummy_mp3(occupied)
        with open(src, "rb") as f:
            before = f.read()

        with mock.patch.object(tagger, "write_tags") as write:
            res = tagger.apply(src, "蔡依林", "說愛你")
            write.assert_not_called()

        self.assertEqual(res.status, tagger.STATUS_CONFLICT)
        self.assertEqual(res.new_path, src)
        with open(src, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_ok_writes_and_renames(self):
        # 正常路徑：寫入標籤並重命名。
        src = os.path.join(self.tmp, "蔡依林-说爱你.mp3")
        _make_dummy_mp3(src)
        res = tagger.apply(src, "蔡依林", "說愛你")
        self.assertEqual(res.status, tagger.STATUS_OK)
        self.assertEqual(os.path.basename(res.new_path), "蔡依林 - 說愛你.mp3")
        self.assertFalse(os.path.exists(src))
        tags = EasyID3(res.new_path)
        self.assertEqual(tags["artist"], ["蔡依林"])
        self.assertEqual(tags["title"], ["說愛你"])

    def test_same_name_is_not_conflict(self):
        # 目標即自身（檔名已正確、只更新標籤）不算衝突。
        src = os.path.join(self.tmp, "蔡依林 - 說愛你.mp3")
        _make_dummy_mp3(src)
        res = tagger.apply(src, "蔡依林", "說愛你")
        self.assertEqual(res.status, tagger.STATUS_OK)
        self.assertEqual(res.new_path, src)
        self.assertEqual(EasyID3(src)["title"], ["說愛你"])


if __name__ == "__main__":
    unittest.main()
