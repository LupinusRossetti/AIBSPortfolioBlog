# -*- coding: utf-8 -*-
"""🗜 公開の束（_site）の画像だけを縮める（2026-12-10 るぴちゃん「画像を圧縮する」）
なぜ＝公開の束 2.45GB・画像 1 万枚で、Pages の公開が「Found 0 artifact(s)」や 30 分の打ち切りで落ち続けた（公式の目安は 1GB）。
元の画像はリポジトリに残したまま。deploy.yml が rsync で _site に集めた後に、_site の中の写しだけを書き換える。
ファイル名と拡張子は変えない（リンクの書き換えなし）。縮めた方がほとんど変わらない時は元のまま。
  python shrink_site_images.py _site [--map blobs.txt] [--cache DIR] [--limit-mb 1000] [--jobs N]
  --map＝`git ls-files -s` の出力（パス→blob の番号）。--cache と一緒に使うと、縮めた物を blob の番号ごとにしまって次から使い回す
やり方の出どころ＝DR（cwebp 公式・ctrl.blog・upload-pages-artifact の上限・libvips）：WebP は method 6・PNG は大きい時だけ 256 色（誤差拡散）。
🔁12/10 の試し（元の画像から）：長辺 2048・q85＝2470→2060MB／長辺 1600・q80＝1317MB（gallery-sns の 1280 の絵は q80 では縮まず残った）
　→ 置き場ごとの長辺＋q75 にした（下の PROFILE）。最後に _site 全体を測り、--limit-mb を超えたら rc=1（Pages に投げて落ちる前に止める）。
"""
import argparse
import datetime as dt
import os
import re
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

EXTS = {".webp", ".png", ".jpg", ".jpeg"}
MIN_BYTES = 40_000        # これより小さい物は触らない
PNG_QUANT_OVER = 150_000  # PNG は縮小のあとも これより大きければ 256 色に減らす
KEEP_RATIO = 0.92         # 新しい方が元の 92% 以上なら元のまま（劣化だけ増えるので）
# 置き場ごとの（長辺, 画質）。上から先に当たった物。表示が小さい所は小さく
PROFILE = [
    ("blog/thumbs/", 640, 75),     # ブログ一覧のカードのサムネ（PNG）
    ("blog/heroes/", 1200, 75),    # 記事の見出しの絵（本文の幅）
    ("", 1280, 62),                # ギャラリーの拡大・配布ページの作例など（🔧2027-01-02 75→62＝るぴちゃん「もう少し軽く」・見比べて見分けがつかない・TASKS 0-613-n-size2）
]
VERSION = "v1"  # 設定を変えたら上げる（キャッシュの鍵に入る）


def profile_for(rel):
    for pre, mx, q in PROFILE:
        if rel.startswith(pre):
            return mx, q
    return PROFILE[-1][1:]


def encode(p: Path, out: Path, max_side: int, q: int):
    im = Image.open(p)
    if getattr(im, "n_frames", 1) > 1:
        return False
    im.load()
    w, h = im.size
    long_side = max(w, h)
    if long_side > max_side:
        r = max_side / long_side
        im = im.resize((max(1, round(w * r)), max(1, round(h * r))), Image.LANCZOS)
    ext = p.suffix.lower()
    if ext == ".webp":
        im.save(out, "WEBP", quality=q, method=6)
    elif ext in (".jpg", ".jpeg"):
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(out, "JPEG", quality=q, optimize=True, progressive=True)
    else:  # .png＝まず可逆（縮小と optimize）。それでも大きい時だけ 256 色
        im.save(out, "PNG", optimize=True)
        if out.stat().st_size > PNG_QUANT_OVER:
            src = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if "A" in im.mode else "RGB")
            qim = src.quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
            out2 = out.with_name(out.name + "2")
            qim.save(out2, "PNG", optimize=True)
            if out2.stat().st_size < out.stat().st_size:
                os.replace(out2, out)
            else:
                out2.unlink()
    return True


def shrink(args):
    path, rel, blob, cache = args
    p = Path(path)
    before = p.stat().st_size
    if before < MIN_BYTES:
        return before, before, "small"
    max_side, q = profile_for(rel)
    key = None
    if cache and blob:
        key = Path(cache) / f"{blob}_{VERSION}_{max_side}_{q}{p.suffix.lower()}"
        if key.exists():
            shutil.copyfile(key, p)
            return before, key.stat().st_size, "cache"
        keep = key.with_suffix(key.suffix + ".keep")
        if keep.exists():
            return before, before, "kept"
    tmp = p.with_name(p.name + ".shrink_tmp")
    try:
        if not encode(p, tmp, max_side, q):
            return before, before, "anim"
        after = tmp.stat().st_size
        if after >= before * KEEP_RATIO:
            tmp.unlink()
            if key:
                key.with_suffix(key.suffix + ".keep").touch()
            return before, before, "kept"
        os.replace(tmp, p)
        if key:
            shutil.copyfile(p, key)
        return before, after, "shrunk"
    except Exception as e:  # 壊れた画像などは元のまま
        if tmp.exists():
            tmp.unlink()
        return before, before, f"error:{type(e).__name__}"


WARN_LEFT_MB = 50  # 残りがこれを切ったら、公開は通すが知らせる（12/30 に残り18MB で動画4本が止まった）


