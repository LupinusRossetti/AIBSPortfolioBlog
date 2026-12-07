"""🔧2026-12-07 るぴちゃん「ok」＝公開の束 7.3GB のうち挿絵の PNG が 3.5GB → 挿絵は WebP で書き出す。
直しを外すと赤：PNG のまま写す／古い PNG が残る／記事の img が .png を指す。"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402

import build_blog as B  # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = td / "src.png"
        Image.new("RGB", (64, 32), (200, 120, 160)).save(src)
        dst = td / "slug_1.webp"
        (td / "slug_1.png").write_bytes(b"old")            # 前の書き出しの PNG
        B._hero_to_webp(src, dst)
        with Image.open(dst) as im:
            assert im.format == "WEBP" and im.size == (64, 32), (im.format, im.size)
        assert not (td / "slug_1.png").exists(), "古い PNG が残っている"

        old_dir = B.HEROES_DIR
        B.HEROES_DIR = td
        try:
            html = B.insert_topic_heroes('<h2 id="a">1. 話題</h2><p>x</p>', "slug", 1, "題")
        finally:
            B.HEROES_DIR = old_dir
        assert 'src="../heroes/slug_1.webp"' in html, html
        assert 'width="64" height="32"' in html, html
    print("ok")


if __name__ == "__main__":
    main()
