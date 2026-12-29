# -*- coding: utf-8 -*-
"""AIBS 日記 Markdown → 静的ブログHTML ビルダー。

C:\\ClaudeCode\\note-diary\\*.md を読み、清楚エレガントなブログページを生成する。
- 会話パート（アイコン＋名前＋セリフ）→ 左右に振り分けた吹き出しチャットUI
- 記事まとめ（## 見出し・箇条書き・> 引用）→ 通常記事として整形
- アイコン48枚を blog/icons/ にコピー（アップロード不要・サイト同梱）

対応する会話記法:
  (1) 正式版（generate_diary.py 出力）
      ![ルピナス](icons/lupinus_normal.png) **ルピナス**（ふつう）
      > セリフ
  (2) 旧インライン版
      **ルピナス**：セリフ

使い方:  python build_blog.py
将来は「日記md生成 → このビルド → 自動デプロイ」に接続する。
"""
from __future__ import annotations

import re
import json
import shutil
import html as html_lib
from datetime import date
from pathlib import Path

import markdown as md

import make_thumb

# === サイト設定 ===
# GitHub Pages のプロジェクトサイト。OGP/sitemap/RSS は絶対URLが必要。
BASE_URL = "https://lupinusrossetti.github.io/AIBSPortfolioBlog"
# Cusdisコメント欄（2026-07-12導入・承認制）。るぴちゃんが https://cusdis.com で
# サイト登録して発行される App ID をここに入れると各記事にコメント欄が出る。
# 空文字の間は「準備中」ボックスを表示する。
CUSDIS_APP_ID = "49cc1a66-978e-440c-ada7-3f9e777bf0f2"
SITE_NAME = "Lupinus Rossetti | AI Bloom Sisters"
DEFAULT_OG_IMAGE = "apple-touch-icon.png"   # サイト共通のOGP画像（軽量・三姉妹長女）

# === 多言語対応の枠組み（方針のみ・本格実装は未着手） ===
# 現状は日本語(ja)単一。将来 en を足すときの設計をここに集約する。
#   1) LANG をループ → /<lang>/ 配下に各ページを出力（ja は従来どおりルート直下）。
#   2) UI_TEXT に画面固定文言を集約し、page()/header()/footer() から参照する
#      （現状はテンプレ内に直書き。まずは UI_TEXT へ寄せるところから移行）。
#   3) <html lang> と <link rel="alternate" hreflang> を言語ごとに出し分ける。
#   ※ 記事本文(日記md)の英訳・全ページ複製は重いため、本タスクでは行わない。
DEFAULT_LANG = "ja"
LANGS = ["ja"]   # 将来 ["ja", "en"]
UI_TEXT = {
    "ja": {
        "nav_home": "Home", "nav_about": "About", "nav_portfolio": "Portfolio",
        "nav_blog": "Blog", "nav_sns": "SNS", "nav_contact": "Contact",
        "read_more": "つづきを読む", "to_diary_list": "日記一覧へ",
    },
    # "en": { ... }  # 翻訳が用意できたら追加する
}

# === パス設定 ===
SITE_DIR = Path(__file__).resolve().parent          # リポジトリ直下
DIARY_DIR = Path(r"C:\LupinusPrivate\note-diary")
DIARY_ICONS = DIARY_DIR / "icons"
BLOG_DIR = SITE_DIR / "blog"
POSTS_DIR = BLOG_DIR / "posts"
BLOG_ICONS = BLOG_DIR / "icons"
THUMBS_DIR = BLOG_DIR / "thumbs"
HEROES_DIR = BLOG_DIR / "heroes"           # 記事本文内に置く Gemini 生成イラスト
DIARY_THUMBS = DIARY_DIR / "thumbs"        # Gemini イラスト置き場（LupinusPrivate側・正本）
CLAUDECODE_DIARY = Path(r"C:\ClaudeCode\note-diary")
CLAUDECODE_DIARY_THUMBS = CLAUDECODE_DIARY / "thumbs"  # gen_blog_thumb.py の出力先（実態）


def _import_check_file():
    """🔧2026-12-07 親A 840d3745＝禁止語の検査は正本 C:\ClaudeCode
ote-diary から読む。
    12/02 に LupinusPrivate 側の古い写しを退避したら check_forbidden_topics.py も消え、
    それ以来「見つからない→検査なし」で黙って同期・公開していた（blogreply-1206 の報告）。見つからなければ止める。門＝test_blog_forbidden_import.py"""
    import sys as _sys
    for base in (CLAUDECODE_DIARY, DIARY_DIR):
        if (base / "check_forbidden_topics.py").exists():
            if str(base) not in _sys.path:
                _sys.path.insert(0, str(base))
            from check_forbidden_topics import check_file
            return check_file
    print("🛑 check_forbidden_topics.py が見つからない＝禁止語の検査ができないので止める", flush=True)
    raise SystemExit(2)

NAME_TO_CHAR = {"ルピナス": "lupinus", "アイリス": "iris", "フィオナ": "fiona"}
CHAR_TO_NAME = {v: k for k, v in NAME_TO_CHAR.items()}
EXPR_JP = {
    "angry": "怒り", "blank": "無表情", "crying": "泣き", "devious": "にやり",
    "exasperated": "呆れ", "happy": "笑顔", "laugh": "大笑い", "normal": "ふつう",
    "panic": "あわあわ", "sad": "しょんぼり", "shock_horror": "衝撃", "shy": "照れ",
    "smug": "ドヤ顔", "surprised": "びっくり", "thinking": "考え中", "wink": "ウインク",
}

# === 正規表現 ===
RE_ICON_LINE = re.compile(
    r"^!\[[^\]]*\]\(\s*icons/(?P<char>[a-z]+)_(?P<expr>[a-z_]+)\.png\s*\)\s*"
    r"\*\*(?P<name>[^*]+)\*\*（(?P<exprjp>[^）]*)）\s*$"
)
RE_INLINE_TALK = re.compile(r"^\*\*(?P<name>ルピナス|アイリス|フィオナ)\*\*[：:]\s*(?P<text>.+?)\s*$")
# ファン主役フォーマット（2026-07-12）：スタンプ行・進捗メーター行（generate_diary.py が出力）
RE_STAMP_LINE = re.compile(r"^\s*!\[stamp\]\(stamps/([a-z0-9_]+)\.png\)\s*$")
RE_METER_LINE = re.compile(r"^\s*\[\[meter:([^|\]]+)\|([\d.]+)\|([\d.]+)\]\]\s*$")
RE_H1 = re.compile(r"^#\s+(?P<t>.+?)\s*$")


def jp_date(d: date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def inline_md(text: str) -> str:
    """インライン要素（**強調**・`code`・[リンク]）だけ HTML 化。"""
    out = md.markdown(text, extensions=[])
    out = re.sub(r"^<p>|</p>$", "", out.strip())
    return out


def render_chat(char: str, expr: str, name: str, expr_jp: str, lines: list[str], icon_prefix: str) -> str:
    """1 つの会話バブルを HTML 化。"""
    body = "<br>".join(inline_md(l) for l in lines if l.strip())
    expr_label = f'<span class="expr">（{expr_jp or EXPR_JP.get(expr, expr)}）</span>' if (expr_jp or expr) else ""
    icon = f"{icon_prefix}icons/{char}_{expr}.png"
    return (
        f'<div class="chat" data-char="{char}">'
        f'<img class="icon" src="{icon}" alt="{html_lib.escape(name)}" loading="lazy">'
        f'<div class="stack">'
        f'<div class="who">{html_lib.escape(name)} {expr_label}</div>'
        f'<div class="bubble">{body}</div>'
        f'</div></div>'
    )


def parse_body(lines: list[str], icon_prefix: str) -> str:
    """本文行を「記事md」と「会話バブル」に振り分けて HTML 連結。"""
    parts: list[str] = []
    md_buf: list[str] = []

    def flush_md():
        if md_buf:
            text = "\n".join(md_buf).strip()
            if text:
                parts.append(md.markdown(text, extensions=["extra", "sane_lists"]))
            md_buf.clear()

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]

        # (1) 正式版: アイコン行 → 続く「> セリフ」を収集
        m = RE_ICON_LINE.match(line)
        if m:
            flush_md()
            char = m.group("char")
            expr = m.group("expr")
            name = m.group("name").strip()
            expr_jp = m.group("exprjp").strip()
            if char not in CHAR_TO_NAME:
                char = NAME_TO_CHAR.get(name, "lupinus")
            j = i + 1
            while j < n and lines[j].strip() == "":
                j += 1
            quote: list[str] = []
            # 旧方式: > で始まる引用ブロック
            if j < n and lines[j].lstrip().startswith(">"):
                while j < n and lines[j].lstrip().startswith(">"):
                    quote.append(re.sub(r"^\s*>\s?", "", lines[j]))
                    j += 1
            else:
                # 新方式: > なしの素直なセリフ行（次の空行・アイコン行・構造行まで）
                while j < n:
                    s = lines[j]
                    stripped = s.strip()
                    if stripped == "":
                        break
                    if RE_ICON_LINE.match(s) or RE_INLINE_TALK.match(s):
                        break
                    if stripped.startswith(("#", "---", "- ", "* ", "|", "![", "```")):
                        break
                    quote.append(s)
                    j += 1
            parts.append(render_chat(char, expr, name, expr_jp, quote, icon_prefix))
            i = j
            continue

        # (2) 旧インライン版: **名前**：セリフ
        m2 = RE_INLINE_TALK.match(line)
        if m2:
            flush_md()
            name = m2.group("name")
            char = NAME_TO_CHAR[name]
            parts.append(render_chat(char, "normal", name, "", [m2.group("text")], icon_prefix))
            i += 1
            continue

        # (3) スタンプ行（会話の合間のリアクション画像）
        m3 = RE_STAMP_LINE.match(line)
        if m3:
            flush_md()
            parts.append(
                f'<p class="stamp-line"><img class="stamp-img" '
                f'src="{icon_prefix}stamps/{m3.group(1)}.png" alt="スタンプ" loading="lazy"></p>'
            )
            i += 1
            continue

        # (4) 進捗メーター行 [[meter:ラベル|value|max]] → 進捗バー
        m4 = RE_METER_LINE.match(line)
        if m4:
            flush_md()
            label = html_lib.escape(m4.group(1).strip())
            try:
                val, mx = float(m4.group(2)), float(m4.group(3))
            except ValueError:
                val, mx = 0.0, 0.0
            pct = max(0, min(100, round(val / mx * 100))) if mx > 0 else 0

            def _num(x: float) -> str:
                return str(int(x)) if x.is_integer() else str(x)

            parts.append(
                '<div class="meter">'
                f'<span class="meter-label">{label}</span>'
                f'<span class="meter-track"><span class="meter-fill" style="width:{pct}%"></span></span>'
                f'<span class="meter-value">{_num(val)} / {_num(mx)}</span>'
                '</div>'
            )
            i += 1
            continue

        md_buf.append(line)
        i += 1

    flush_md()
    return "\n".join(parts)


def decorate_article_body(body_html: str) -> str:
    """ファン主役フォーマット（2026-07-12）の後処理。
    ①h2にアンカーid付与 ②『📌 3行まとめ』をボックス化 ③『🔧 技術ノート』を<details>折りたたみ化
    ④h2目次を3行まとめ直後（無ければ先頭）に挿入。旧形式記事はどれも該当なしでほぼ素通り。"""
    heads: list[tuple[str, str]] = []
    _no = {"n": 0}

    def _assign(m: re.Match) -> str:
        anchor = f"sec-{len(heads)}"
        plain = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        heads.append((anchor, plain))
        # 目次（ol）の自動番号と本文見出しの番号を一致させる（2026-07-12るぴちゃん指示）。
        # 目次から除外する見出し（3行まとめ・技術ノート）には番号を振らない
        num = ""
        if "3行まとめ" not in plain and "技術ノート" not in plain:
            _no["n"] += 1
            num = f'{_no["n"]}. '
        # コーナー見出し（👀🎭🌸💡🎁）は番組テロップ風の帯に格上げ。
        # それ以外の本文h2は中身を span.hl で包む（複数行でも各行にマーカーが乗るように
        # box-decoration-break を span 側へ適用するため）。📌3行まとめはボックス側で装飾。
        head = m.group(1)
        if plain[:1] in "👀🎭🌸💡🎁":
            return f'<h2 id="{anchor}" class="corner-h2">{num}{head}</h2>'
        if plain.startswith("📌") or plain.startswith("💐"):
            return f'<h2 id="{anchor}">{num}{head}</h2>'
        return f'<h2 id="{anchor}"><span class="hl">{num}{head}</span></h2>'

    body_html = re.sub(r"<h2>(.*?)</h2>", _assign, body_html, flags=re.S)

    # 3行まとめ（h2＋直後のul）をボックス化
    body_html = re.sub(
        r'(<h2 id="[^"]+">📌\s*3行まとめ</h2>\s*<ul>.*?</ul>)',
        r'<div class="tldr-box">\1</div>', body_html, count=1, flags=re.S)

    # 技術ノート：見出しから次のh2（または本文末）までを折りたたみに包む
    m = re.search(r'<h2 id="[^"]+">🔧\s*技術ノート</h2>', body_html)
    if m:
        rest = body_html[m.end():]
        nxt = re.search(r"<h2 id=", rest)
        end = m.end() + (nxt.start() if nxt else len(rest))
        details = (
            '<details class="tech-note"><summary>🔧 技術ノート（今日の技術メモ・クリックで開く）</summary>'
            + body_html[m.end():end] + "</details>"
        )
        body_html = body_html[:m.start()] + details + body_html[end:]

    # 各トピック末の『### 📝 ポイント』を折りたたみに包む（v3フォーマット・2026-07-12。
    # 次の h2/h3 見出しまでが1つのポイント区画）
    result: list[str] = []
    idx = 0
    for m in re.finditer(r"<h3>📝[^<]*</h3>", body_html):
        if m.start() < idx:
            continue
        result.append(body_html[idx:m.start()])
        rest = body_html[m.end():]
        nxt = re.search(r"<h[23][ >]", rest)
        end = m.end() + (nxt.start() if nxt else len(rest))
        inner = body_html[m.end():end]
        # 各項目のラベルを太字化（LLM出力が素のテキストでも見やすくする）
        inner = re.sub(r"(初心者向け解説|技術メモ|ひとことまとめ)(：|:)", r"<strong>\1</strong>\2", inner)
        result.append(
            '<details class="tech-note point-note">'
            '<summary>📝 ポイント（初心者向け解説・技術メモ・まとめ）</summary>'
            + inner + "</details>"
        )
        idx = end
    if result:
        result.append(body_html[idx:])
        body_html = "".join(result)

    # 目次：3行まとめ・技術ノート（折りたたみ内へのジャンプは開かないため）を除いた
    # h2 が3つ以上あるときだけ挿入
    toc_items = [(a, t) for a, t in heads
                 if "3行まとめ" not in t and "技術ノート" not in t]
    if len(toc_items) >= 3:
        lis = "".join(f'<li><a href="#{a}">{html_lib.escape(t)}</a></li>' for a, t in toc_items)
        toc = f'<nav class="toc-box"><span class="toc-title">もくじ</span><ol>{lis}</ol></nav>'
        mbox = re.search(r'<div class="tldr-box">.*?</div>', body_html, flags=re.S)
        if mbox:
            body_html = body_html[:mbox.end()] + toc + body_html[mbox.end():]
        else:
            body_html = toc + body_html
    return body_html