def near_limit_note(total_bytes: int, limit_mb: float, warn_left_mb: float = WARN_LEFT_MB) -> str:
    """残りが少ない時の知らせの1行（GitHub の画面に黄色で出る形）。余裕がある時は空"""
    left = limit_mb - total_bytes / 1e6
    if 0 <= left < warn_left_mb:
        return f"::warning title=公開サイトの束の残りが少ない::残り {left:.0f}MB（上限 {limit_mb:.0f}MB・{warn_left_mb:.0f}MB を切った）＝古い絵を外すか画質を下げる"
    return ""


def tree_bytes(root: Path) -> int:
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def load_map(path):
    m = {}
    if path:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            meta, _, rel = line.partition("\t")
            parts = meta.split()
            if len(parts) >= 2:
                m[rel] = parts[1]
    return m


SNS_MP4_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_.*\.mp4$", re.I)
SNS_IMG_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_.*\.(webp|png|jpe?g)$", re.I)   # 🆕12/28＝画像も（1004MB で公開が止まった・決めは DECISIONS 12/07）


def drop_posted_sns_mp4(root: Path, keep_days: int, today: dt.date, name_re=SNS_MP4_RE) -> list:
    """🎬 images/sns の漫画動画（mp4）は Threads に渡すためだけの置き場（publish_sns_image.py）。
    Threads は投稿の時に URL から取り込むので、投稿が済めば公開に要らない（2026-12-10 るぴちゃん「出し終えた動画を外す」）。
    ファイル名の日付が today から keep_days 日より前の物を _site の写しから外す（元のリポジトリには残る）。
    投稿は日付の当日か翌朝（12/08 の物が 12/09 07:21）なので keep_days=2＝今日と昨日の物は残す。
    どこかのページ（html）が名前を貼っていれば外さない。"""
    cut = today - dt.timedelta(days=keep_days - 1)
    sns = root / "images" / "sns"
    if not sns.is_dir():
        return []
    cands = []
    for f in sns.rglob("*"):
        m = name_re.match(f.name)
        if m and dt.date.fromisoformat(m.group(1)) < cut:
            cands.append(f)
    if not cands:
        return []
    pages = "".join(p.read_text(encoding="utf-8", errors="ignore") for x in ("*.html", "*.js", "*.json") for p in root.rglob(x))
    dropped = []
    for f in cands:
        if f.name in pages:
            print(f"  残す（ページが貼っている）: {f.relative_to(root).as_posix()}")
            continue
        f.unlink()
        dropped.append(f.relative_to(root).as_posix())
    return dropped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sns-mp4-keep-days", type=int, default=0,
                    help="0＝外さない。2＝ファイル名の日付が今日と昨日の sns の mp4 だけ残す")
    ap.add_argument("--sns-img-keep-days", type=int, default=0,
                    help="0＝外さない。14＝ファイル名の日付が今日から13日前までの sns の画像だけ残す（遅れて出す枠がある＝12/21 の名前を 12/28 に投稿した）")
    ap.add_argument("--today", help="試験用（YYYY-MM-DD）。既定は日本時間の今日")
    ap.add_argument("root")
    ap.add_argument("--map")
    ap.add_argument("--cache")
    ap.add_argument("--limit-mb", type=int, default=1000)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows の cp932 で絵文字が落ちた（12/10）
    root = Path(a.root)
    if a.sns_img_keep_days > 0:              # 縮める前に外す＝むだに縮めない
        day = (dt.date.fromisoformat(a.today) if a.today
               else dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
        gone = drop_posted_sns_mp4(root, a.sns_img_keep_days, day, SNS_IMG_RE)
        print(f"🖼 出し終えた sns の画像を束から外した {len(gone)} 枚")
    blobs = load_map(a.map)
    if a.cache:
        Path(a.cache).mkdir(parents=True, exist_ok=True)
    jobs = []
    for f in root.rglob("*"):
        if f.is_file() and f.suffix.lower() in EXTS:
            rel = f.relative_to(root).as_posix()
            jobs.append((str(f), rel, blobs.get(rel), a.cache))
    total0 = tree_bytes(root)
    if a.sns_mp4_keep_days > 0:
        today = (dt.date.fromisoformat(a.today) if a.today
                 else dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
        dropped = drop_posted_sns_mp4(root, a.sns_mp4_keep_days, today)
        print(f"🎬 出し終えた sns の mp4 を束から外した {len(dropped)} 本")
        for d in dropped:
            print(f"  外した: {d}")
    stats = {}
    b_sum = a_sum = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        for b, af, st in ex.map(shrink, jobs, chunksize=8):
            k = st.split(":")[0]
            stats[k] = stats.get(k, 0) + 1
            b_sum += b
            a_sum += af
    total1 = tree_bytes(root)
    print(f"画像 {len(jobs)} 枚 {stats}  画像 {b_sum/1e6:.0f}MB → {a_sum/1e6:.0f}MB")
    print(f"_site 全体 {total0/1e6:.0f}MB → {total1/1e6:.0f}MB（上限の門 {a.limit_mb}MB）")
    if total1 > a.limit_mb * 1e6:
        print("🚨 まだ上限を超えている＝Pages に投げずに止める（PROFILE の長辺か画質を下げる）")
        return 1
    print(near_limit_note(total1, a.limit_mb) or f"残り {a.limit_mb - total1/1e6:.0f}MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
