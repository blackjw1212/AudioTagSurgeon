# -*- coding: utf-8 -*-
"""
app.py — AudioTagSurgeon Tkinter GUI

流程：選擇/拖入資料夾 -> 深度掃描 .mp3/.flac -> 預覽對照表 -> 確認修改才寫硬碟。
未點「確認修改」前，絕不對硬碟做任何變更。
"""

import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import cleaner
import tagger

# 拖放為選用功能：取得不到 tkinterdnd2 時退化為純按鈕模式。
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    _DND_AVAILABLE = True
except ImportError:
    _DND_AVAILABLE = False

AUDIO_EXTS = (".mp3", ".flac")

# 狀態文字
ST_PENDING = "待修改"
ST_SKIP = "無須修改"
ST_UNPARSABLE = "無法解析"
ST_DONE = "✓ 已完成"
ST_CONFLICT = "✗ 衝突"
ST_ERROR = "✗ 錯誤"
ST_DUPLICATE = "✗ 重名"


class AudioTagSurgeonApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AudioTagSurgeon — 音訊標籤外科手術工具")
        self.root.geometry("980x560")

        # rows: 每列 dict {path, result(ParseResult), status, tree_id}
        self.rows = []

        self._build_widgets()

    # ---------- UI 建構 ----------
    def _build_widgets(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill="x")

        ttk.Button(top, text="選擇資料夾", command=self.on_pick_folder).pack(side="left")
        ttk.Button(top, text="加入檔案", command=self.on_add_files).pack(side="left", padx=(6, 0))
        hint = "（可拖曳資料夾或音訊檔到視窗）" if _DND_AVAILABLE else "（未安裝 tkinterdnd2，拖放停用）"
        ttk.Label(top, text=hint).pack(side="left", padx=8)

        self.folder_var = tk.StringVar(value="尚未選擇資料夾")
        ttk.Label(top, textvariable=self.folder_var, foreground="#555").pack(side="left", padx=8)

        # 對照表
        mid = ttk.Frame(self.root, padding=(8, 0))
        mid.pack(fill="both", expand=True)

        cols = ("sel", "original", "artist", "title", "preview", "status")
        headers = {
            "sel": "修改",
            "original": "原始檔名",
            "artist": "演出者",
            "title": "歌曲名稱",
            "preview": "預覽 (演出者 - 歌曲名稱)",
            "status": "狀態",
        }
        widths = {"sel": 44, "original": 280, "artist": 130, "title": 170, "preview": 270, "status": 90}

        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="none")
        self._headers = headers
        self._sort_col = None      # 目前排序欄
        self._sort_desc = False    # 目前排序方向
        for c in cols:
            self.tree.heading(c, text=headers[c])
            self.tree.column(c, width=widths[c], anchor="center" if c == "sel" else "w")
        # 點「修改」欄標題 = 全選/全不選；其餘欄標題 = 切換排序（升冪/降冪）
        self.tree.heading("sel", command=self.on_toggle_all)
        for c in cols[1:]:
            self.tree.heading(c, command=lambda col=c: self.on_sort(col))
        self.tree.bind("<Button-1>", self.on_tree_click)
        # 雙擊「演出者 / 歌曲名稱」儲存格 = 就地編輯
        self.tree.bind("<Double-1>", self.on_tree_double_click)
        self.tree.tag_configure("unparsable", foreground="#999")
        self.tree.tag_configure("done", foreground="#2a7")
        self.tree.tag_configure("bad", foreground="#c33")

        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        # 滑條先 pack：pack 佈局後包者會被擠掉，先佔右側才能保證滑條永遠可見。
        vsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

        # 底部
        bottom = ttk.Frame(self.root, padding=8)
        bottom.pack(fill="x")
        self.summary_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.summary_var).pack(side="left")
        self.confirm_btn = ttk.Button(bottom, text="確認修改", command=self.on_confirm, state="disabled")
        self.confirm_btn.pack(side="right")
        ttk.Button(bottom, text="清除", command=self.on_clear).pack(side="right", padx=(0, 6))

        # 註冊拖放（僅當視窗為 TkinterDnD 根視窗時）
        if _DND_AVAILABLE and hasattr(self.root, "drop_target_register"):
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self.on_drop)

    # ---------- 事件 ----------
    def on_pick_folder(self):
        folder = filedialog.askdirectory(title="選擇要整理的資料夾")
        if folder:
            self.load_folder(folder)

    def on_add_files(self):
        paths = filedialog.askopenfilenames(
            title="選擇要加入的音訊檔",
            filetypes=[("音訊檔", "*.mp3 *.flac"), ("所有檔案", "*.*")],
        )
        audio = [p for p in paths if p.lower().endswith(AUDIO_EXTS)]
        if audio:
            self.add_paths(audio)
        elif paths:
            messagebox.showwarning("提示", "僅支援 .mp3 與 .flac 檔案。")

    def on_drop(self, event):
        # event.data 可能含大括號包覆與多個路徑；資料夾與音訊檔都接受。
        paths = self.root.tk.splitlist(event.data)
        dirs = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if os.path.isfile(p) and p.lower().endswith(AUDIO_EXTS)]

        if files:
            # 拖入含檔案 → 附加模式（資料夾內容一併附加）
            for d in dirs:
                files.extend(self._scan_folder(d))
            self.add_paths(files)
        elif dirs:
            # 只拖入資料夾 → 維持原行為：重新載入第一個資料夾
            self.load_folder(dirs[0])
        else:
            messagebox.showwarning("提示", "請拖入資料夾或 .mp3 / .flac 檔案。")

    def _scan_folder(self, folder):
        """深度掃描資料夾，回傳音訊檔路徑清單。無法存取的子資料夾略過並警告。"""
        files = []
        scan_errors = []

        def _on_walk_error(err):
            # 權限不足／路徑失效的資料夾：記錄後略過，不中斷整體掃描。
            scan_errors.append(err)

        for dirpath, _dirs, filenames in os.walk(folder, onerror=_on_walk_error):
            for name in filenames:
                if name.lower().endswith(AUDIO_EXTS):
                    files.append(os.path.join(dirpath, name))
        if scan_errors:
            messagebox.showwarning(
                "掃描警告",
                f"有 {len(scan_errors)} 個資料夾無法存取（權限或路徑問題），已略過。",
            )
        return files

    def load_folder(self, folder):
        """深度掃描資料夾並重建預覽表。此步驟不修改任何檔案。"""
        self.folder_var.set(folder)
        self.tree.delete(*self.tree.get_children())
        self.rows = []

        files = self._scan_folder(folder)
        if not files:
            self._refresh_summary()
            self.confirm_btn.config(state="disabled")
            messagebox.showinfo("掃描結果", "此資料夾（含子資料夾）找不到 .mp3 或 .flac 檔案。")
            return
        self.add_paths(files)

    def add_paths(self, paths):
        """附加音訊檔到預覽表（自動去重）。此步驟不修改任何檔案。"""
        existing = {os.path.normcase(os.path.abspath(r["path"])) for r in self.rows}
        for path in sorted(paths):
            key = os.path.normcase(os.path.abspath(path))
            if key in existing:
                continue
            existing.add(key)
            stem, ext = os.path.splitext(os.path.basename(path))
            tag_artist = tag_title = None
            try:
                # 檔名優先、標籤交叉校驗（詳見 cleaner.resolve）。
                tag_artist, tag_title = tagger.read_tags(path)
                result = cleaner.resolve(stem, ext, tag_artist, tag_title)
            except Exception:  # noqa: BLE001 - 單檔讀取失敗不應中斷整批載入
                result = cleaner.resolve(stem, ext, None, None)

            # 檔名與標籤都已是目標狀態 → 無須修改。
            no_change = False
            if result.parsable:
                target = cleaner.build_target_name(result.artist, result.title, result.ext)
                no_change = (target == os.path.basename(path)
                             and tag_artist == result.artist
                             and tag_title == result.title)
            self._add_row(path, result, no_change)

        self._refresh_duplicates()
        self._refresh_summary()
        self._update_confirm_state()

    def _update_confirm_state(self):
        """只要有待修改項就啟用「確認修改」按鈕。"""
        has_actionable = any(r["status"] == ST_PENDING for r in self.rows)
        self.confirm_btn.config(state="normal" if has_actionable else "disabled")

    def _refresh_duplicates(self):
        """
        目標檔名與同批其他待修改檔相同、或等於清單中不會改名之檔的現有檔名者，
        標為「✗ 重名」並取消勾選（不寫入）；重名解除（如手動編輯後）者回到「待修改」，
        並還原成標為重名前的勾選狀態。
        """
        candidates = [r for r in self.rows
                      if r["result"].parsable and r["status"] in (ST_PENDING, ST_DUPLICATE)]
        occupied = [r["path"] for r in self.rows
                    if r["status"] not in (ST_PENDING, ST_DUPLICATE)]
        items = [(r["path"], cleaner.build_target_name(
                    r["result"].artist, r["result"].title, r["result"].ext))
                 for r in candidates]
        dups = cleaner.find_duplicate_targets(items, occupied)
        for i, row in enumerate(candidates):
            if i in dups and row["status"] != ST_DUPLICATE:
                row["status"] = ST_DUPLICATE
                row["selected_before_dup"] = row["selected"]
                row["selected"] = False
                self.tree.item(row["tree_id"], tags=("bad",))
                self._set_cell(row["tree_id"], "sel", "—")
                self._set_cell(row["tree_id"], "status", ST_DUPLICATE)
            elif i not in dups and row["status"] == ST_DUPLICATE:
                row["status"] = ST_PENDING
                row["selected"] = row.pop("selected_before_dup", True)
                self.tree.item(row["tree_id"], tags=())
                self._set_cell(row["tree_id"], "sel", "☑" if row["selected"] else "☐")
                self._set_cell(row["tree_id"], "status", ST_PENDING)

    def _add_row(self, path, result, no_change=False):
        if result.parsable and no_change:
            # 檔名與標籤都已正確 → 不列入寫入。
            preview = f"{result.artist} - {result.title}"
            status = ST_SKIP
            tags = ("done",)
            selected = False
            sel_char = "—"
        elif result.parsable:
            # 預覽欄只顯示「演出者 - 歌曲名稱」，不含副檔名（重命名時才補上真實副檔名）。
            preview = f"{result.artist} - {result.title}"
            status = ST_PENDING
            tags = ()
            selected = True
            sel_char = "☑"
        else:
            preview = "—"
            status = ST_UNPARSABLE
            tags = ("unparsable",)
            selected = False
            sel_char = "—"

        tree_id = self.tree.insert(
            "", "end",
            values=(sel_char, result.original_stem + result.ext,
                    result.artist, result.title, preview, status),
            tags=tags,
        )
        self.rows.append({
            "path": path, "result": result, "status": status,
            "tree_id": tree_id, "selected": selected,
        })

    def on_clear(self):
        """清空清單（不動任何硬碟檔案）。"""
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        self.folder_var.set("尚未選擇資料夾")
        self.confirm_btn.config(state="disabled")
        # 還原排序狀態與表頭箭頭
        self._sort_col = None
        self._sort_desc = False
        for c in ("original", "artist", "title", "preview", "status"):
            self.tree.heading(c, text=self._headers[c])
        self._refresh_summary()

    def on_tree_double_click(self, event):
        """雙擊「演出者 / 歌曲名稱」儲存格：就地編輯（Enter 確認、Esc 取消）。"""
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        col_id = self.tree.identify_column(event.x)
        if col_id not in ("#3", "#4"):   # 僅 演出者 / 歌曲名稱 可編輯
            return
        item = self.tree.identify_row(event.y)
        if not item:
            return
        row = next((r for r in self.rows if r["tree_id"] == item), None)
        if row is None or row["status"] == ST_DONE:   # 已完成不可再編輯
            return

        bbox = self.tree.bbox(item, col_id)
        if not bbox:
            return
        x, y, w, h = bbox
        col = "artist" if col_id == "#3" else "title"
        idx = int(col_id[1:]) - 1
        current = str(self.tree.item(item, "values")[idx])

        entry = ttk.Entry(self.tree)
        entry.insert(0, current)
        entry.select_range(0, "end")
        entry.place(x=x, y=y, width=w, height=h)
        entry.focus_set()

        def commit(_event=None):
            value = entry.get().strip()
            entry.destroy()
            if value and value != current:
                self.apply_manual_edit(row, col, value)

        def cancel(_event=None):
            entry.destroy()

        entry.bind("<Return>", commit)
        entry.bind("<Escape>", cancel)
        entry.bind("<FocusOut>", commit)

    def apply_manual_edit(self, row, col, value):
        """套用手動編輯：更新欄位與預覽，該列轉為 待修改+勾選。"""
        result = row["result"]
        if col == "artist":
            result.artist = value
        else:
            result.title = value
        result.parsable = bool(result.artist) and bool(result.title)

        self._set_cell(row["tree_id"], "artist", result.artist)
        self._set_cell(row["tree_id"], "title", result.title)
        if result.parsable:
            row["status"] = ST_PENDING
            row["selected"] = True
            self.tree.item(row["tree_id"], tags=())
            self._set_cell(row["tree_id"], "sel", "☑")
            self._set_cell(row["tree_id"], "preview", f"{result.artist} - {result.title}")
            self._set_cell(row["tree_id"], "status", ST_PENDING)
        self._refresh_duplicates()
        self._update_confirm_state()
        self._refresh_summary()

    def on_sort(self, col):
        """點欄位標題：以該欄排序，再點一次反向。勾選/狀態與列一對一跟著移動。"""
        if not self.rows:
            return
        desc = (self._sort_col == col) and not self._sort_desc
        self._sort_col, self._sort_desc = col, desc

        cols = ("sel", "original", "artist", "title", "preview", "status")
        idx = cols.index(col)

        def key(row):
            # 以表格顯示值排序（已完成列的原始檔名欄會是新檔名，照顯示排）。
            return str(self.tree.item(row["tree_id"], "values")[idx]).casefold()

        self.rows.sort(key=key, reverse=desc)
        for i, row in enumerate(self.rows):
            self.tree.move(row["tree_id"], "", i)

        # 標題顯示排序方向箭頭（其餘欄還原）。
        for c in cols[1:]:
            arrow = (" ▼" if desc else " ▲") if c == col else ""
            self.tree.heading(c, text=self._headers[c] + arrow)

    def on_toggle_all(self):
        """點「修改」欄標題：尚有未勾選者 → 全選；否則全不選。"""
        pending = [r for r in self.rows
                   if r["result"].parsable and r["status"] == ST_PENDING]
        if not pending:
            return
        target = not all(r["selected"] for r in pending)
        for row in pending:
            row["selected"] = target
            self._set_cell(row["tree_id"], "sel", "☑" if target else "☐")
        self._refresh_summary()

    def on_tree_click(self, event):
        """點擊「修改」欄切換該列勾選（僅限尚可修改的列）。"""
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        item = self.tree.identify_row(event.y)
        if not item:
            return
        for row in self.rows:
            if row["tree_id"] == item:
                if row["result"].parsable and row["status"] == ST_PENDING:
                    row["selected"] = not row["selected"]
                    self._set_cell(item, "sel", "☑" if row["selected"] else "☐")
                    self._refresh_summary()
                return

    def on_confirm(self):
        actionable = [r for r in self.rows
                      if r["result"].parsable and r["status"] == ST_PENDING and r["selected"]]
        if not actionable:
            messagebox.showinfo("提示", "沒有勾選任何可寫入的項目。")
            return

        if not messagebox.askyesno("確認修改", f"即將寫入標籤並重命名 {len(actionable)} 個檔案，確定執行？"):
            return

        self.confirm_btn.config(state="disabled")
        for row in actionable:
            res = tagger.apply(row["path"], row["result"].artist, row["result"].title)
            if res.status == tagger.STATUS_OK:
                row["path"] = res.new_path
                row["status"] = ST_DONE
                self.tree.item(row["tree_id"], tags=("done",))
                new_name = os.path.basename(res.new_path)
                self._set_cell(row["tree_id"], "status", ST_DONE)
                self._set_cell(row["tree_id"], "original", new_name)
                self._set_cell(row["tree_id"], "sel", "✓")
            elif res.status == tagger.STATUS_CONFLICT:
                row["status"] = ST_CONFLICT
                self.tree.item(row["tree_id"], tags=("bad",))
                self._set_cell(row["tree_id"], "status", ST_CONFLICT)
            else:
                row["status"] = ST_ERROR
                self.tree.item(row["tree_id"], tags=("bad",))
                row["path"] = res.new_path
                self._set_cell(row["tree_id"], "status", ST_ERROR)

        self._update_confirm_state()  # 還有未勾選的待修改項時，讓使用者可以接著處理
        self._refresh_summary(done=True)
        messagebox.showinfo("完成", "已完成處理。請查看狀態欄。")

    # ---------- 工具 ----------
    def _set_cell(self, tree_id, col, value):
        cols = ("sel", "original", "artist", "title", "preview", "status")
        idx = cols.index(col)
        values = list(self.tree.item(tree_id, "values"))
        values[idx] = value
        self.tree.item(tree_id, values=values)

    def _refresh_summary(self, done=False):
        total = len(self.rows)
        skip = sum(1 for r in self.rows if r["status"] == ST_SKIP)
        unparsable = sum(1 for r in self.rows if r["status"] == ST_UNPARSABLE)
        dup = sum(1 for r in self.rows if r["status"] == ST_DUPLICATE)
        if done:
            ok = sum(1 for r in self.rows if r["status"] == ST_DONE)
            bad = sum(1 for r in self.rows if r["status"] in (ST_CONFLICT, ST_ERROR))
            self.summary_var.set(
                f"共 {total} 檔｜成功 {ok}｜衝突/錯誤 {bad}｜重名 {dup}｜無須修改 {skip}｜無法解析 {unparsable}")
        else:
            pending = sum(1 for r in self.rows if r["status"] == ST_PENDING)
            checked = sum(1 for r in self.rows
                          if r["status"] == ST_PENDING and r["selected"])
            self.summary_var.set(
                f"共 {total} 檔｜已勾選 {checked}/{pending}｜重名 {dup}｜無須修改 {skip}｜無法解析 {unparsable}")


def main():
    root = TkinterDnD.Tk() if _DND_AVAILABLE else tk.Tk()
    AudioTagSurgeonApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