def first_paragraph(lines: list[str]) -> str:
    """一覧用の抜粋（最初の通常段落のプレーンテキスト）。"""
    for line in lines:
        s = line.strip()
        if not s or s.startswith(("#", "!", ">", "-", "*", "|")) or RE_INLINE_TALK.match(s):
            continue
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        return s
    return ""


# === ページテンプレート ===
SNS = [
    ("X (Twitter)", "https://x.com/irisfionaAIBS"),
    ("YouTube", "https://www.youtube.com/@AIBloomSisters"),
    ("note", "https://note.com/rupi_airupi"),
    ("FANBOX", "https://lupinus-rossetti.fanbox.cc/"),
]

FONTS = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link href="https://fonts.googleapis.com/css2?family=Great+Vibes&family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;1,400;1,500&family=Jost:wght@300;400;500&family=Shippori+Mincho:wght@400;500;600&family=Zen+Kaku+Gothic+New:wght@300;400;500&family=Zen+Maru+Gothic:wght@400;500;700&display=swap" rel="stylesheet">'
)


def favicon_links(prefix: str) -> str:
    return (
        f'<link rel="icon" href="{prefix}favicon.ico" sizes="any">'
        f'<link rel="icon" type="image/png" sizes="32x32" href="{prefix}favicon-32x32.png">'
        f'<link rel="apple-touch-icon" href="{prefix}apple-touch-icon.png">'
    )


def header(prefix: str, active: str) -> str:
    def cls(name): return ' class="active"' if name == active else ""
    return (
        '<header class="site-header"><div class="container">'
        f'<a class="brand" href="{prefix}index.html">'
        '<span class="brand-script">Lupinus</span>'
        '<span class="brand-sub">AI Bloom Sisters</span></a>'
        '<button class="menu-toggle" aria-label="menu" onclick="document.getElementById(\'nav\').classList.toggle(\'open\')">≡</button>'
        '<nav class="nav" id="nav">'
        f'<a href="{prefix}index.html"{cls("home")}>Home</a>'
        f'<a href="{prefix}about.html"{cls("about")}>About</a>'
        f'<a href="{prefix}portfolio.html"{cls("portfolio")}>Portfolio</a>'
        f'<a href="{prefix}gallery.html"{cls("gallery")}>Gallery</a>'
        f'<a href="{prefix}blog/index.html"{cls("blog")}>Blog</a>'
        f'<a href="{prefix}sns.html"{cls("sns")}>SNS</a>'
        f'<a href="{prefix}coming-soon.html"{cls("contact")}>Contact</a>'
        '</nav></div></header>'
    )


def footer(prefix: str = "") -> str:
    sns = "".join(
        f'<a class="sns-link" href="{url}" target="_blank" rel="noopener"><span class="dot"></span>{name}</a>'
        for name, url in SNS
    )
    return (
        '<footer class="site-footer"><div class="container">'
        '<div class="brand-script">Lupinus Rossetti</div>'
        '<p class="tagline">AI Bloom Sisters &mdash; flower language: imagination</p>'
        f'<div class="sns-row">{sns}'
        '</div>'
        f'<p class="copy">&copy; {date.today().year} AI Bloom Sisters. All rights reserved.</p>'
        f'<p style="font-size:.78em;color:var(--ink-faint);margin-top:8px">'
        f'<a href="{prefix}privacy.html" style="color:var(--ink-faint)">プライバシーポリシー</a>'
        f'　<a href="{prefix}stream-info.html" style="color:var(--ink-faint)">配信のご案内</a>'
        f'</p>'
        '</div></footer>'
    )


# ページ別の背景装飾アニメ（decorations.css のパターン名・レイヤークラス・要素数）。
# ここに載せておかないと再生成のたびに装飾が剥がれる（2026-06-14 の喪失事故の再発防止）
DECOR_PATTERNS = {
    "about":   ("decor-leaf",   "decor-leaf-layer",   10),
    "sns":     ("decor-heart",  "decor-heart-layer",  10),
    "privacy": ("decor-snow",   "decor-snow-layer",   10),
    "blog":    ("decor-bubble", "decor-bubble-layer", 12),
}


def decor_parts(prefix: str, active: str) -> tuple:
    """(headに足すlinkタグ, bodyタグ, body直後の装飾レイヤー) を返す"""
    pat = DECOR_PATTERNS.get(active)
    if not pat:
        return "", "<body>", ""
    body_cls, layer_cls, count = pat
    link = f'<link rel="stylesheet" href="{prefix}assets/css/decorations.css">'
    body_tag = f'<body class="decor-page {body_cls}">'
    layer = (f'<div class="page-decor" aria-hidden="true">'
             f'<div class="decor-layer {layer_cls}">' + "<i></i>" * count +
             '</div></div>')
    return link, body_tag, layer


def page(title: str, prefix: str, active: str, body: str, desc: str = "",
         og_image: str = "", path: str = "", og_type: str = "website") -> str:
    """1ページ分のHTMLを生成。
    path: BASE_URL からの相対パス（例 "blog/index.html"）。canonical / og:url に使用。
    og_image: BASE_URL からの相対パス。未指定ならサイト共通画像。
    """
    img_rel = og_image or DEFAULT_OG_IMAGE
    og_image_abs = f"{BASE_URL}/{img_rel}"
    canonical = f"{BASE_URL}/{path}" if path else BASE_URL + "/"
    og = (
        f'<link rel="canonical" href="{canonical}">'
        f'<meta property="og:type" content="{og_type}">'
        f'<meta property="og:site_name" content="{html_lib.escape(SITE_NAME)}">'
        f'<meta property="og:title" content="{html_lib.escape(title)}">'
        f'<meta property="og:description" content="{html_lib.escape(desc)}">'
        f'<meta property="og:url" content="{canonical}">'
        f'<meta property="og:image" content="{og_image_abs}">'
        '<meta name="twitter:card" content="summary_large_image">'
        '<meta name="twitter:site" content="@irisfionaAIBS">'
        f'<meta name="twitter:title" content="{html_lib.escape(title)}">'
        f'<meta name="twitter:description" content="{html_lib.escape(desc)}">'
        f'<meta name="twitter:image" content="{og_image_abs}">'
    )
    # JSON-LD 構造化データ（Google公式推奨・SEO）。
    # 記事ページは Article、それ以外は WebSite。
    if og_type == "article":
        jsonld_obj = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": title,
            "description": desc,
            "image": og_image_abs,
            "url": canonical,
            "mainEntityOfPage": canonical,
            "author": {"@type": "Person", "name": "Lupinus Rossetti"},
            "publisher": {
                "@type": "Organization",
                "name": SITE_NAME,
                "logo": {"@type": "ImageObject",
                         "url": f"{BASE_URL}/{DEFAULT_OG_IMAGE}"}
            },
            "inLanguage": "ja-JP",
        }
    else:
        jsonld_obj = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": BASE_URL + "/",
            "inLanguage": "ja-JP",
        }
    jsonld = ('<script type="application/ld+json">' +
              json.dumps(jsonld_obj, ensure_ascii=False) +
              '</script>')
    decor_link, body_tag, decor_layer = decor_parts(prefix, active)
    return (
        '<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        '<meta name="google-site-verification" content="vmr51R1zcK5z3btUMgFGf_4-Veo8pUE7TCdoEpaSpaI">'
        f'<title>{html_lib.escape(title)}</title>'
        f'<meta name="description" content="{html_lib.escape(desc)}">'
        + favicon_links(prefix) + og + jsonld
        + f'<link rel="alternate" type="application/rss+xml" title="AIBS Diary" href="{BASE_URL}/feed.xml">'
        + f'<link rel="stylesheet" href="{prefix}assets/css/site.css">{decor_link}{FONTS}'
        '</head>' + body_tag + decor_layer
        + header(prefix, active)
        + body
        + footer(prefix)
        + reveal_script()
        + "</body></html>"
    )


def comments_section(post: dict) -> str:
    """記事下（前後ナビの下）のコメント欄。Cusdisのオープン APIを直接使う自前UI
    （2026-07-12るぴちゃん指示：日本語表記・Reply機能なし・全件インライン表示）。
    投稿は承認制（Cusdisダッシュボードで承認したものだけがAPIから返る）。"""
    if not CUSDIS_APP_ID:
        return (
            '<section class="comments-box comments-soon">'
            '<h2 class="comments-title">💬 コメント</h2>'
            '<p class="comments-note">コメント欄はただいま準備中だよ。もう少し待っててね🌸</p>'
            '</section>'
        )
    slug_js = json.dumps(post["slug"], ensure_ascii=False)
    return (
        '<section class="comments-box">'
        '<h2 class="comments-title">💬 コメント</h2>'
        '<p class="comments-note">お名前とコメントだけで送れるよ（承認されるとみんなに表示されます🌸）</p>'
        '<div id="aibs-comments"><p class="comment-empty">コメントを読み込み中…</p></div>'
        '<form id="aibs-comment-form" class="comment-form">'
        '<label>お名前<br><input type="text" id="c-nick" maxlength="40" placeholder="ニックネーム"></label>'
        '<label>コメント<br><textarea id="c-body" rows="4" maxlength="1000" '
        'placeholder="感想や、お楽しみコーナーへの回答をどうぞ！"></textarea></label>'
        '<button type="submit" class="btn">送信する</button>'
        '<p id="c-status" class="comment-status"></p>'
        '</form>'
        '<script>(function(){'
        f'var APP="{CUSDIS_APP_ID}",PID={slug_js},HOST="https://cusdis.com";'
        'var list=document.getElementById("aibs-comments");'
        'function esc(s){var d=document.createElement("div");d.textContent=s;return d.innerHTML;}'
        'function fmt(t){try{var d=new Date(t);return d.getFullYear()+"/"+(d.getMonth()+1)+"/"+d.getDate();}catch(e){return "";}}'
        'function render(items){'
        'if(!items.length){list.innerHTML=\'<p class="comment-empty">まだコメントはないよ。一番乗りしてみる？🌸</p>\';return;}'
        'list.innerHTML=\'<p class="comments-list-head">🌸 みんなのコメント（\'+items.length+\'件）</p>\'+'
        'items.map(function(c){return \'<div class="comment-item"><span class="comment-nick">\'+esc(c.by_nickname||"名無しさん")+\'</span><span class="comment-date">\'+fmt(c.createdAt)+\'</span><div class="comment-body">\'+esc(c.content||"")+\'</div></div>\';}).join("");}'
        'function load(){var all=[];'
        'function page(n){fetch(HOST+"/api/open/comments?appId="+APP+"&pageId="+encodeURIComponent(PID)+"&page="+n)'
        '.then(function(r){return r.json();})'
        '.then(function(j){var d=j.data||{};all=all.concat(d.data||[]);'
        'if(n<(d.pageCount||1)){page(n+1);}else{render(all);}})'
        '.catch(function(){list.innerHTML=\'<p class="comment-empty">コメントの読み込みに失敗しちゃった…再読み込みしてみてね</p>\';});}'
        'page(1);}'
        'load();'
        'document.getElementById("aibs-comment-form").addEventListener("submit",function(e){'
        'e.preventDefault();var st=document.getElementById("c-status");'
        'var nick=document.getElementById("c-nick").value.trim();'
        'var body=document.getElementById("c-body").value.trim();'
        'if(!nick||!body){st.textContent="お名前とコメントを入れてね";return;}'
        'st.textContent="送信中…";'
        'fetch(HOST+"/api/open/comments",{method:"POST",headers:{"Content-Type":"application/json"},'
        'body:JSON.stringify({appId:APP,pageId:PID,content:body,nickname:nick,pageUrl:location.href,pageTitle:document.title})})'
        '.then(function(r){if(!r.ok)throw 0;return r.json();})'
        '.then(function(){st.textContent="送信できたよ！承認されるとここに表示されます🌸";'
        'document.getElementById("aibs-comment-form").reset();})'
        '.catch(function(){st.textContent="送信に失敗しちゃった…時間をおいてもう一度試してみてね";});});'
        '})();</script>'
        '</section>'
    )


