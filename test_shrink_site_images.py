# -*- coding: utf-8 -*-
"""🧪 shrink_site_images（2026-12-10 公開の束を縮める）
直しを外すと赤：名前や拡張子が変わる／置き場ごとの長辺が効かない／キャッシュが使われない／上限を超えても rc=0。"""
import io
import random
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402

import shrink_site_images as S  # noqa: E402

bad = []


def check(c, n):
    print(("  OK  " if c else "  NG  ") + n)
    if not c:
        bad.append(n)


def noisy(w, h, seed):
    r = random.Random(seed)
    im = Image.new("RGB", (w, h))
    im.putdata([(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(w * h)])
    return im


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = S.main(argv)
    return rc, buf.getvalue()


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        site = td / "_site"
        (site / "images/gallery").mkdir(parents=True)
        (site / "blog/thumbs").mkdir(parents=True)
        noisy(2000, 1000, 1).save(site / "images/gallery/a.webp", "WEBP", quality=95)
        noisy(1000, 600, 2).save(site / "blog/thumbs/t.png", "PNG")
        Image.new("RGB", (64, 64), (200, 100, 100)).save(site / "images/small.webp", "WEBP")
        mp = td / "blobs.txt"
        mp.write_text("100644 aaaa 0\timages/gallery/a.webp\n100644 bbbb 0\tblog/thumbs/t.png\n", encoding="utf-8")
        cache = td / "cache"
        rc, out = run([str(site), "--map", str(mp), "--cache", str(cache), "--limit-mb", "1000", "--jobs", "1"])
        names = sorted(p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file())
        check(names == ["blog/thumbs/t.png", "images/gallery/a.webp", "images/small.webp"], "① 名前と拡張子はそのまま・作業の残りが無い")
        check(max(Image.open(site / "images/gallery/a.webp").size) == 1280, "② ギャラリーは長辺 1280")
        check(max(Image.open(site / "blog/thumbs/t.png").size) == 640, "③ ブログのサムネは長辺 640")
        check(Image.open(site / "images/gallery/a.webp").format == "WEBP" and Image.open(site / "blog/thumbs/t.png").format == "PNG", "④ 中身の形式も拡張子どおり")
        check(rc == 0, "⑤ 上限の内なら rc=0")
        check(any(cache.iterdir()), "⑥ 縮めた物がキャッシュにしまわれる")
        # 2回目＝元の画像を置き直しても、キャッシュから同じ物が出る
        noisy(2000, 1000, 1).save(site / "images/gallery/a.webp", "WEBP", quality=95)
        rc2, out2 = run([str(site), "--map", str(mp), "--cache", str(cache), "--limit-mb", "1000", "--jobs", "1"])
        check("'cache'" in out2, "⑦ 2回目はキャッシュを使う")
        rc3, _ = run([str(site), "--limit-mb", "0", "--jobs", "1"])
        check(rc3 == 1, "⑧ 上限を超えたら rc=1（Pages に投げない）")
        # 🎬 出し終えた sns の mp4（12/10 るぴちゃん「出し終えた動画を外す」）
        sn = site / "images/sns/lilia"
        sn.mkdir(parents=True)
        for n in ("2026-12-01_mv_old.mp4", "2026-12-09_mv_yday.mp4", "2026-12-10_mv_today.mp4", "2026-12-02_mv_paged.mp4"):
            (sn / n).write_bytes(b"\0" * 100)
        (site / "p.html").write_text('<video src="images/sns/lilia/2026-12-02_mv_paged.mp4">', encoding="utf-8")
        rc4, out4 = run([str(site), "--jobs", "1", "--sns-mp4-keep-days", "2", "--today", "2026-12-10"])
        check(not (sn / "2026-12-01_mv_old.mp4").exists(), "⑨ 一昨日より前の sns の mp4 は束から外す")
        check((sn / "2026-12-09_mv_yday.mp4").exists() and (sn / "2026-12-10_mv_today.mp4").exists(), "⑩ 今日と昨日の mp4 は残す（まだ投稿前かもしれない）")
        check((sn / "2026-12-02_mv_paged.mp4").exists(), "⑪ ページが貼っている mp4 は古くても残す")
        (sn / "2026-12-01_mv_old.mp4").write_bytes(b"\0" * 100)
        run([str(site), "--jobs", "1"])
        check((sn / "2026-12-01_mv_old.mp4").exists(), "⑫ 引数なしなら何も外さない")
        # 🖼 出し終えた sns の画像（12/28 1004MB で公開が止まった）
        for n in ("2026-12-05_a.webp", "2026-12-06_b.webp", "2026-12-12_yoyaku.webp", "2026-12-01_paged.webp", "hiduke_nashi.webp"):
            noisy(64, 64, 2).save(sn / n, "WEBP")
        (site / "q.html").write_text('<img src="images/sns/lilia/2026-12-01_paged.webp">', encoding="utf-8")
        run([str(site), "--jobs", "1", "--sns-img-keep-days", "5", "--today", "2026-12-10"])
        check(not (sn / "2026-12-05_a.webp").exists(), "⑬ 5日より前の sns の画像は束から外す")
        check(all((sn / n).exists() for n in ("2026-12-06_b.webp", "2026-12-12_yoyaku.webp", "2026-12-01_paged.webp", "hiduke_nashi.webp")), "⑭ 5日以内・これから出す物・ページが貼っている物・日付の無い物は残す")
        check((sn / "2026-12-01_mv_old.mp4").exists(), "⑮ 画像の引数だけなら mp4 は外さない")
    print("ALL OK" if not bad else "🚨 NG あり")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())


def test_near_limit_note_warns_only_under_50mb_left():
    import shrink_site_images as m
    assert m.near_limit_note(int(960e6), 1000).startswith("::warning")
    assert "残り 40MB" in m.near_limit_note(int(960e6), 1000)
    assert m.near_limit_note(int(940e6), 1000) == ""
    assert m.near_limit_note(int(1010e6), 1000) == ""   # 超えた時は別の門が止める


def test_default_profile_quality_is_62():
    import shrink_site_images as m
    assert m.profile_for("images/gallery-sns/a.jpg") == (1280, 62)
    assert m.profile_for("blog/thumbs/a.png") == (640, 75)

