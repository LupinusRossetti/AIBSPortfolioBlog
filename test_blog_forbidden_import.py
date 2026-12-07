# -*- coding: utf-8 -*-
"""🧪 build_blog：禁止語の検査は正本 note-diary から読み、見つからなければ止める（2026-12-07 親A 840d3745＝
12/02 に写しを退避して check_forbidden_topics.py が消え、黙って検査なしで公開していた）。
① 正本があれば check_file を返す ② どちらにも無ければ SystemExit（黙って通さない）。直しを外すと②が赤。"""
import sys, tempfile
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_blog as B
ng = 0
f = getattr(B, "_import_check_file", None)
c1 = bool(f) and callable(f())
with tempfile.TemporaryDirectory() as t:
    oc, od = B.CLAUDECODE_DIARY, B.DIARY_DIR
    B.CLAUDECODE_DIARY = B.DIARY_DIR = Path(t)
    sys.modules.pop("check_forbidden_topics", None)
    try:
        f(); c2 = False
    except SystemExit:
        c2 = True
    except Exception:
        c2 = False
    B.CLAUDECODE_DIARY, B.DIARY_DIR = oc, od
src = Path(B.__file__).read_text(encoding="utf-8")
c3 = "検査スキップ" not in src and "禁止語チェックなしで同期" not in src
for n, c in (("① 正本から検査を読む", c1), ("② 無ければ止める", c2), ("③ 黙って飛ばす道が残っていない", c3)):
    print(("OK  " if c else "NG  ") + n); ng += not c
print("---\n" + ("ALL OK" if not ng else f"NG {ng}件")); sys.exit(1 if ng else 0)