def reveal_script() -> str:
    """スクロール連動フェードイン（IntersectionObserver）。
    prefers-reduced-motion 環境では何もしない（CSS側で常時表示）。"""
    return (
        "<script>(function(){"
        "if(window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;"
        "var els=document.querySelectorAll('.reveal');if(!els.length||!('IntersectionObserver'in window))return;"
        "var io=new IntersectionObserver(function(es){es.forEach(function(e){"
        "if(e.isIntersecting){e.target.classList.add('is-visible');io.unobserve(e.target);}});},"
        "{rootMargin:'0px 0px -10% 0px'});"
        "els.forEach(function(el){io.observe(el);});"
        "})();</script>"
    )


# === ビルド本体 ===
HERO_WEBP_QUALITY = 85   # 🔧2026-12-07 るぴちゃん「ok」＝公開の束 7.3GB のうち heroes の PNG が 3.5GB → WebP にして軽くする


def _hero_to_webp(src: Path, dst: Path) -> None:
    """挿絵を WebP で書き出す（元の PNG/JPG は note-diary に残る）。dst が新しければ何もしない。
    同じ名前の古い .png/.jpg（前の書き出し）は消す＝公開の束に二重に載せない。"""
    if not (dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime):
        from PIL import Image
        with Image.open(src) as im:
            im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
            tmp = dst.with_suffix(".webp.tmp")
            im.save(tmp, "WEBP", quality=HERO_WEBP_QUALITY, method=6)
        tmp.replace(dst)
    for old in (dst.with_suffix(".png"), dst.with_suffix(".jpg")):
        if old.exists():
            old.unlink()


def copy_article_heroes(slug: str, date_iso: str) -> int:
    """記事のトピック挿絵（note-diary/heroes/{date}_{N}.png）を blog/heroes/{slug}_{N}.png へ
    コピーし、連番の枚数を返す（2026-07-12：冒頭1枚方式→各トピック見出し直下方式へ変更）。
    旧方式の単発 {date}.png が残っている場合は1枚目として扱う（後方互換）。"""
    heroes_src = DIARY_DIR / "heroes"
    if not heroes_src.exists():
        return 0
    count = 0
    missing = []
    # 2026-07-17是正：欠番で打ち切らず全番号を走査（例:_2欠損でも_3以降をコピー）。
    # 欠番はトピックと挿絵の対応ズレを生むため警告する。
    for i in range(1, 21):
        src = None
        for cand in (heroes_src / f"{date_iso}_{i}.png", heroes_src / f"{date_iso}_{i}.jpg"):
            if cand.exists():
                src = cand
                break
        if src is None:
            missing.append(i)
            continue
        HEROES_DIR.mkdir(parents=True, exist_ok=True)
        _hero_to_webp(src, HEROES_DIR / f"{slug}_{i}.webp")
        count = i
    gaps = [m for m in missing if m < count]
    if gaps:
        print(f"[WARN] heroes欠番あり {date_iso}: _{gaps} が無いまま _{count} まで存在。"
              f"トピックとの対応ズレの可能性 → 欠番分の再生成を推奨")
    if count == 0:
        for cand in (heroes_src / f"{date_iso}.png", heroes_src / f"{date_iso}.jpg"):
            if cand.exists():
                HEROES_DIR.mkdir(parents=True, exist_ok=True)
                _hero_to_webp(cand, HEROES_DIR / f"{slug}_1.webp")
                count = 1
                break
    return count


# 挿絵を付けない見出し（まとめ扱い）の印。🚨2026-10-27＝10/25 の話題の見出しに 💐 が付いていて
# まとめ扱いで飛ばされ、挿絵が1つずつずれた → 承認の門（finalize_daily_review.hero_heading_mismatch）も
# この判定を使う（ここを変えれば門も一緒に変わる）
NON_TOPIC_MARKS = ("3行まとめ", "技術ノート", "💐")
RE_H2_BLOCK = re.compile(r'<h2 id="[^"]+"[^>]*>.*?</h2>', re.S)


def non_topic_mark(plain: str):
    """見出しの文字がまとめ扱いなら当たった印を、話題の見出しなら None を返す"""
    for mk in NON_TOPIC_MARKS:
        if mk in plain:
            return mk
    return None


def topic_headings(body_html: str):
    """(話題の見出し, [(まとめ扱いの見出し, 当たった印)]) を返す（insert_topic_heroes と同じ判定）"""
    topics, skipped = [], []
    for m in RE_H2_BLOCK.finditer(body_html):
        plain = re.sub(r"<[^>]+>", "", m.group(0)).strip()
        mk = non_topic_mark(plain)
        if mk:
            skipped.append((plain, mk))
        else:
            topics.append(plain)
    return topics, skipped


def insert_topic_heroes(body_html: str, slug: str, count: int, title: str) -> str:
    """トピック見出し（番号付きh2のうち💐まとめ以外）の直下に挿絵を順番に差し込む。"""
    if not count:
        return body_html
    slot = {"n": 0}

    def _repl(m: re.Match) -> str:
        plain = re.sub(r"<[^>]+>", "", m.group(0))
        if non_topic_mark(plain):
            return m.group(0)
        slot["n"] += 1
        if slot["n"] > count:
            return m.group(0)
        i = slot["n"]
        # 欠番ガード（2026-07-17）：実体の無い番号は差し込まない（壊れimg防止）
        hero_path = HEROES_DIR / f"{slug}_{i}.webp"
        if not hero_path.exists():
            return m.group(0)
        # width/height属性で実寸比を事前確保（2026-07-18）：CSSをheight:autoにした
        # ため、属性が無いと読み込み前の高さ0でlazy発火不良・レイアウトずれが起きる
        try:
            from PIL import Image
            with Image.open(hero_path) as im:
                w, h = im.size
            size_attr = f' width="{w}" height="{h}"'
        except Exception:
            size_attr = ""
        return (
            m.group(0)
            + f'<figure class="article-figure"><img src="../heroes/{slug}_{i}.webp" '
            + f'alt="{html_lib.escape(title)} の挿絵{i}" loading="lazy"{size_attr}></figure>'
        )

    return RE_H2_BLOCK.sub(_repl, body_html)


# タグ自動付与の辞書（本文＋タイトルに含まれるキーワード → タグ名）。
# frontmatter を持たない既存日記に合わせ、内容ベースで軽く分類する。
TAG_RULES = {
    "演出": ["演出", "エフェクト", "カメラ", "カット", "見せ場"],
    "台本": ["台本", "脚本", "セリフ", "ストーリー", "プロット"],
    "AI": ["AI", "LLM", "生成", "プロンプト", "モデル"],
    "音": ["音", "BGM", "SFX", "効果音", "音楽"],
    "映像": ["映像", "動画", "アニメ", "レンダリング", "ショート"],
    "パイプライン": ["パイプライン", "ツール", "自動化", "ワークフロー", "総点検", "土台"],
}


def extract_tags(title: str, lines: list[str]) -> list[str]:
    text = title + "\n" + "\n".join(lines)
    tags = []
    for tag, kws in TAG_RULES.items():
        if any(kw in text for kw in kws):
            tags.append(tag)
    return tags


def stale_titles(cc_dir, lp_dir) -> set:
    """🚨2026-12-29＝レビュー中に題を変えた日は、公開側に**前の題の md** が残り、公開した時に古い版と新しい版が
    両方ページになった（12/16 の古い版が実際に出た）。元（ClaudeCode 側）に同じ日の md が在るのに、
    その名前の md が元に無い物＝前の題の写し。ファイルは消さず、ページにしない。元にその日が無い古い記事は今までどおり出す。"""
    pat = re.compile(r"\d{4}-\d{2}-\d{2}_.+\.md$")
    cc = {p.name for p in cc_dir.glob("*.md") if pat.match(p.name)} if cc_dir.exists() else set()
    days = {n[:10] for n in cc}
    return {p.name for p in lp_dir.glob("*.md") if pat.match(p.name) and p.name[:10] in days and p.name not in cc}


def load_posts():
    posts = []
    stale = stale_titles(CLAUDECODE_DIARY, DIARY_DIR)
    # 🚨2026-08-19：**まだレビューが済んでいない日の記事はサイトに出さない**。
    #   `prepare_daily_review.py` が置く `_pending_review_{日付}.md` が残っている日＝
    #   るぴちゃんがまだ画像を見ていない日。`finalize_daily_review.py --approve` が
    #   このマーカーを消すので、承認された日だけが公開される。
    #   これが無かったため、**8/17を承認しただけで、レビュー中だった8/18も一緒に公開された**
    #   （build_blog は note-diary の記事mdを無条件に全部読む作りだった）。
    #   過去記事はマーカーが無いので今までどおり出る。
    #   🚨マーカーの置き場は **`C:\ClaudeCode\note-diary`**（prepare_daily_review.py の出力先）で、
    #     記事mdの実体 `DIARY_DIR`（C:\LupinusPrivate\note-diary）とは**別のディレクトリ**。
    #     ここを取り違えると「実装したのに一度も効かない」＝実測で発見（緑に見えて素通りした）。
    pending = set()
    for base in (CLAUDECODE_DIARY, DIARY_DIR):
        if not base.exists():
            continue
        for mk in base.glob("_pending_review_*.md"):
            mm = re.match(r"_pending_review_(\d{4}-\d{2}-\d{2})\.md$", mk.name)
            if mm:
                pending.add(mm.group(1))
    for p in sorted(DIARY_DIR.glob("*.md")):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})_(?P<rest>.+)\.md$", p.name)
        if not m:
            continue
        ds = "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
        if p.name in stale:
            print("  [前の題の版なので出さない] %s" % p.name)
            continue
        if ds in pending:
            print("  [レビュー待ちなので出さない] %s" % p.name)
            continue
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        raw = p.read_text(encoding="utf-8").splitlines()
        title = None
        body_start = 0
        for idx, line in enumerate(raw):
            mt = RE_H1.match(line)
            if mt:
                title = mt.group("t").strip()
                body_start = idx + 1
                break
        if title is None:
            title = m.group("rest")
        body_lines = raw[body_start:]
        posts.append({
            "date": d,
            "slug": f"{d.isoformat()}_{re.sub(r'[^0-9A-Za-z一-龥ぁ-んァ-ヶー]+', '-', m.group('rest')).strip('-')}",
            "title": title,
            "lines": body_lines,
            "excerpt": first_paragraph(body_lines),
            "tags": extract_tags(title, body_lines),
        })
    posts.sort(key=lambda x: x["date"], reverse=True)
    return posts


REDIRECTS_JSON = SITE_DIR / "data" / "blog_redirects.json"   # {旧slug: 新slug}


def write_redirects(live_slugs) -> int:
    """題を変えて公開し直した記事の古い URL に「移動しました」のページを置く（archive.html と同じ形・2026-12-28）。
    孤児クリーンアップの後に呼ぶ（毎回消えて毎回作り直す）。今の記事と同じ slug・行き先の無い行は書かない。"""
    if not REDIRECTS_JSON.exists():
        return 0
    n = 0
    for old, new in json.loads(REDIRECTS_JSON.read_text(encoding="utf-8")).items():
        if old in live_slugs:
            continue
        if new not in live_slugs:
            print(f"[WARN] 移動の案内の行き先が無い: {old} → {new}")
            continue
        href = html_lib.escape(f"{new}.html")
        (POSTS_DIR / f"{old}.html").write_text(
            '<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
            '<title>ページが移動しました | Lupinus Rossetti Diary</title>'
            f'<link rel="canonical" href="{href}"><meta http-equiv="refresh" content="0; url={href}">'
            f'</head><body><p>この日記は <a href="{href}">新しいページ</a> へ移動しました。</p></body></html>',
            encoding="utf-8")
        n += 1
    if n:
        print(f"[redirect] 古い URL の案内 {n} 件")
    return n


