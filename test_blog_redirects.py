"""題を変えて公開し直した記事の古い URL に案内ページが出る（2026-12-28）。直しを外すと赤。"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_blog as B  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    B.POSTS_DIR, B.REDIRECTS_JSON = td, td / "r.json"
    assert B.write_redirects({"新"}) == 0, "一覧が無い時は何もしない"
    B.REDIRECTS_JSON.write_text(json.dumps({"旧": "新", "生きている": "新", "迷子": "無い"}, ensure_ascii=False), encoding="utf-8")
    (td / "生きている.html").write_text("本物", encoding="utf-8")
    assert B.write_redirects({"新", "生きている"}) == 1
    assert "url=新.html" in (td / "旧.html").read_text(encoding="utf-8")
    assert (td / "生きている.html").read_text(encoding="utf-8") == "本物", "今の記事を上書きした"
    assert not (td / "迷子.html").exists(), "行き先の無い案内を書いた"
import inspect  # noqa: E402
src = inspect.getsource(B.build)
assert src.index("write_redirects(") > src.index("orphan.unlink()"), "孤児の掃除より後に書かないと消える"
print("✅ test_blog_redirects 緑")
