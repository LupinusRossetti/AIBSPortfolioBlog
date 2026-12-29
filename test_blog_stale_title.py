"""題を変えた日の、前の題の版はページにしない（2026-12-29）。直しを外すと赤。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_blog as B  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    cc, lp = Path(td) / "cc", Path(td) / "lp"
    cc.mkdir(), lp.mkdir()
    for d, n in ((cc, "2026-12-16_新しい題.md"), (lp, "2026-12-16_新しい題.md"),
                 (lp, "2026-12-16_前の題.md"), (lp, "2026-05-01_元に無い昔の記事.md")):
        (d / n).write_text("# " + n[11:-3] + "\n\n本文\n", encoding="utf-8")
    B.CLAUDECODE_DIARY, B.DIARY_DIR = cc, lp
    slugs = [p["slug"] for p in B.load_posts()]
    assert slugs == ["2026-12-16_新しい題", "2026-05-01_元に無い昔の記事"], slugs
    assert (lp / "2026-12-16_前の題.md").exists(), "ファイルまで消した"
print("✅ test_blog_stale_title 緑")