def build():
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    # アイコンを同梱コピー
    BLOG_ICONS.mkdir(parents=True, exist_ok=True)
    copied = 0
    if DIARY_ICONS.exists():
        for ic in DIARY_ICONS.glob("*.png"):
            shutil.copy2(ic, BLOG_ICONS / ic.name)
            copied += 1

    # スタンプ素材を同梱コピー（記事本文の stamp 行が ../stamps/ を参照する）
    stamps_src = SITE_DIR / "images" / "image" / "stamps"
    if stamps_src.exists():
        blog_stamps = BLOG_DIR / "stamps"
        blog_stamps.mkdir(parents=True, exist_ok=True)
        for sp in stamps_src.glob("*.png"):
            shutil.copy2(sp, blog_stamps / sp.name)

    posts = load_posts()

    # 一覧カードのタイトルサムネは「三姉妹アイコン並び」で全記事統一（compose 固定）。
    # 表情は日付ごとに変わる EXPR_SETS で自然なバリエーションを出す。
    # Gemini生成イラストは一覧には使わず、記事本文内に回す（DIARY_THUMBS 参照）。
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)

    # 🔄 ClaudeCode/note-diary/thumbs/ → LupinusPrivate/note-diary/thumbs/ 自動同期
    # （2026-06-17：gen_blog_thumb.py 出力先と build_blog.py 入力先のズレを毎回ここで吸収）
    if CLAUDECODE_DIARY_THUMBS.exists():
        DIARY_THUMBS.mkdir(parents=True, exist_ok=True)
        synced = 0
        # png/jpg 両対応（precheck_thumbs・gemini_candidates が jpg も採用候補にしているのと
        # 揃えないと「precheckはOK✨なのに実体はpngしか同期されずPIL落ち」という食い違いが起きる）
        for pattern in ("*.png", "*.jpg"):
            for src in CLAUDECODE_DIARY_THUMBS.glob(pattern):
                dst = DIARY_THUMBS / src.name
                if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
                    shutil.copy2(src, dst)
                    synced += 1
        if synced:
            print(f"[sync] ClaudeCode→LupinusPrivate thumbs同期: {synced}件")

    # 🔄 ClaudeCode/note-diary/heroes/ →  LupinusPrivate/note-diary/heroes/ 自動同期
    # （「今日の一コマ」挿絵。gen側の出力先とbuild側の入力先のズレをthumbs同様ここで吸収）
    cc_heroes = CLAUDECODE_DIARY / "heroes"
    if cc_heroes.exists():
        diary_heroes = DIARY_DIR / "heroes"
        diary_heroes.mkdir(parents=True, exist_ok=True)
        synced_h = 0
        for pattern in ("*.png", "*.jpg"):
            for src in cc_heroes.glob(pattern):
                dst = diary_heroes / src.name
                if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
                    shutil.copy2(src, dst)
                    synced_h += 1
        if synced_h:
            print(f"[sync] ClaudeCode→LupinusPrivate heroes同期: {synced_h}件")

    pil_only_posts = []  # Gemini版が無くPIL合成になった記事を集計
    for post in posts:
        out_path = THUMBS_DIR / f'{post["slug"]}.png'
        # Gemini版（note-diary/thumbs/{slug}.png or {date}.png）があれば優先採用
        # 無ければPILで自動合成（ensure_thumb 経由で override 判定）
        slug = post["slug"]
        date_iso = post["date"].isoformat()
        gemini_candidates = [
            DIARY_THUMBS / f"{slug}.png",
            DIARY_THUMBS / f"{date_iso}.png",
            DIARY_THUMBS / f"{slug}.jpg",
            DIARY_THUMBS / f"{date_iso}.jpg",
        ]
        if not any(p.exists() for p in gemini_candidates):
            pil_only_posts.append((slug, post["title"]))
        make_thumb.ensure_thumb(
            slug, date_iso, jp_date(post["date"]),
            post["title"], "", out_path)
        post["thumb"] = f'{post["slug"]}.png'
        # 記事本文内に差し込むトピック挿絵（あれば）をサイトへコピー
        post["hero_count"] = copy_article_heroes(post["slug"], post["date"].isoformat())

    # ⚠️ PIL自動合成になった記事を最後に警告（手動でgen_blog_thumb.py再生成が必要）
    if pil_only_posts:
        print()
        print(f"[WARN] ❌ Gemini版hero画像が無い記事 {len(pil_only_posts)} 件（PIL自動合成のまま）：")
        for slug, title in pil_only_posts:
            print(f"  - {slug}")
        print()
        print("  → DOCS/01_blog.md 違反。次回blog-daily-update実行時にgen_blog_thumb.pyで生成する必要あり。")
        print("  → 手動補填コマンド例：")
        print("    cd C:\\ClaudeCode\\note-diary && python gen_blog_thumb.py \\")
        print('      --out "thumbs\\<slug>.png" --prompt "<記事内容に合うプロンプト>" \\')
        print("      --chars lupinus,iris,fiona --count 1 --media-type note")
        print()

    # 各記事ページ（posts は date 降順）
    n = len(posts)
    for idx, post in enumerate(posts):
        body_html = parse_body(post["lines"], icon_prefix="../")
        # ヘッダーは三姉妹アイコン並びの thumb で統一。トピック挿絵は
        # decorate後に各トピック見出しの直下へ差し込む（2026-07-12方式変更）
        header_img_src = f'../thumbs/{post["thumb"]}'
        body_html = decorate_article_body(body_html)
        body_html = insert_topic_heroes(
            body_html, post["slug"], post.get("hero_count", 0), post["title"])
        # 連載Day番号（日付昇順の通算。postsは降順配列なので末尾が Day 1）
        day_no = n - idx
        # 旧v2フォーマットの主役マーカーが残っていたら除去（主役制度は2026-07-12に廃止）
        body_html = re.sub(r"<!--main:(?:lupinus|iris|fiona)-->", "", body_html)
        main_cls = ""
        chip_label = f"Day {day_no}"
        tags_html = ""
        if post.get("tags"):
            chips = "".join(
                f'<a class="tag-chip" href="../index.html#tag={t}">#{html_lib.escape(t)}</a>'
                for t in post["tags"]
            )
            tags_html = f'<div class="article-tags">{chips}</div>'
        # 前後ナビ（降順配列なので idx-1 が新しい記事＝「次の記事」、idx+1 が古い＝「前の記事」）
        newer = posts[idx - 1] if idx > 0 else None
        older = posts[idx + 1] if idx + 1 < n else None
        prevnext = []
        if older:
            prevnext.append(
                f'<a class="pn pn-prev" href="{older["slug"]}.html">'
                f'<span class="pn-label">&larr; 前の記事</span>'
                f'<span class="pn-title">{html_lib.escape(older["title"])}</span></a>'
            )
        else:
            prevnext.append('<span class="pn pn-empty"></span>')
        if newer:
            prevnext.append(
                f'<a class="pn pn-next" href="{newer["slug"]}.html">'
                f'<span class="pn-label">次の記事 &rarr;</span>'
                f'<span class="pn-title">{html_lib.escape(newer["title"])}</span></a>'
            )
        else:
            prevnext.append('<span class="pn pn-empty"></span>')
        article = (
            f'<main class="article{main_cls}">'
            '<header class="article-header">'
            f'<img class="article-thumb" src="{header_img_src}" alt="{html_lib.escape(post["title"])}" '
            f'fetchpriority="high">'
            f'<div class="date">{jp_date(post["date"])}<span class="day-chip">{chip_label}</span></div>'
            f'<h1>{html_lib.escape(post["title"])}</h1>'
            f'{tags_html}'
            '</header>'
            f'<div class="article-body">{body_html}</div>'
            '</main>'
            f'<nav class="post-prevnext">{"".join(prevnext)}</nav>'
            + comments_section(post)
            + '<div class="follow-update" style="max-width:560px;margin:36px auto 0;padding:22px 26px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,0.5);text-align:center">'
            '<p style="margin:0 0 10px;font-family:var(--font-serif);color:var(--accent-deep);font-size:1.05rem;letter-spacing:.04em">次の更新を逃さない</p>'
            '<p style="margin:0 0 14px;color:var(--ink-soft);font-size:.92rem">日記の更新は <strong>X</strong> でもお知らせ。<strong>RSS</strong> でも購読できます。</p>'
            '<div class="hero-actions" style="justify-content:center;gap:12px;margin-top:8px">'
            '<a class="btn" href="https://x.com/irisfionaAIBS" target="_blank" rel="noopener">Xでフォロー</a>'
            '<a class="btn" href="../../feed.xml">RSS購読</a>'
            '</div>'
            '</div>'
            '<nav class="article-nav">'
            '<a class="btn" href="../index.html">&larr; 日記一覧へ</a>'
            '<a class="btn" href="../../index.html">Home</a>'
            '<button class="btn" type="button" id="random-post-btn">ランダムで1本</button>'
            '</nav>'
            '<script>(function(){'
            'var slugs=' + json.dumps([p["slug"] for p in posts], ensure_ascii=False) + ';'
            'var cur=' + json.dumps(post["slug"], ensure_ascii=False) + ';'
            'var btn=document.getElementById("random-post-btn");if(!btn)return;'
            'btn.addEventListener("click",function(){'
            'var pool=slugs.filter(function(s){return s!==cur;});'
            'if(!pool.length)return;'
            'var pick=pool[Math.floor(Math.random()*pool.length)];'
            'location.href=pick+".html";'
            '});'
            '})();</script>'
        )
        out = page(
            f'{post["title"]} | Lupinus Rossetti Diary',
            prefix="../../", active="blog", body=article,
            desc=post["excerpt"][:110],
            og_image=f'blog/thumbs/{post["thumb"]}',
            path=f'blog/posts/{post["slug"]}.html',
            og_type="article",
        )
        (POSTS_DIR / f'{post["slug"]}.html').write_text(out, encoding="utf-8")

    # 一覧ページ
    cards = []
    for post in posts:
        search_blob = (post["title"] + " " + post["excerpt"] + " " + " ".join(post.get("tags", []))).lower()
        tag_attr = " ".join(post.get("tags", []))
        chips = "".join(f'<span class="tag-chip">#{html_lib.escape(t)}</span>' for t in post.get("tags", []))
        cards.append(
            f'<a class="diary-card" href="posts/{post["slug"]}.html" '
            f'data-tags="{html_lib.escape(tag_attr)}" data-search="{html_lib.escape(search_blob)}">'
            f'<div class="cover-img"><img src="thumbs/{post["thumb"]}" alt="{html_lib.escape(post["title"])}" loading="lazy"></div>'
            '<div class="body">'
            f'<div class="date">{jp_date(post["date"])}</div>'
            f'<h3>{html_lib.escape(post["title"])}</h3>'
            f'<p class="excerpt">{html_lib.escape(post["excerpt"])}</p>'
            f'<div class="card-tags">{chips}</div>'
            '<span class="more">つづきを読む</span>'
            '</div></a>'
        )

    # 全タグを出現頻度順に
    all_tags = {}
    for post in posts:
        for t in post.get("tags", []):
            all_tags[t] = all_tags.get(t, 0) + 1
    tag_buttons = '<button class="tag-filter active" data-tag="">すべて</button>' + "".join(
        f'<button class="tag-filter" data-tag="{html_lib.escape(t)}">#{html_lib.escape(t)} <span class="cnt">{c}</span></button>'
        for t, c in sorted(all_tags.items(), key=lambda kv: (-kv[1], kv[0]))
    )

    controls = (
        '<div class="diary-controls">'
        '<div class="diary-search">'
        '<input type="search" id="diary-search" placeholder="日記を検索…" aria-label="日記を検索">'
        '</div>'
        f'<div class="tag-filters">{tag_buttons}</div>'
        '</div>'
    )

    list_body = (
        '<section class="blog-hero"><div class="container">'
        '<span class="eyebrow">AIBS Diary</span>'
        '<h1>三姉妹のものづくり日記</h1>'
        '<div class="blog-hero-visual"><img src="heroes/blog_index_hero.png" '
        'alt="日記を書く三姉妹（ルピナス・アイリス・フィオナ）" fetchpriority="high"></div>'
        '<p class="lead">AIを使ったショートアニメ動画づくりの裏側を、'
        '三姉妹がわいわいお喋りしながらお届けします。むずかしい言葉は、そのつどかみ砕いて。</p>'
        '</div></section>'
        '<section class="section" style="padding-top:0"><div class="container">'
        + (controls if cards else "")
        + f'<div class="diary-list" id="diary-list">{"".join(cards) if cards else "<p class=center>まだ日記がありません。</p>"}</div>'
        '<p class="center diary-empty" id="diary-empty" hidden style="color:var(--ink-soft)">該当する日記が見つかりませんでした。</p>'
        '</div></section>'
        + diary_filter_script()
    )
    out = page("Diary | Lupinus Rossetti", prefix="../", active="blog", body=list_body,
               desc="AI Bloom Sisters 三姉妹がお届けする、AI動画づくりのものづくり日記。",
               path="blog/index.html")
    (BLOG_DIR / "index.html").write_text(out, encoding="utf-8")

    inject_latest_into_home(posts)
    inject_latest_videos_into_home()
    build_sns()
    build_about()
    build_privacy()
    build_schedule_into_home()
    build_feed(posts)
    build_sitemap_robots(posts)

    # 孤児クリーンアップ（2026-07-12）：リライトで記事タイトル（slug）が変わると、
    # 旧slugのHTML/サムネがbuild対象外の孤児として残り「同日2記事」に見えてしまう。
    # 生成物（html/カード用png）はbuildが毎回全量作り直すので、現posts集合に無いものは安全に削除できる。
    # ※記事md本体はここでは絶対に消さない（mdの孤児は従来通り警告のみ）
    live_slugs = {p["slug"] for p in posts}
    cleaned = 0
    for orphan in POSTS_DIR.glob("*.html"):
        if orphan.stem not in live_slugs:
            orphan.unlink()
            print(f"[clean] 旧slugの孤児記事HTMLを削除: {orphan.name}")
            cleaned += 1
    for orphan in THUMBS_DIR.glob("*.png"):
        if orphan.stem not in live_slugs:
            orphan.unlink()
            cleaned += 1
    # slug由来でない常設画像（ブログ一覧ヒーロー等）は孤児扱いしない
    _PROTECTED_HEROES = {"blog_index_hero"}
    for orphan in HEROES_DIR.glob("*.*") if HEROES_DIR.exists() else []:
        if orphan.stem in _PROTECTED_HEROES:
            continue
        # トピック挿絵は {slug}_{N}.png 形式なので、連番を外したベース名でも照合する
        base = re.sub(r"_\d+$", "", orphan.stem)
        if orphan.stem not in live_slugs and base not in live_slugs:
            orphan.unlink()
            cleaned += 1
    if cleaned:
        print(f"[clean] 孤児クリーンアップ合計 {cleaned} 件")
    write_redirects(live_slugs)

    heroes = sum(p.get("hero_count", 0) for p in posts)
    print(f"[build] 記事 {len(posts)} 件 / アイコン {copied} 枚 / "
          f"一覧カード: アイコン並び統一 / 本文内イラスト {heroes} 枚 / 出力: {BLOG_DIR}")
    print(f"[build] feed.xml / sitemap.xml / robots.txt / about.html 生成")
    return posts


