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
from mutagen.id3 import ID3, TDAT, TYER  # noqa: E402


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

    def test_id3v23_other_frames_and_version_preserved(self):
        # v2.3 檔只改演出者/歌名：版本與 TYER/TDAT 原樣保留。
        src = os.path.join(self.tmp, "a-b.mp3")
        _make_dummy_mp3(src)
        tags = ID3()
        tags.add(TYER(0, ["2003"]))
        tags.add(TDAT(0, ["0102"]))
        tags.save(src, v2_version=3)
        res = tagger.apply(src, "蔡依林", "說愛你")
        after = ID3(res.new_path, translate=False)
        self.assertEqual(after.version[:2], (2, 3))
        self.assertEqual(sorted(after.keys()), ["TDAT", "TIT2", "TPE1", "TYER"])
        self.assertEqual(tagger.read_tags(res.new_path), ("蔡依林", "說愛你"))

    def test_unchanged_multi_value_artist_not_collapsed(self):
        src = os.path.join(self.tmp, "x.mp3")
        _make_dummy_mp3(src)
        tags = EasyID3()
        tags["artist"] = ["甲", "乙"]
        tags.save(src)
        res = tagger.apply(src, "甲", "歌名")
        self.assertEqual(EasyID3(res.new_path)["artist"], ["甲", "乙"])

    def test_rename_failure_leaves_tags_untouched(self):
        src = os.path.join(self.tmp, "a-b.mp3")
        _make_dummy_mp3(src)
        with mock.patch.object(tagger.os, "rename", side_effect=PermissionError("in use")):
            res = tagger.apply(src, "甲", "歌名")
        self.assertEqual(res.status, tagger.STATUS_ERROR)
        self.assertEqual(tagger.read_tags(src), (None, None))

    def test_tag_failure_restores_original_name(self):
        src = os.path.join(self.tmp, "a-b.mp3")
        _make_dummy_mp3(src)
        with mock.patch.object(tagger, "write_tags", side_effect=OSError("disk full")):
            res = tagger.apply(src, "甲", "歌名")
        self.assertEqual((res.status, res.new_path), (tagger.STATUS_ERROR, src))
        self.assertEqual(os.listdir(self.tmp), ["a-b.mp3"])


if __name__ == "__main__":
    unittest.main()