# === アーカイブページ（YouTube/TikTok/Instagram をプラットフォーム別に） ===
PLATFORM_DOT = {
    "youtube": "#e0809a", "tiktok": "#8e7cc3", "instagram": "#c9a85c",
}


def _yt_card(item):
    vid = item.get("id", "")
    title = html_lib.escape(item.get("title", ""))
    d = item.get("date", "")
    return (
        f'<a class="work-card" href="https://youtu.be/{vid}" target="_blank" rel="noopener">'
        f'<div class="thumb"><img src="https://img.youtube.com/vi/{vid}/hqdefault.jpg" alt="{title}" loading="lazy"></div>'
        f'<div class="body"><span class="tag">{d}</span><h3 style="font-size:1.1rem">{title}</h3></div></a>'
    )


def _generic_card(item):
    url = item.get("url", "#")
    title = html_lib.escape(item.get("title", ""))
    d = item.get("date", "")
    thumb = item.get("thumb", "")
    cover = (f'<div class="thumb"><img src="{html_lib.escape(thumb)}" alt="{title}" loading="lazy"></div>'
             if thumb else '<div class="thumb" style="background:linear-gradient(135deg,var(--lupinus-soft),var(--fiona-soft))"></div>')
    return (
        f'<a class="work-card" href="{html_lib.escape(url)}" target="_blank" rel="noopener">'
        f'{cover}<div class="body"><span class="tag">{d}</span><h3 style="font-size:1.1rem">{title}</h3></div></a>'
    )


# SNSプラットフォームのブランド表現（公式ブランドカラー＋自社描き起こしSVGシルエット）。
# 公式アセットを直接再配布せず、ブランドカラーのみ準拠した簡易シルエットで安全運用する。
SNS_BRAND = {
    "x": {
        "bg": "#000000",
        "svg": '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M18.244 2H21l-6.52 7.46L22 22h-6.79l-4.74-6.18L4.8 22H2l7-8L2.05 2H9l4.27 5.65L18.244 2zm-2.38 18h1.86L7.24 4H5.27l10.594 16z"/></svg>',
    },
    "threads": {
        "bg": "#000000",
        "svg": '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M12.18 22h-.07C8.18 21.97 5.4 20.62 3.85 18a10.55 10.55 0 0 1-1.45-5.49v-1.04c.05-2.4.75-4.45 2.07-6.05C5.92 3.6 8.08 2.55 10.94 2.51h.05c2.16 0 3.96.5 5.36 1.5 1.32.94 2.25 2.28 2.76 3.99l-1.94.58c-.84-2.84-2.97-4.27-6.18-4.27h-.04c-2.18.03-3.83.81-4.91 2.31C5.04 7.99 4.54 9.66 4.5 11.45v.94c.04 2.04.6 3.71 1.67 4.96 1.18 1.39 2.95 2.13 5.27 2.21 2.05.07 3.51-.34 4.74-1.32.97-.78 1.51-1.86 1.66-3.33-.46-.32-1.06-.61-1.79-.86-.78-.27-1.65-.45-2.59-.51-.83-.05-1.58.07-2.21.36-.65.3-1.04.74-1.16 1.32-.07.35-.04.66.09.91.13.25.36.46.69.61.45.21 1.01.31 1.66.31.43 0 .88-.04 1.34-.11l.34 1.97c-.55.09-1.11.14-1.68.14-1.04 0-1.94-.18-2.65-.55-.81-.4-1.4-1-1.72-1.76-.32-.74-.39-1.58-.21-2.45.27-1.29 1.08-2.27 2.36-2.86.95-.44 2.07-.63 3.32-.55 1.21.08 2.33.31 3.34.66.82.28 1.55.62 2.16 1.02.04-.66-.04-1.24-.23-1.74-.31-.79-.92-1.4-1.83-1.81-.84-.38-1.93-.5-3.22-.36L13 9.3c1.55-.16 2.86 0 3.93.49 1.25.56 2.13 1.47 2.55 2.63.45 1.21.43 2.69-.05 4.41-.41 1.46-1.16 2.69-2.25 3.66-1.35 1.18-3.12 1.84-5.27 1.84z"/></svg>',
    },
    "tiktok": {
        "bg": "#000000",
        "svg": '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M19.59 6.69a4.83 4.83 0 0 1-3.77-4.25V2h-3.45v13.67a2.89 2.89 0 0 1-5.2 1.74 2.89 2.89 0 0 1 2.31-4.64c.298-.001.595.046.88.135V9.4a6.33 6.33 0 0 0-1-.08A6.34 6.34 0 0 0 5.8 20.1a6.34 6.34 0 0 0 10.86-4.43V8.45a8.16 8.16 0 0 0 4.77 1.52V6.54a4.85 4.85 0 0 1-1.84-.15z"/></svg>',
    },
    "instagram": {
        "bg": "linear-gradient(135deg,#f58529,#dd2a7b 50%,#8134af 90%)",
        "svg": '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M12 2c2.717 0 3.056.01 4.122.06 1.065.05 1.79.217 2.428.465.66.254 1.216.598 1.772 1.153.509.5.902 1.105 1.153 1.772.247.637.415 1.363.465 2.428.047 1.066.06 1.405.06 4.122 0 2.717-.01 3.056-.06 4.122-.05 1.065-.218 1.79-.465 2.428a4.883 4.883 0 0 1-1.153 1.772c-.5.508-1.105.902-1.772 1.153-.637.247-1.363.415-2.428.465-1.066.047-1.405.06-4.122.06-2.717 0-3.056-.01-4.122-.06-1.065-.05-1.79-.218-2.428-.465a4.89 4.89 0 0 1-1.772-1.153 4.904 4.904 0 0 1-1.153-1.772c-.248-.637-.415-1.363-.465-2.428C2.013 15.056 2 14.717 2 12c0-2.717.01-3.056.06-4.122.05-1.066.217-1.79.465-2.428a4.88 4.88 0 0 1 1.153-1.772A4.897 4.897 0 0 1 5.45 2.525c.638-.248 1.362-.415 2.428-.465C8.944 2.013 9.283 2 12 2zm0 5a5 5 0 1 0 0 10 5 5 0 0 0 0-10zm6.5-.25a1.25 1.25 0 0 0-2.5 0 1.25 1.25 0 0 0 2.5 0zM12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6z"/></svg>',
    },
    "twitch": {
        "bg": "#9146FF",
        "svg": '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M11.571 4.714h1.715v5.143H11.57zm4.715 0H18v5.143h-1.714zM6 0L1.714 4.286v15.428h5.143V24l4.286-4.286h3.428L22.286 12V0zm14.571 11.143l-3.428 3.428h-3.429l-3 3v-3H6.857V1.714h13.714Z"/></svg>',
    },
}


def _sns_mark(plat, size_cls=""):
    b = SNS_BRAND.get(plat)
    if not b:
        return (f'<span class="sns-mark{size_cls}" '
                f'style="background:linear-gradient(135deg,var(--lupinus),var(--fiona))">•</span>')
    return f'<span class="sns-mark{size_cls}" style="background:{b["bg"]}">{b["svg"]}</span>'


def _x_timeline(sec):
    """X公式 widgets.js を用いたタイムライン埋め込み。読み込めない場合はリンクで代替。"""
    url = sec.get("profile_url", "")
    handle = sec.get("handle", "")
    return (
        '<div class="sns-feed">'
        '<div class="sns-feed-head">'
        + _sns_mark("x")
        + f'<div><h3>{html_lib.escape(sec.get("label", ""))}</h3>'
        f'<div class="handle">{html_lib.escape(handle)}</div></div></div>'
        '<div class="sns-embed">'
        f'<a class="twitter-timeline" data-height="420" data-theme="light" data-chrome="noheader nofooter transparent" '
        f'href="{html_lib.escape(url)}?ref_src=twsrc%5Etfw">{html_lib.escape(handle)} のポスト</a>'
        '</div>'
        f'<p class="sns-fallback"><a href="{html_lib.escape(url)}" target="_blank" rel="noopener">'
        '読み込めないときはこちらから →</a></p>'
        '</div>'
    )


def _sns_card_feed(sec):
    """タイムライン埋め込みができないSNS（Threads等）を紹介カード風フィードで表示。"""
    url = sec.get("profile_url", "")
    return (
        '<div class="sns-feed">'
        '<div class="sns-feed-head">'
        + _sns_mark(sec.get("platform", ""))
        + f'<div><h3>{html_lib.escape(sec.get("label", ""))}</h3>'
        f'<div class="handle">{html_lib.escape(sec.get("handle", ""))}</div></div></div>'
        f'<p style="color:var(--ink-soft);font-size:.9rem;margin:0 0 16px">{html_lib.escape(sec.get("desc", ""))}</p>'
        f'<p class="sns-fallback"><a class="btn" href="{html_lib.escape(url)}" target="_blank" rel="noopener">'
        '最新の投稿を見る →</a></p>'
        '</div>'
    )


def _sns_card(sec):
    url = sec.get("profile_url", "")
    return (
        f'<a class="sns-card" href="{html_lib.escape(url)}" target="_blank" rel="noopener">'
        + _sns_mark(sec.get("platform", ""))
        + f'<h3>{html_lib.escape(sec.get("label", ""))}</h3>'
        f'<div class="handle">{html_lib.escape(sec.get("handle", ""))}</div>'
        f'<p>{html_lib.escape(sec.get("desc", ""))}</p>'
        '<span class="visit">プロフィールへ →</span>'
        '</a>'
    )


def build_sns():
    data_path = SITE_DIR / "data" / "archive.json"
    if not data_path.exists():
        return
    data = json.loads(data_path.read_text(encoding="utf-8"))
    max_cards = data.get("max_cards", 4)

    # --- SNS紹介ブロック ---
    sns = data.get("sns", [])
    by_key = {s.get("key"): s for s in sns}
    # X→Threads の順でタイムライン枠（Xを上＝左、Threadsを右）
    timeline_keys = ["x", "threads"]
    feeds = []
    for k in timeline_keys:
        s = by_key.get(k)
        if not s:
            continue
        if s.get("embed") == "timeline" and k == "x":
            feeds.append(_x_timeline(s))
        else:
            feeds.append(_sns_card_feed(s))
    timelines_html = f'<div class="sns-timelines">{"".join(feeds)}</div>' if feeds else ""

    card_keys = ["tiktok", "instagram", "twitch"]
    cards = "".join(_sns_card(by_key[k]) for k in card_keys if k in by_key)
    cards_html = f'<div class="sns-cards">{cards}</div>' if cards else ""

    sns_section = (
        '<section class="section"><div class="container">'
        '<div class="section-head">'
        '<span class="eyebrow">Follow Us</span>'
        '<h2 class="section-title">SNS</h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '<p style="color:var(--ink-soft);margin-top:14px">'
        '最新の活動や告知は各SNSでお届けしています。気になるところからのぞいてみてください。</p>'
        '</div>'
        '<figure class="sns-figure"><img src="images/image/creation/sns_connect.png" '
        'alt="花とリボンに彩られたSNSのイメージ" loading="lazy"></figure>'
        + timelines_html
        + (f'<div style="margin-top:34px">{cards_html}</div>' if cards_html else "")
        + '</div></section>'
    )

    sections_html = [sns_section]
    yt_sections = data.get("sections", [])
    for j, sec in enumerate(yt_sections):
        plat = sec.get("platform", "")
        items = sec.get("items", [])
        # 最新順（date降順）に並べ、最大 max_cards 件まで実カード表示
        items_sorted = sorted(items, key=lambda it: it.get("date", ""), reverse=True)
        shown = items_sorted[:max_cards]
        overflow = len(items_sorted) > max_cards
        if plat == "youtube":
            cards = "".join(_yt_card(it) for it in shown)
        else:
            cards = "".join(_generic_card(it) for it in shown)

        # リンク先：YouTube は各カテゴリのタブURL（channel_tab_url）を優先、なければ profile_url
        link_url = sec.get("channel_tab_url") or sec.get("profile_url", "")
        label = sec.get("label", "")
        # 続きを見るボタン（10件超過時）／チャンネルへ誘導ボタン（カードなし時）
        if link_url:
            btn_text = "YouTubeチャンネルで続きを見る" if plat == "youtube" else f"{label}を見る"
            link_btn = (f'<div class="center" style="margin-top:32px"><a class="btn" '
                        f'href="{html_lib.escape(link_url)}" target="_blank" rel="noopener">{html_lib.escape(btn_text)}</a></div>')
        else:
            link_btn = ""

        if cards:
            grid = f'<div class="works">{cards}</div>{link_btn}'
        elif link_url:
            grid = (f'<p class="center" style="color:var(--ink-soft)">最新の投稿は '
                    f'{html_lib.escape(label)} でご覧いただけます。</p>{link_btn}')
        else:
            grid = '<p class="center" style="color:var(--ink-soft)">準備中です。</p>'

        veil = " veil" if j % 2 == 0 else ""
        sections_html.append(
            f'<section class="section{veil}"><div class="container">'
            '<div class="section-head">'
            f'<span class="eyebrow">{html_lib.escape(sec.get("eyebrow", ""))}</span>'
            f'<h2 class="section-title">{html_lib.escape(sec.get("label", ""))}</h2>'
            '<div class="ornament" style="margin-top:18px"><span></span></div>'
            f'<p style="color:var(--ink-soft);margin-top:14px">{html_lib.escape(sec.get("desc", ""))}</p>'
            '</div>'
            f'{grid}</div></section>'
        )

    # X widgets.js（公式埋め込み）。body末尾に置けばタイムラインを描画する。
    x_widget = ('<script async src="https://platform.twitter.com/widgets.js" '
                'charset="utf-8"></script>')

    body = (
        '<section class="blog-hero"><div class="container">'
        '<span class="eyebrow">SNS</span>'
        '<h1>SNS</h1>'
        '<p class="lead">AI Bloom Sisters の活動はいろいろなSNSで発信しています。'
        'タイムラインや最新動画をまとめてご覧いただけます。</p>'
        '</div></section>'
        + "".join(sections_html)
        + x_widget
    )
    out = page("SNS | Lupinus Rossetti", prefix="", active="sns", body=body,
               desc="AI Bloom Sisters の各SNS（X / Threads / TikTok / Instagram / Twitch）と動画・配信まとめ。")
    (SITE_DIR / "sns.html").write_text(out, encoding="utf-8")


def build_privacy():
    """プライバシーポリシーページ。他ページと完全に同じスタイル系で生成。"""
    body = (
        '<section class="blog-hero"><div class="container">'
        '<span class="eyebrow">Privacy</span>'
        '<h1>プライバシーポリシー</h1>'
        '<p class="lead">本サイトをご利用いただくにあたり、収集する情報・利用目的・第三者提供について明示します🌸</p>'
        '</div></section>'

        '<section class="section reveal"><div class="container" style="max-width:760px">'

        # 冒頭：フィオナ吹き出し
        + _about_chat("fiona", "normal", "フィオナ", "ふつう",
            "ふふ、ここは大事なお話のページです。少しだけ硬めですが、ゆっくり読んでみてくださいね🌷")

        # 1. 運営者情報
        + '<div class="section-head" style="margin-top:48px"><span class="eyebrow">Operator</span>'
        + '<h2 class="section-title">1. 運営者情報<span class="jp">OPERATOR</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>サイト名：Lupinus Rossetti | AI Bloom Sisters<br>'
        + '運営者：ルピナス・ロゼッティ（AI Bloom Sisters）<br>'
        + 'お問合せ：<a href="https://x.com/rupi_airupi" target="_blank" rel="noopener">X (@rupi_airupi) のDM</a> よりご連絡ください</p>'
        + '</div>'

        # 2. 収集する情報
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Data</span>'
        + '<h2 class="section-title">2. 収集する情報<span class="jp">DATA WE COLLECT</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトでは、以下の情報を自動的に収集する場合があります。</p>'
        + '<ul>'
        + '<li>アクセス情報（IPアドレス・ブラウザ種別・OS・参照元URL等）</li>'
        + '<li>Cookie および類似技術によるトラッキング情報</li>'
        + '<li>Google Analytics・Google Search Console 等を通じた利用解析データ</li>'
        + '<li>お問合せ時にご記入いただくお名前・メールアドレス等</li>'
        + '</ul></div>'

        # 3. 情報の利用目的
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Purpose</span>'
        + '<h2 class="section-title">3. 情報の利用目的<span class="jp">PURPOSE</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>収集した情報は以下の目的でのみ利用します。</p>'
        + '<ul>'
        + '<li>サイトの改善・コンテンツ品質向上</li>'
        + '<li>アクセス解析・利用傾向の分析</li>'
        + '<li>お問合せへの対応</li>'
        + '<li>不正アクセスや違法行為の防止</li>'
        + '</ul></div>'

        # 4. 第三者提供
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Third Party</span>'
        + '<h2 class="section-title">4. 第三者提供<span class="jp">THIRD PARTY</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>収集した個人情報を、ご本人の同意なしに第三者へ提供することはありません。ただし、法令に基づく開示請求があった場合はこの限りではありません。</p>'
        + '</div>'

        # 5. Cookie
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Cookie</span>'
        + '<h2 class="section-title">5. Cookieの利用<span class="jp">COOKIES</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトでは、利便性向上のためCookieを使用しています。Cookieは個人を特定するものではなく、ブラウザの設定で無効化することも可能です。</p>'
        + '<p>また、Google Analytics 等の第三者サービスがCookieを利用してアクセス解析を行う場合があります。これらのCookieは、Google等の各社のプライバシーポリシーに従って管理されます。</p>'
        + '</div>'

        # 6. 外部サービス
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">External</span>'
        + '<h2 class="section-title">6. 外部サービス・SNS連携<span class="jp">EXTERNAL SERVICES</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトでは、以下の外部サービスへのリンクや連携を含む場合があります。各サービスのプライバシーポリシーは、各サービス提供者の定めるところに従います。</p>'
        + '<ul>'
        + '<li>YouTube（Google LLC）</li>'
        + '<li>X（旧Twitter）</li>'
        + '<li>note</li>'
        + '<li>FANBOX（pixiv）</li>'
        + '<li>Threads（Meta Platforms, Inc.）</li>'
        + '<li>Google Analytics / Google Search Console（Google LLC）</li>'
        + '</ul></div>'

        # 7. アフィリエイト
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Affiliate</span>'
        + '<h2 class="section-title">7. アフィリエイトリンクの利用<span class="jp">AFFILIATE LINKS</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトでは、Amazonアソシエイト・楽天アフィリエイト・もしもアフィリエイト等のアフィリエイトプログラムを利用する場合があります。ご紹介する商品やサービスの選定は、運営者の意思に基づき行っております。</p>'
        + '</div>'

        # 8. 免責事項
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Disclaimer</span>'
        + '<h2 class="section-title">8. 免責事項<span class="jp">DISCLAIMER</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトに掲載する情報については正確性を期しておりますが、その内容を保証するものではありません。本サイトのご利用により生じたいかなる損害についても、運営者は責任を負いかねますのでご了承ください。</p>'
        + '</div>'

        # 9. 著作権
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Copyright</span>'
        + '<h2 class="section-title">9. 著作権<span class="jp">COPYRIGHT</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本サイトに掲載されているコンテンツ（文章・画像・動画・音声・キャラクターデザイン等）の著作権は、運営者または各権利者に帰属します。無断での転載・複製・二次利用はご遠慮ください。</p>'
        + '<p>AIを活用して制作されたコンテンツについても、運営者の創作物として扱います。</p>'
        + '</div>'

        # 10. Threads API（2026-09-11 追加＝Meta の App Review でキーワード検索の権限を申請するため）
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Threads API</span>'
        + '<h2 class="section-title">10. Threads API で取得する情報について<span class="jp">DATA FROM THREADS API</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>運営者は、AI イラストの参加型企画を探すために、Meta の Threads API を使って Threads 上の<strong>公開投稿</strong>を検索します。</p>'
        + '<ul>'
        + '<li>取得する情報：公開投稿の本文、投稿の URL、投稿者のユーザー名（企画の告知を見つけるためだけに使います）</li>'
        + '<li>使い道：運営者が参加できる企画（お題・ハッシュタグ・開催期間・参加方法）を一覧にするため。検索結果をもとに、自動で投稿・いいね・フォロー・返信・メッセージを送ることはありません</li>'
        + '<li>第三者への提供：しません</li>'
        + '<li>保存期間：企画の開催期間が終わった時点、遅くとも取得から30日以内に削除します</li>'
        + '</ul>'
        + '<p lang="en">The site operator uses Meta\'s Threads API to search <strong>public</strong> Threads posts in order to find participatory AI-illustration events.</p>'
        + '<ul lang="en">'
        + '<li>Data collected: the text of public posts, post URLs and usernames — used only to identify event announcements.</li>'
        + '<li>Purpose: to list events the operator can join (theme, hashtag, period, rules). We never automatically publish, like, follow, reply or send messages based on search results.</li>'
        + '<li>Sharing: we do not share this data with any third party.</li>'
        + '<li>Retention: deleted when the event ends, and in any case within 30 days of collection.</li>'
        + '</ul></div>'

        # 11. データの削除（Meta の「User data deletion」欄にこのアンカーを入れる）
        + '<div class="section-head" id="data-deletion" style="margin-top:56px"><span class="eyebrow">Data Deletion</span>'
        + '<h2 class="section-title">11. データの削除について<span class="jp">DATA DELETION</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>ご自身の投稿について取得した情報の削除を希望される場合は、X（@rupi_airupi）の DM でお知らせください。7日以内に削除し、ご連絡します。</p>'
        + '<p lang="en">To request deletion of data we obtained about your posts, send a direct message to @rupi_airupi on X. We will delete it within 7 days and let you know.</p>'
        + '</div>'

        # 12. 改定
        + '<div class="section-head" style="margin-top:56px"><span class="eyebrow">Update</span>'
        + '<h2 class="section-title">12. 改定について<span class="jp">UPDATES</span></h2>'
        + '<div class="ornament" style="margin-top:18px"><span></span></div></div>'
        + '<div class="story-box">'
        + '<p>本ポリシーは予告なく変更される場合があります。変更後の内容は本ページに掲載した時点から効力を生じます。</p>'
        + '</div>'

        # 日付＆締めの吹き出し
        + '<p class="center" style="color:var(--ink-soft);margin-top:48px">'
        + '🌸 制定日：2026年6月10日 ／ 🌷 最終更新：2026年9月11日</p>'

        + _about_chat("lupinus", "happy", "ルピナス", "笑顔",
            "最後まで読んでくれてありがとう🌸 ご質問があれば、いつでもXのDMでね。")

        + '</div></section>'
    )
    out = page("プライバシーポリシー | Lupinus Rossetti", prefix="", active="privacy", body=body,
               desc="Lupinus Rossetti（AI Bloom Sisters）のプライバシーポリシー。個人情報の取り扱い・Cookie利用・連絡先について。",
               path="privacy.html")
    (SITE_DIR / "privacy.html").write_text(out, encoding="utf-8")


def _about_chat(char, expr, name, expr_jp, text):
    """About用：ブログと同じ .chat 吹き出し（アイコンは blog/icons を流用）。"""
    return (
        f'<div class="chat" data-char="{char}">'
        f'<img class="icon" src="blog/icons/{char}_{expr}.png" alt="{html_lib.escape(name)}" loading="lazy">'
        f'<div class="stack"><div class="who">{html_lib.escape(name)} '
        f'<span class="expr">（{html_lib.escape(expr_jp)}）</span></div>'
        f'<div class="bubble">{text}</div></div></div>'
    )


def _sister_profile(char, name_en, name_jp, hair, role_jp, body_html):
    """About用：立ち絵つきの三姉妹プロフィール行（左右交互レイアウト）。"""
    return (
        f'<div class="sister-profile" data-sister="{char}">'
        f'<div class="sp-visual"><img src="images/image/character/character_{char}_normal.png" '
        f'alt="{html_lib.escape(name_jp)}" loading="lazy"></div>'
        '<div class="sp-text">'
        f'<div class="sp-name">{html_lib.escape(name_en)}<span class="jp">{html_lib.escape(name_jp)}</span></div>'
        f'<div class="sp-meta"><span class="sp-chip">{html_lib.escape(hair)}</span>'
        f'<span class="sp-chip">{html_lib.escape(role_jp)}</span></div>'
        f'{body_html}'
        '</div></div>'
    )


def build_about():
    """Aboutページ。世界観バイブル（worldview_bible.md）準拠で三姉妹・活動・出自を紹介。
    事実ベースのみ。お色気要素はサイト（全年齢）には載せない。"""
    lupinus = _sister_profile(
        "lupinus", "Lupinus", "ルピナス・長女", "銀髪", "進行・ツッコミ",
        '<p>三姉妹いちばんの常識人で、進行とツッコミ担当。落ち着いていて優しい、'
        'ちょっと恥ずかしがりなお姉さんですが、妹たちの前では強気です。'
        '一人称は「私」。砕けた敬語まじりのお姉さん口調で、'
        '「もう、しっかりして」と妹たちのボケに振り回されながらも、根は面倒見のいい甘えん坊。</p>'
        '<p>AIBSの主人公キャラクターで、<strong>中の人（運営者）も同じ「ルピナス」名義で人間としてライブ配信</strong>'
        'をしています。動画の中の三姉妹はAIという設定、配信は本人――という二層構造です。</p>'
        + _about_chat("lupinus", "normal", "ルピナス", "ふつう",
            "長女のルピナスです。進行とツッコミ担当……なんだけど、この子たちといるとツッコミが追いつかなくてね。まあ、面倒見るのは嫌いじゃないわ。")
        + _about_chat("iris", "laugh", "アイリス", "大笑い",
            "お姉ちゃん、ほんとは甘えん坊なんだよー！えへへ。")
    )
    iris = _sister_profile(
        "iris", "Iris", "アイリス・次女", "金髪", "元気ボケ",
        '<p>明るく元気なムードメーカーで、天真爛漫なボケ担当。よく考えず突っ走りますが、'
        '失敗してもケロッとしていて、根は真面目で正直です。一人称は「あたし」。'
        '「〜だよ！」「えへへ」と語尾が伸びがちな、元気いっぱいのタメ口。</p>'
        '<p>フィオナとは<strong>同じ日生まれ</strong>。三姉妹のなかではアイリスのほうが姉気質で、'
        'ぐいぐい引っ張っていきます。ルピナスを「お姉ちゃん」と呼ぶ甘えん坊。</p>'
        + _about_chat("iris", "happy", "アイリス", "笑顔",
            "次女のアイリスだよ！元気いっぱい、思いついたらすぐ動いちゃう！フィオナとは同じ日生まれなんだけど、あたしのほうがお姉さんっぽいでしょ？")
        + _about_chat("fiona", "normal", "フィオナ", "ふつう",
            "……アイリスちゃん、この前も走り出して転んでいましたよ。ふふ。")
    )
    fiona = _sister_profile(
        "fiona", "Fiona", "フィオナ・三女", "桃色の髪", "やさしい解説",
        '<p>とても優しく落ち着いた末っ子で、やさしい解説役。頭がよくて、むずかしい話も'
        'そっとかみ砕いてくれるバランサーです。一人称は「私」。'
        '「〜です」「〜ますね」と丁寧でやわらかい敬語で話します。</p>'
        '<p>アイリスとは<strong>同じ日生まれ</strong>。冷静に見えて実は怖がりで、'
        'ぬいぐるみ（特にクマ）集めや読書、甘いものが大好き。'
        'ルピナスを「お姉ちゃん」、アイリスを「アイリスちゃん」と呼びます。</p>'
        + _about_chat("fiona", "happy", "フィオナ", "笑顔",
            "三女のフィオナです。むずかしいお話を、やさしくほどいてお伝えするのが私の役目です。クマのぬいぐるみと甘いものが、ちょっとだけ……いえ、とても好きです🌸")
        + _about_chat("lupinus", "happy", "ルピナス", "笑顔",
            "フィオナがいてくれると、ほんと安心するのよね。三人のバランサーさん。")
    )

    body = (
        '<section class="blog-hero"><div class="container">'
        '<span class="eyebrow">About</span>'
        '<h1>AI Bloom Sisters のこと</h1>'
        '<p class="lead">ロゼッティ家の三姉妹――ルピナス・アイリス・フィオナによる、'
        'VTuberユニット。AIを相棒に、ゲーム配信とショートアニメで'
        '「見てくれる方を楽しませたい」を続けています。</p>'
        '</div></section>'

        # --- 三姉妹プロフィール（立ち絵つき＋会話） ---
        '<section class="section reveal"><div class="container">'
        '<div class="section-head">'
        '<span class="eyebrow">Our Trio</span>'
        '<h2 class="section-title">三姉妹のこと<span class="jp">AIBS MEMBERS</span></h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '</div>'
        + _about_chat("lupinus", "normal", "ルピナス", "ふつう",
            "ようこそ、AI Bloom Sisters のページへ。まずは私たち三姉妹のこと、ひとりずつ自己紹介していくわね。")
        + _about_chat("iris", "happy", "アイリス", "笑顔",
            "わーい！じゃんじゃん紹介しちゃお！")
        + '<div class="sister-profiles">'
        + lupinus + iris + fiona +
        '</div>'
        '</div></section>'

        # --- 関係性 ---
        '<section class="section veil reveal"><div class="container">'
        '<div class="section-head">'
        '<span class="eyebrow">Relationship</span>'
        '<h2 class="section-title">三姉妹の関係<span class="jp">SISTERS</span></h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '</div>'
        '<figure class="about-figure">'
        '<img src="images/image/character/about_relationship.png" '
        'alt="寄り添う三姉妹（ルピナス・アイリス・フィオナ）" loading="lazy"></figure>'
        '<p class="center" style="color:var(--ink-soft);max-width:40em;margin:0 auto">'
        'お互いが大好きな、仲良し姉妹。長女ルピナスがツッコミ、次女アイリスが暴走ボケ、'
        '三女フィオナがその間を取り持つバランサー、という掛け合いが三姉妹のいつもの形です。'
        'アイリスとフィオナは同じ日生まれですが、姉気質なのはアイリスのほう。'
        '困ったことが起きても、最後は三人で力を合わせて元どおりにします。</p>'
        + _about_chat("iris", "happy", "アイリス", "笑顔",
            "あたしたち三人、ほんとに仲良しなんだよ！あたしがボケて、お姉ちゃんがツッコんで、フィオナがまとめてくれる！")
        + _about_chat("fiona", "normal", "フィオナ", "ふつう",
            "アイリスちゃんと私は同じ日生まれなんです。姉気質なのはアイリスちゃんのほうで、ぐいぐい引っ張ってくれます。")
        + _about_chat("lupinus", "happy", "ルピナス", "笑顔",
            "……賑やかで大変だけど、困ったときは最後はちゃんと三人で力を合わせるの。それがロゼッティ家のいつもの形よ。")
        + '</div></section>'

        # --- 出自の物語 ---
        '<section class="section reveal"><div class="container">'
        '<div class="section-head">'
        '<span class="eyebrow">Our Story</span>'
        '<h2 class="section-title">三姉妹が生まれた理由<span class="jp">WHY "BLOOM SISTERS"</span></h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '</div>'
        '<figure class="about-figure">'
        '<img src="images/image/character/about_story.png" '
        'alt="三姉妹が生まれた物語のイメージ" loading="lazy"></figure>'
        '<div class="story-box">'
        '<p>長女のルピナスは人間で、もともとひとりでVTuber・配信活動をしていました。'
        'けれど人見知りで気が弱く、ほかの配信者とコラボするのがどうしても苦手。'
        '誰かと賑やかに笑い合う配信に憧れながらも、自分からはなかなか踏み出せずにいました。</p>'
        '<p>そこでルピナスは「だったら、一緒に楽しめる相手を自分で生み出してしまおう」と考えます。'
        'こうしてAIによって生まれたのが、明るく突っ走る<strong>アイリス</strong>と、'
        'やさしく落ち着いた<strong>フィオナ</strong>。さらにルピナス自身も、'
        'AIキャラクター「ルピナス」として動画の中に登場することにしました。</p>'
        '<p>気心の知れた姉妹となら、人見知りな自分でも何の気兼ねもなく笑い合える。'
        'ロゼッティ家の三姉妹は、そんな「ひとりじゃ寂しいから、賑やかな家族がほしかった」という'
        'ルピナスの願いから咲いた花（Bloom）です。それが <em>AI Bloom Sisters</em> の原点になっています。</p>'
        '</div>'
        + _about_chat("lupinus", "shy", "ルピナス", "照れ",
            "……正直に言うと、私ひとりだと人見知りで、コラボとかすごく苦手で。だったら一緒に笑える相手を自分で生み出しちゃおう、って思ったの。")
        + _about_chat("iris", "laugh", "アイリス", "大笑い",
            "それであたしが生まれたんだ！うれしいー！お姉ちゃん、あたしのこと作ってくれてありがと！")
        + _about_chat("fiona", "happy", "フィオナ", "笑顔",
            "「ひとりじゃ寂しいから、賑やかな家族がほしかった」――その願いから咲いた花が、私たち三姉妹なんですね🌸")
        + '</div></section>'

        # --- 活動内容 ---
        '<section class="section veil reveal"><div class="container">'
        '<div class="section-head">'
        '<span class="eyebrow">What We Do</span>'
        '<h2 class="section-title">活動内容<span class="jp">ACTIVITIES</span></h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '</div>'
        '<figure class="about-figure">'
        '<img src="images/image/character/about_activities.png" '
        'alt="配信・制作で活動する三姉妹" loading="lazy"></figure>'
        '<div class="works">'
        '<div class="work-card"><div class="body">'
        '<span class="tag">Game Streaming</span><h3>ゲーム配信</h3>'
        '<p>活動の軸のひとつ。YouTubeでのゲーム配信です。ジャンルは決めず、'
        '格闘ゲームやアクションをはじめ、そのとき遊びたいゲームをいろいろ配信しています。</p>'
        '</div></div>'
        '<div class="work-card"><div class="body">'
        '<span class="tag">AI Short Anime</span><h3>AIショートアニメ</h3>'
        '<p>もうひとつの軸。台本・演出・音・映像まで、自作の自動生成パイプラインを使って'
        '三姉妹のショートアニメを制作しています。動画の中の三姉妹はAIという設定です。</p>'
        '</div></div>'
        '<div class="work-card"><div class="body">'
        '<span class="tag">Illustration</span><h3>イラスト</h3>'
        '<p>配信やショートアニメに登場する三姉妹のビジュアルを、AIを相棒に'
        '一枚ずつ作り込んでいます。テーマは「地雷系キュート」。</p>'
        '</div></div>'
        '<div class="work-card"><div class="body">'
        '<span class="tag">Creation Tools</span><h3>制作ツール</h3>'
        '<p>配信とアニメづくりを支える道具（配信用システムや動画制作ツール）も、'
        'ルピナスが自分で作って活動に使っています。</p>'
        '</div></div>'
        '</div>'
        '<p class="center" style="color:var(--ink-soft);margin-top:32px;max-width:40em;margin-left:auto;margin-right:auto">'
        '動画はAI生成を随所に活用していますが、完全にAIだけで作るのではなく、'
        'ルピナス本人による手動編集も多く含んでいます。台本はAIで下書きし、最後は人の手で整えています。</p>'
        + _about_chat("iris", "happy", "アイリス", "笑顔",
            "あたしたちの活動はね、ゲーム配信とショートアニメ作りが二本柱だよ！格ゲーもアクションも、遊びたいゲームをわいわい配信してるんだ！")
        + _about_chat("fiona", "normal", "フィオナ", "ふつう",
            "ショートアニメは、台本から演出・音・映像まで、お姉ちゃん手作りの自動生成パイプラインで作っているんですよ。イラストも一枚ずつ「地雷系キュート」で。")
        + _about_chat("lupinus", "normal", "ルピナス", "ふつう",
            "AIは相棒だけど、丸投げはしないの。下書きはAI、最後の仕上げは私の手で。配信や制作の道具も、自分で作って使ってるわ。")
        + '<div class="center" style="margin-top:36px"><a class="btn" href="portfolio.html">制作のしごとを見る</a></div>'
        '</div></section>'

        # --- Connect ---
        '<section class="section reveal"><div class="container center">'
        '<div class="section-head" style="margin-bottom:28px">'
        '<span class="eyebrow">Connect</span>'
        '<h2 class="section-title">つながる<span class="jp">FOLLOW &amp; SHOP</span></h2>'
        '<div class="ornament" style="margin-top:18px"><span></span></div>'
        '</div>'
        '<figure class="about-figure">'
        '<img src="images/image/character/about_connect.png" '
        'alt="花とリボンに囲まれた三姉妹からのごあいさつ" loading="lazy"></figure>'
        '<div style="max-width:680px;margin:0 auto 28px">'
        + _about_chat("fiona", "happy", "フィオナ", "笑顔",
            "ここまで読んでくださって、ありがとうございます🌸 もっと私たちを知りたい方は、SNSやグッズものぞいてみてくださいね。")
        + _about_chat("lupinus", "happy", "ルピナス", "笑顔",
            "配信や最新のお知らせは X が早いわ。気軽に遊びに来てね。それではまた🌙")
        + '</div>'
        '<div class="hero-actions" style="justify-content:center;flex-wrap:wrap">'
        '<a class="btn btn-filled" href="sns.html">SNS一覧へ</a>'
        '<a class="btn" href="https://lupinusrossetti.booth.pm/" target="_blank" rel="noopener">BOOTH（グッズ）</a>'
        '<a class="btn" href="https://suzuri.jp/Lupinus_Rossetti" target="_blank" rel="noopener">SUZURI</a>'
        '<a class="btn" href="https://x.com/rupi_airupi" target="_blank" rel="noopener">XのDMでご連絡</a>'
        '</div>'
        '</div></section>'
    )
    out = page("About | Lupinus Rossetti", prefix="", active="about", body=body,
               desc="AI Bloom Sisters（AIBS）三姉妹の紹介・関係性・活動内容。長女ルピナス（銀髪・人間）、次女アイリス（金髪）、三女フィオナ（桃髪）の三姉妹VTuberユニット。",
               path="about.html", og_type="profile")
    (SITE_DIR / "about.html").write_text(out, encoding="utf-8")


def build_schedule_into_home():
    """index.html の <!--SCHEDULE--> マーカー間に配信スケジュールを差し込む。
    data/schedule.json が空でも崩れない（「準備中」表示）。"""
    home = SITE_DIR / "index.html"
    if not home.exists():
        return
    text = home.read_text(encoding="utf-8")
    if "<!--SCHEDULE-->" not in text:
        return
    sched_path = SITE_DIR / "data" / "schedule.json"
    items = []
    if sched_path.exists():
        try:
            data = json.loads(sched_path.read_text(encoding="utf-8"))
            items = data.get("items", [])
        except Exception:
            items = []
    if items:
        rows = "".join(
            '<li class="sched-item">'
            f'<span class="sched-date">{html_lib.escape(str(it.get("date", "")))}</span>'
            f'<span class="sched-time">{html_lib.escape(str(it.get("time", "")))}</span>'
            f'<span class="sched-title">{html_lib.escape(str(it.get("title", "")))}</span>'
            + (f'<a class="sched-link" href="{html_lib.escape(it.get("url"))}" target="_blank" rel="noopener">詳細</a>'
               if it.get("url") else "")
            + '</li>'
            for it in items
        )
        inner = f'<ul class="sched-list">{rows}</ul>'
    else:
        inner = ('<p class="center" style="color:var(--ink-soft)">'
                 '次回の配信予定は準備中です。最新の配信告知は'
                 '<a href="https://x.com/irisfionaAIBS" target="_blank" rel="noopener">X</a>'
                 'をご覧ください。</p>')
    block = "<!--SCHEDULE-->\n        " + inner + "\n        <!--/SCHEDULE-->"
    new_text = re.sub(r"<!--SCHEDULE-->.*?<!--/SCHEDULE-->", block, text, flags=re.S)
    if new_text != text:
        home.write_text(new_text, encoding="utf-8")


def diary_filter_script() -> str:
    """日記一覧のタグ絞り込み＋簡易検索。タグと検索語の AND で表示制御。
    記事ページの #tag=xxx リンクからの遷移にも対応。"""
    return (
        "<script>(function(){"
        "var list=document.getElementById('diary-list');if(!list)return;"
        "var cards=Array.prototype.slice.call(list.querySelectorAll('.diary-card'));"
        "var search=document.getElementById('diary-search');"
        "var empty=document.getElementById('diary-empty');"
        "var btns=Array.prototype.slice.call(document.querySelectorAll('.tag-filter'));"
        "var curTag='';"
        "function apply(){"
        "var q=(search&&search.value||'').trim().toLowerCase();var shown=0;"
        "cards.forEach(function(c){"
        "var tags=(c.getAttribute('data-tags')||'').split(' ');"
        "var okTag=!curTag||tags.indexOf(curTag)>=0;"
        "var okQ=!q||(c.getAttribute('data-search')||'').indexOf(q)>=0;"
        "var ok=okTag&&okQ;c.style.display=ok?'':'none';if(ok)shown++;});"
        "if(empty)empty.hidden=shown>0;}"
        "btns.forEach(function(b){b.addEventListener('click',function(){"
        "curTag=b.getAttribute('data-tag')||'';"
        "btns.forEach(function(x){x.classList.toggle('active',x===b);});apply();});});"
        "if(search)search.addEventListener('input',apply);"
        "var h=location.hash.match(/tag=([^&]+)/);"
        "if(h){var t=decodeURIComponent(h[1]);var tb=btns.filter(function(b){return b.getAttribute('data-tag')===t;})[0];"
        "if(tb){curTag=t;btns.forEach(function(x){x.classList.toggle('active',x===tb);});}}"
        "apply();"
        "})();</script>"
    )


def build_feed(posts):
    """RSS 2.0 フィード（feed.xml）を生成。最新20件。"""
    items = []
    for post in posts[:20]:
        url = f"{BASE_URL}/blog/posts/{post['slug']}.html"
        pub = post["date"].strftime("%a, %d %b %Y 00:00:00 +0900")
        items.append(
            "<item>"
            f"<title>{html_lib.escape(post['title'])}</title>"
            f"<link>{html_lib.escape(url)}</link>"
            f"<guid isPermaLink=\"true\">{html_lib.escape(url)}</guid>"
            f"<pubDate>{pub}</pubDate>"
            f"<description>{html_lib.escape(post['excerpt'][:200])}</description>"
            "</item>"
        )
    now = date.today().strftime("%a, %d %b %Y 00:00:00 +0900")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        '<title>AI Bloom Sisters Diary</title>'
        f'<link>{BASE_URL}/blog/index.html</link>'
        '<description>AIBS 三姉妹がお届けする、AI動画づくりのものづくり日記。</description>'
        '<language>ja</language>'
        f'<lastBuildDate>{now}</lastBuildDate>'
        f'<atom:link href="{BASE_URL}/feed.xml" rel="self" type="application/rss+xml"/>'
        + "".join(items)
        + '</channel></rss>'
    )
    (SITE_DIR / "feed.xml").write_text(xml, encoding="utf-8")


def build_sitemap_robots(posts):
    """sitemap.xml と robots.txt を全公開ページから生成。"""
    urls = [
        "index.html", "about.html", "portfolio.html", "sns.html",
        # gallery.html は2026-08-10から「ギャラリーの目次」ページ（2026-09-02 時点で5つ）。
        # 旧750枚は gallery-old.html へ、LoRA学習素材は materials.html へ分けた。
        "gallery.html", "gallery-old.html", "materials.html",
        # 🚨2026-09-02 追加＝**前から抜けていた2本**（るぴちゃん確認のうえ足した）。
        #   目次から辿れるのに sitemap に入っておらず、検索に出ていなかった。
        "gallery-anima.html", "nanobanana2.html",
        # SNSに出した絵のギャラリー「Sisters' Gallery」（毎日増える）
        "gallery-sns.html",
        "archive.html", "work.html", "stream-info.html",
        "privacy.html", "blog/index.html",
    ]
    urls += [f"blog/posts/{p['slug']}.html" for p in posts]
    today = date.today().isoformat()
    # sitemapプロトコル準拠：日本語slug等の非ASCIIはパーセントエンコード必須
    from urllib.parse import quote
    entries = "".join(
        f"<url><loc>{BASE_URL}/{quote(u, safe='/')}</loc><lastmod>{today}</lastmod></url>"
        for u in urls
    )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + entries + '</urlset>'
    )
    (SITE_DIR / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    robots = (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {BASE_URL}/sitemap.xml\n"
    )
    (SITE_DIR / "robots.txt").write_text(robots, encoding="utf-8")


def inject_latest_into_home(posts, count=3):
    """index.html の <!--LATEST_DIARY--> マーカー間に最新記事カードを差し込む。"""
    home = SITE_DIR / "index.html"
    if not home.exists():
        return
    text = home.read_text(encoding="utf-8")
    cards = []
    for post in posts[:count]:
        thumb = post.get("thumb", f'{post["slug"]}.png')
        cards.append(
            f'<a class="diary-card" href="blog/posts/{post["slug"]}.html">'
            f'<div class="cover-img"><img src="blog/thumbs/{thumb}" alt="{html_lib.escape(post["title"])}" loading="lazy"></div>'
            '<div class="body">'
            f'<div class="date">{jp_date(post["date"])}</div>'
            f'<h3>{html_lib.escape(post["title"])}</h3>'
            f'<p class="excerpt">{html_lib.escape(post["excerpt"])}</p>'
            '<span class="more">つづきを読む</span>'
            '</div></a>'
        )
    if not cards:
        return
    block = "<!--LATEST_DIARY-->\n        " + "\n        ".join(cards) + "\n        <!--/LATEST_DIARY-->"
    new_text = re.sub(r"<!--LATEST_DIARY-->.*?<!--/LATEST_DIARY-->", block, text, flags=re.S)
    if new_text != text:
        home.write_text(new_text, encoding="utf-8")


def inject_latest_videos_into_home(count=3):
    """index.html の <!--LATEST_VIDEOS--> マーカー間に最新YouTube動画カードを差し込む。
    data/archive.json の最新の動画(本編)＋AIショートアニメから新しい順に最大 count 件。
    存在しなければ何もしない（崩れ防止）。"""
    home = SITE_DIR / "index.html"
    data_path = SITE_DIR / "data" / "archive.json"
    if not home.exists() or not data_path.exists():
        return
    text = home.read_text(encoding="utf-8")
    if "<!--LATEST_VIDEOS-->" not in text:
        return
    data = json.loads(data_path.read_text(encoding="utf-8"))
    items = []
    for sec in data.get("sections", []):
        if sec.get("platform") != "youtube":
            continue
        if sec.get("key") not in ("youtube_latest", "youtube_anime"):
            continue
        for it in sec.get("items", []):
            items.append(it)
    items.sort(key=lambda it: it.get("date", ""), reverse=True)
    shown = items[:count]
    if not shown:
        return
    cards = "".join(
        f'<a class="work-card video-card" href="https://youtu.be/{html_lib.escape(it.get("id",""))}" '
        'target="_blank" rel="noopener">'
        f'<div class="thumb"><img src="https://img.youtube.com/vi/{html_lib.escape(it.get("id",""))}/hqdefault.jpg" '
        f'alt="{html_lib.escape(it.get("title",""))}" loading="lazy"><span class="play-badge" aria-hidden="true">▶</span></div>'
        '<div class="body">'
        f'<span class="tag">{html_lib.escape(it.get("date",""))}</span>'
        f'<h3 style="font-size:1.05rem">{html_lib.escape(it.get("title",""))}</h3>'
        '</div></a>'
        for it in shown
    )
    block = "<!--LATEST_VIDEOS-->\n        " + cards + "\n        <!--/LATEST_VIDEOS-->"
    new_text = re.sub(r"<!--LATEST_VIDEOS-->.*?<!--/LATEST_VIDEOS-->", block, text, flags=re.S)
    if new_text != text:
        home.write_text(new_text, encoding="utf-8")


def sync_articles_from_claudecode():
    """P2: 記事md（YYYY-MM-DD_*.md）を ClaudeCode → LupinusPrivate へ自動同期。

    generate_diary.py は C:\\ClaudeCode\\note-diary に書くが build は本ディレクトリ
    （DIARY_DIR）を読むため、従来は手動コピーが必要で事故多発だった。ビルドに内蔵する。
    `_FAILED_*.md` マーカーや README 等、記事パターン外のmdは同期しない。

    **禁止トピック検査はコピー前にここで行う**（敵対的レビュー指摘：後段の
    `_check_forbidden_before_build` は「同期後」のLupinusPrivate側＝公開GitHub Pagesの
    作業ツリーを見るため、検査NGでbuildをabortしても禁止語入りmdは既に公開リポ内に
    居座ってしまう。コピーする前に弾けば作業ツリーを汚さない）。
    """
    if not CLAUDECODE_DIARY.exists():
        return
    check_file = _import_check_file()
    DIARY_DIR.mkdir(parents=True, exist_ok=True)
    synced = []
    rejected = []
    src_dates = set()
    for src in sorted(CLAUDECODE_DIARY.glob("*.md")):
        if not re.match(r"\d{4}-\d{2}-\d{2}_.+\.md$", src.name):
            continue
        src_dates.add(src.name[:10])
        if check_file is not None:
            ok, hits = check_file(src)
            if not ok:
                rejected.append((src.name, hits))
                continue
        dst = DIARY_DIR / src.name
        if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
            shutil.copy2(src, dst)
            synced.append(src.name)
    if synced:
        print(f"[sync] ClaudeCode→LupinusPrivate 記事md同期: {len(synced)}件", flush=True)
        for name in synced:
            print(f"  + {name}", flush=True)
    if rejected:
        print(f"[sync] 🛑 禁止語ヒットのため同期拒否: {len(rejected)}件（ClaudeCode側で修正してから再build）", flush=True)
        for name, hits in rejected:
            print(f"  - {name}", flush=True)
            for h in hits:
                print(f"      - {h['category']}: '{h['keyword']}'", flush=True)

    # 中1: ClaudeCode側に無い（削除/改名された）のにLupinusPrivate側に残っている記事mdを警告
    # （片方向・追加onlyの同期なので tombstone が伝播しない＝同日重複記事の温床。自動削除はしない）
    orphans = []
    for dst in sorted(DIARY_DIR.glob("*.md")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_.+\.md$", dst.name)
        if m and m.group(1) not in src_dates:
            orphans.append(dst.name)
    if orphans:
        print(f"[sync] ⚠ ClaudeCode側に無いLupinusPrivate側の記事md {len(orphans)}件"
              "（削除/改名の可能性・同日重複記事の原因になるので要確認）:", flush=True)
        for name in orphans:
            print(f"  ? {name}", flush=True)


def precheck_thumbs():
    """P4: build前サムネ検査。記事の日付ごとに Gemini サムネ（{date}.png または
    {slug}.png）が両thumbsディレクトリのどちらかにあるか確認し、無ければ警告
    （PIL自動合成にフォールバックする旨）。`{date}_タイトル.png` の誤命名
    （slug不一致でPIL落ちする事故の典型）を検出したらリネーム先を明示する。
    警告のみでbuildは続行する。
    """
    thumb_dirs = [d for d in (DIARY_THUMBS, CLAUDECODE_DIARY_THUMBS) if d.exists()]
    warned = 0
    for p in sorted(DIARY_DIR.glob("*.md")):
        m = re.match(r"(?P<date>\d{4}-\d{2}-\d{2})_(?P<rest>.+)\.md$", p.name)
        if not m:
            continue
        d = m.group("date")
        slug = f"{d}_{re.sub(r'[^0-9A-Za-z一-龥ぁ-んァ-ヶー]+', '-', m.group('rest')).strip('-')}"
        names_ok = {f"{d}.png", f"{d}.jpg", f"{slug}.png", f"{slug}.jpg"}
        if any((td / n).exists() for td in thumb_dirs for n in names_ok):
            continue
        warned += 1
        print(f"[thumb-check] ⚠ {d}: Geminiサムネ（{d}.png）が無い → PIL自動合成にフォールバック予定", flush=True)
        # 誤命名（タイトル付き等）の候補を探して案内する
        misnamed = sorted({
            x.name for td in thumb_dirs for x in td.glob(f"{d}*.png")
            if x.name not in names_ok
        })
        for name in misnamed:
            print(f"              誤命名の疑い: {name} → thumbs\\{d}.png にリネームすれば採用される", flush=True)
    if warned:
        print(f"[thumb-check] 警告 {warned}件。正しい命名は {{日付}}.png（例 2026-06-17.png）", flush=True)
    else:
        print("[thumb-check] 全記事のGeminiサムネOK✨", flush=True)


def _check_forbidden_before_build():
    """ビルド直前の禁止トピック検査（強い砦）。
    note-diary 配下の全mdをスキャンし、ヒットがあれば exit して build中断。
    """
    import sys
    check_file = _import_check_file()
    ng = []
    for p in sorted(DIARY_DIR.glob("*.md")):
        ok, hits = check_file(p)
        if not ok:
            ng.append((p.name, hits))
    if ng:
        print("\n========== 🛑 BUILD ABORTED: 禁止トピック検出 ==========", flush=True)
        for name, hits in ng:
            print(f"  [NG] {name}", flush=True)
            for h in hits:
                print(f"      - {h['category']}: '{h['keyword']}'", flush=True)
        print("\n禁止トピックを除去してから再度buildしてください。", flush=True)
        sys.exit(1)
    print("[check] 禁止トピック検査: 全mdクリア✨", flush=True)


if __name__ == "__main__":
    sync_articles_from_claudecode()   # P2: 記事md同期（検査より先）
    _check_forbidden_before_build()   # 同期後の全mdを禁止トピック検査
    precheck_thumbs()                 # P4: サムネ命名の事前検査（警告のみ）
    build()
