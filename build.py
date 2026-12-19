#!/usr/bin/env python3
"""Minimalist Chinese static blog generator for Mingkun Lei.

Zero Node/npm, zero heavy themes, zero stale build artifacts:
- Supports standard Markdown posts (posts/<slug>/index.md) with math protection,
  footnotes -> References, auto <figure>/<figcaption>, Pygments highlighting,
  Chinese reading time, and `<!-- include: widget.html -->` for inline SVG/JS
  model architecture showcases.
- Supports standalone wide interactive HTML posts (posts/<slug>/index.html) with
  per-post article_css / article_js bundles (kimi-k3-roofline style).
- Emits legacy /zh/ redirect stubs so existing links never 404.

Usage:
  python3 build.py               # clean production build into dist/
  python3 build.py --drafts      # include draft: true posts
  python3 build.py --serve       # build + live-rebuilding local server on :8000
"""

from __future__ import annotations

import argparse
import html
import http.server
import os
import re
import shutil
import socketserver
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound

ROOT = Path(__file__).resolve().parent
POSTS_DIR = ROOT / "posts"
TEMPLATES_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
DIST_DIR = ROOT / "dist"

FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)
FENCE_RE = re.compile(r"(^|\n)([ \t]*)(`{3,}|~{3,})([^\n]*)\n(.*?)\n\2\3[ \t]*(?=\n|$)", re.S)
INLINE_CODE_RE = re.compile(r"(`+)([^`\n]+?)\1")
INCLUDE_RE = re.compile(r"^[ \t]*<!--\s*include:\s*([^\s>]+)\s*-->[ \t]*$", re.M)
FN_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:[ \t]*(.*(?:\n(?:[ \t]+.*|\s*(?=\n[ \t]+)))*)", re.M)
FN_REF_RE = re.compile(r"\[\^([^\]]+)\]")
BLOCK_MATH_DOLLAR_RE = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.S)
BLOCK_MATH_BRACKET_RE = re.compile(r"(?<!\\)\\\[(.+?)(?<!\\)\\\]", re.S)
LATEX_ENV_RE = re.compile(
    r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|alignat\*?)\}(.+?)\\end\{\1\}",
    re.S,
)
INLINE_MATH_PAREN_RE = re.compile(r"(?<!\\)\\\((.+?)(?<!\\)\\\)", re.S)
INLINE_MATH_DOLLAR_RE = re.compile(r"(?<!\\|\$)\$(?!\s)(?:\\.|[^$\\\n])+?(?<!\s)\$(?!\$)")
HEADING_RE = re.compile(r"<h([23])>(.*?)</h\1>", re.S)
STANDALONE_IMG_RE = re.compile(r"<p>(<img\s+[^>]*>)</p>")
TABLE_RE = re.compile(r"(<table>.*?</table>)", re.S)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z0-9_]+")
TAG_STRIP_RE = re.compile(r"<[^>]+>")


@dataclass
class Post:
    slug: str
    title: str
    date: str
    updated: str | None
    summary: str
    tags: list[str]
    reading_minutes: int
    word_count: int
    body_html: str
    toc: list[dict[str, Any]]
    url: str
    is_html_post: bool = False
    featured: bool = False
    badge: str | None = None
    card_style: str = "box"  # "featured" (bold border+shadow) | "box" (thin border) | "plain" (open timeline row)
    draft: bool = False
    bibtex: str | None = None
    errata: list[dict[str, str]] = field(default_factory=list)
    article_css: list[str] = field(default_factory=list)
    article_js: list[str] = field(default_factory=list)
    has_math: bool = False
    math_engine: str = "katex"  # "katex" (self-hosted, default) | "mathjax" (auto eq numbering + \eqref)
    math_macros: dict[str, str] = field(default_factory=dict)
    assisted_by: str | None = None
    sidenotes: list[dict[str, Any]] = field(default_factory=list)
    cover: str | None = None
    src_dir: Path | None = None


def split_front_matter(text: str, src: Path) -> tuple[dict[str, Any], str]:
    m = FRONT_MATTER_RE.match(text)
    if not m:
        raise ValueError(f"{src}: missing YAML front matter (--- ... ---)")
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError(f"{src}: front matter must be a YAML mapping")
    return meta, text[m.end() :]


def slugify_heading(text: str, used: dict[str, int]) -> str:
    plain = html.unescape(TAG_STRIP_RE.sub("", text)).strip().lower()
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\s-]+", "", plain)
    slug = re.sub(r"[\s_]+", "-", cleaned).strip("-") or "section"
    n = used.get(slug, 0)
    used[slug] = n + 1
    return slug if n == 0 else f"{slug}-{n + 1}"


def format_date_cn(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return f"{dt.year}年{dt.month}月{dt.day}日"
    except ValueError:
        return date_str


def format_date_en(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return dt.strftime("%B %-d, %Y")
    except ValueError:
        return date_str


def is_recent_post(date_str: str, days: int = 30) -> bool:
    try:
        post_day = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
        delta = (datetime.now().date() - post_day).days
        return 0 <= delta <= days
    except ValueError:
        return False


def highlight_code(code: str, lang: str, _attrs: str = "") -> str:
    lang_clean = (lang or "").strip().split()[0] if lang else ""
    try:
        lexer = get_lexer_by_name(lang_clean) if lang_clean else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    formatter = HtmlFormatter(nowrap=False, cssclass="codehilite")
    rendered = highlight(code, lexer, formatter)
    label = html.escape(lang_clean or "text")
    return (
        f'<div class="code-wrap">'
        f'<div class="code-bar"><span class="code-lang">{label}</span>'
        f'<button class="copy-btn" type="button" aria-label="复制代码">复制</button></div>'
        f"{rendered}</div>\n"
    )


def make_md(hard_wraps: bool) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "breaks": hard_wraps})
    md.enable(["table", "strikethrough"])

    def _render_fence(self, tokens, idx, _options, _env):
        token = tokens[idx]
        return highlight_code(token.content, token.info or "")

    md.add_render_rule("fence", _render_fence)
    return md


def render_markdown(
    raw: str,
    post_dir: Path,
    *,
    hard_wraps: bool,
) -> tuple[str, list[dict[str, Any]], set[str], bool, str, list[dict[str, Any]]]:
    """Render Markdown with code/math/include protection, footnotes/sidenotes, TOC, and figures.

    Returns ``(body_html, toc, included_filenames, has_math, plain_prose, sidenotes)``.
    """
    code_store: list[str] = []
    block_store: list[str] = []
    math_store: list[str] = []
    included_files: set[str] = set()

    def _stash_code(m: re.Match[str]) -> str:
        idx = len(code_store)
        code_store.append(m.group(0))
        return f"@@CODE_{idx}@@"

    # 1) Stash fenced code blocks and inline code so nothing inside them is touched.
    text = FENCE_RE.sub(_stash_code, raw)
    text = INLINE_CODE_RE.sub(_stash_code, text)

    # 2) Stash `<!-- include: filename.html -->` components relative to post_dir.
    def _stash_include(m: re.Match[str]) -> str:
        rel = m.group(1).strip()
        inc_path = (post_dir / rel).resolve()
        if not str(inc_path).startswith(str(post_dir.resolve())) or not inc_path.is_file():
            raise FileNotFoundError(f"{post_dir.name}: include target not found: {rel}")
        included_files.add(rel)
        idx = len(block_store)
        block_store.append(inc_path.read_text(encoding="utf-8"))
        return f"\n\n@@BLOCK_{idx}@@\n\n"

    text = INCLUDE_RE.sub(_stash_include, text)

    # 3) Extract footnote definitions `[^id]: ...`
    fn_defs: dict[str, str] = {}

    def _collect_fn(m: re.Match[str]) -> str:
        fid = m.group(1).strip()
        body = re.sub(r"\n[ \t]+", "\n", m.group(2).strip())
        fn_defs[fid] = body
        return ""

    text = FN_DEF_RE.sub(_collect_fn, text)

    # 4) Replace inline `[^id]` references in order of appearance.
    fn_order: list[str] = []
    fn_ref_counts: dict[str, int] = {}

    def _replace_fn_ref(m: re.Match[str]) -> str:
        fid = m.group(1).strip()
        if fid not in fn_defs:
            return m.group(0)
        if fid not in fn_order:
            fn_order.append(fid)
        num = fn_order.index(fid) + 1
        cnt = fn_ref_counts.get(fid, 0) + 1
        fn_ref_counts[fid] = cnt
        ref_id = f"fnref:{num}" if cnt == 1 else f"fnref{cnt}:{num}"
        return f'<sup id="{ref_id}"><a href="#fn:{num}" class="footnote-ref" role="doc-noteref">{num}</a></sup>'

    text = FN_REF_RE.sub(_replace_fn_ref, text)

    # 5) Protect LaTeX math (block first, then inline) BEFORE Markdown parsing.
    def _stash_math(m: re.Match[str]) -> str:
        idx = len(math_store)
        math_store.append(m.group(0))
        return f"@@MATH_{idx}@@"

    text = BLOCK_MATH_DOLLAR_RE.sub(_stash_math, text)
    text = BLOCK_MATH_BRACKET_RE.sub(_stash_math, text)
    text = LATEX_ENV_RE.sub(_stash_math, text)
    text = INLINE_MATH_PAREN_RE.sub(_stash_math, text)
    text = INLINE_MATH_DOLLAR_RE.sub(_stash_math, text)

    # Restore code blocks/inline code before passing to markdown-it-py.
    def _restore_code(s: str) -> str:
        for i in range(len(code_store) - 1, -1, -1):
            s = s.replace(f"@@CODE_{i}@@", code_store[i])
        return s

    text_for_md = _restore_code(text)
    md = make_md(hard_wraps=hard_wraps)
    rendered = md.render(text_for_md)

    # 6) Extract TOC & inject anchor IDs on Markdown headings BEFORE restoring included widgets.
    toc: list[dict[str, Any]] = []
    used_ids: dict[str, int] = {}

    def _add_heading_anchor(m: re.Match[str]) -> str:
        level = int(m.group(1))
        inner = m.group(2)
        hid = slugify_heading(inner, used_ids)
        plain = html.unescape(TAG_STRIP_RE.sub("", inner)).strip()
        toc.append({"level": level, "id": hid, "text": plain})
        return (
            f'<h{level} id="{hid}">{inner}'
            f'<a class="anchor" href="#{hid}" aria-hidden="true">#</a></h{level}>'
        )

    rendered = HEADING_RE.sub(_add_heading_anchor, rendered)

    # 7) Wrap standalone images in <figure> with <figcaption>, and tables in scrollable wrapper.
    def _wrap_figure(m: re.Match[str]) -> str:
        img_tag = m.group(1)
        if "loading=" not in img_tag:
            img_tag = img_tag.replace("<img ", '<img loading="lazy" ', 1)
        alt_m = re.search(r'alt="([^"]*)"', img_tag)
        alt_text = alt_m.group(1).strip() if alt_m else ""
        if alt_text:
            return f'<figure class="post-figure">{img_tag}<figcaption>{alt_text}</figcaption></figure>'
        return f'<figure class="post-figure">{img_tag}</figure>'

    rendered = STANDALONE_IMG_RE.sub(_wrap_figure, rendered)
    rendered = TABLE_RE.sub(r'<div class="table-wrap">\1</div>', rendered)

    # 8) Render footnotes section AND collect Tufte/Thinking-Machines right-margin sidenotes.
    has_math = len(math_store) > 0
    sidenotes: list[dict[str, Any]] = []
    if fn_order:
        items_html: list[str] = []
        for idx, fid in enumerate(fn_order, 1):
            fn_raw = _restore_code(fn_defs[fid])
            fn_maths: list[str] = []

            def _stash_fn_math(mm: re.Match[str]) -> str:
                j = len(fn_maths)
                fn_maths.append(mm.group(0))
                return f"@@FNMATH_{j}@@"

            fn_raw = BLOCK_MATH_DOLLAR_RE.sub(_stash_fn_math, fn_raw)
            fn_raw = INLINE_MATH_PAREN_RE.sub(_stash_fn_math, fn_raw)
            fn_raw = INLINE_MATH_DOLLAR_RE.sub(_stash_fn_math, fn_raw)
            if fn_maths:
                has_math = True
            fn_html = md.renderInline(fn_raw)
            for j, expr in enumerate(fn_maths):
                fn_html = fn_html.replace(f"@@FNMATH_{j}@@", html.escape(expr, quote=False))
            sidenotes.append({"num": idx, "html": fn_html})
            backlinks = []
            for k in range(1, fn_ref_counts.get(fid, 1) + 1):
                rid = f"fnref:{idx}" if k == 1 else f"fnref{k}:{idx}"
                backlinks.append(f'<a href="#{rid}" class="footnote-backref" role="doc-backlink" aria-label="返回正文">&#8617;&#xfe0e;</a>')
            items_html.append(f'<li id="fn:{idx}"><p>{fn_html}&nbsp;{" ".join(backlinks)}</p></li>')
        rendered += (
            '\n<section class="footnotes" id="references" role="doc-endnotes">'
            '<h2>参考文献</h2>'
            f'<ol>{"".join(items_html)}</ol>'
            "</section>\n"
        )
        toc.append({"level": 2, "id": "references", "text": "参考文献"})

    # Plain text prose (before restoring included HTML widgets) for accurate reading time & summary.
    plain_prose = TAG_STRIP_RE.sub(" ", re.sub(r"<div class=\"code-wrap\">.*?</div></div>", " ", rendered, flags=re.S))
    plain_prose = re.sub(r"@@(?:BLOCK|MATH)_\d+@@", "", plain_prose)
    plain_prose = re.sub(r"\s+", " ", html.unescape(plain_prose)).strip()

    # 9) Restore protected LaTeX math (escape <, >, & so browser HTML parser won't eat `<` in math).
    for i, expr in enumerate(math_store):
        rendered = rendered.replace(f"@@MATH_{i}@@", html.escape(expr, quote=False))

    # 10) Restore included HTML/SVG blocks (strip any wrapping <p>...</p> added by Markdown).
    for i, snippet in enumerate(block_store):
        rendered = rendered.replace(f"<p>@@BLOCK_{i}@@</p>", snippet)
        rendered = rendered.replace(f"@@BLOCK_{i}@@", snippet)

    return rendered, toc, included_files, has_math, plain_prose, sidenotes


def compute_stats(plain: str) -> tuple[int, int]:
    cjk = len(CJK_RE.findall(plain))
    latin = len(LATIN_RE.findall(plain))
    words = cjk + latin
    minutes = max(1, round(cjk / 400.0 + latin / 200.0))
    return words, minutes


def make_summary(plain: str, limit: int) -> str:
    text = plain.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip("，。、；：,.;: ") + "…"


def write_redirect(dst: Path, target_url: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    esc = html.escape(target_url, quote=True)
    dst.write_text(
        f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f'<title>Redirecting…</title><link rel="canonical" href="{esc}">'
        f'<meta http-equiv="refresh" content="0; url={esc}"></head>'
        f'<body><a href="{esc}">跳转至 {esc}</a></body></html>\n',
        encoding="utf-8",
    )


def load_posts(site: dict[str, Any], include_drafts: bool) -> tuple[list[Post], dict[str, set[str]]]:
    md_cfg = site.get("markdown") or {}
    hard_wraps = bool(md_cfg.get("hard_wraps", True))
    summary_chars = int(md_cfg.get("summary_chars", 110))
    posts: list[Post] = []
    included_map: dict[str, set[str]] = {}

    if not POSTS_DIR.is_dir():
        return posts, included_map

    for pdir in sorted(POSTS_DIR.iterdir()):
        if not pdir.is_dir() or pdir.name.startswith("."):
            continue
        md_file = pdir / "index.md"
        html_file = pdir / "index.html"
        if md_file.is_file():
            src = md_file
            is_html = False
        elif html_file.is_file():
            src = html_file
            is_html = True
        else:
            continue

        meta, body = split_front_matter(src.read_text(encoding="utf-8"), src)
        is_draft = bool(meta.get("draft", False))
        if is_draft and not include_drafts:
            continue

        slug = str(meta.get("slug") or pdir.name)
        title = str(meta.get("title") or slug)
        date_val = str(meta.get("date") or "")[:10]
        updated_val = str(meta["updated"])[:10] if meta.get("updated") else None
        tags = [str(t) for t in (meta.get("tags") or [])]

        if is_html:
            body_html = body
            toc: list[dict[str, Any]] = []
            included: set[str] = set()
            has_math = bool(meta.get("math", False))
            plain = re.sub(r"\s+", " ", html.unescape(TAG_STRIP_RE.sub(" ", body))).strip()
            sidenotes: list[dict[str, Any]] = []
        else:
            body_html, toc, included, has_math, plain, sidenotes = render_markdown(body, pdir, hard_wraps=hard_wraps)
            if meta.get("math") is True:
                has_math = True

        words, minutes = compute_stats(plain)
        summary = str(meta.get("summary") or meta.get("description") or "").strip() or make_summary(plain, summary_chars)
        errata = []
        for item in meta.get("errata") or []:
            if isinstance(item, dict) and item.get("text"):
                errata.append({"date": str(item.get("date") or ""), "text": str(item["text"])})

        cover_raw = str(meta.get("cover") or "").strip()
        cover_url = None
        if cover_raw:
            cover_url = cover_raw if cover_raw.startswith(("http://", "https://", "/")) else f"/posts/{slug}/{cover_raw}"

        featured_flag = bool(meta.get("featured", False))
        card_style = str(meta.get("card_style") or ("featured" if featured_flag else "box"))
        raw_badge = meta.get("badge")
        if raw_badge is False:
            badge_val = None
        else:
            badge_str = str(raw_badge or "").strip()
            if not badge_str:
                badge_val = "New" if is_recent_post(date_val, days=30) else None
            elif badge_str.lower() == "new":
                badge_val = "New" if is_recent_post(date_val, days=30) else None
            else:
                badge_val = badge_str

        math_engine = str(meta.get("math_engine") or "katex").strip().lower()
        if math_engine not in {"katex", "mathjax"}:
            math_engine = "katex"
        if meta.get("math_engine"):
            has_math = True

        global_macros = ((site.get("math") or {}).get("macros") or {}) if isinstance(site.get("math"), dict) else {}
        post_macros = meta.get("macros") if isinstance(meta.get("macros"), dict) else {}
        math_macros: dict[str, str] = {}
        for k, v in {**global_macros, **post_macros}.items():
            key = str(k).lstrip("\\")
            math_macros[key if math_engine == "mathjax" else f"\\{key}"] = str(v)

        assisted_by_raw = meta.get("assisted_by")
        assisted_by = str(assisted_by_raw).strip() if assisted_by_raw else None

        posts.append(
            Post(
                slug=slug,
                title=title,
                date=date_val,
                updated=updated_val,
                summary=summary,
                tags=tags,
                reading_minutes=minutes,
                word_count=words,
                body_html=body_html,
                toc=toc,
                url=f"/posts/{slug}/",
                is_html_post=is_html,
                featured=featured_flag,
                badge=badge_val,
                card_style=card_style,
                draft=is_draft,
                bibtex=str(meta["bibtex"]).strip() if meta.get("bibtex") else None,
                errata=errata,
                article_css=[str(x) for x in (meta.get("article_css") or [])],
                article_js=[str(x) for x in (meta.get("article_js") or [])],
                has_math=has_math,
                math_engine=math_engine,
                math_macros=math_macros,
                assisted_by=assisted_by,
                sidenotes=sidenotes,
                cover=cover_url,
                src_dir=pdir,
            )
        )
        included_map[slug] = included

    posts.sort(key=lambda p: (p.date, p.slug), reverse=True)
    return posts, included_map


def build_rss(site: dict[str, Any], posts: list[Post]) -> str:
    base = str(site.get("site_url", "")).rstrip("/")
    items = []
    for p in posts:
        link = f"{base}{p.url}"
        try:
            pub_dt = datetime.strptime(p.date, "%Y-%m-%d").astimezone()
            pub_rfc = format_datetime(pub_dt)
        except ValueError:
            pub_rfc = ""
        items.append(
            "    <item>\n"
            f"      <title>{html.escape(p.title)}</title>\n"
            f"      <link>{html.escape(link)}</link>\n"
            f"      <guid>{html.escape(link)}</guid>\n"
            + (f"      <pubDate>{pub_rfc}</pubDate>\n" if pub_rfc else "")
            + f"      <description>{html.escape(p.summary)}</description>\n"
            "    </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>\n'
        f'  <title>{html.escape(str(site.get("title", "")))}</title>\n'
        f'  <link>{html.escape(base)}/</link>\n'
        f'  <description>{html.escape(str(site.get("description", "")))}</description>\n'
        '  <language>zh-CN</language>\n'
        + "\n".join(items)
        + "\n</channel></rss>\n"
    )


def build_sitemap(site: dict[str, Any], posts: list[Post]) -> str:
    base = str(site.get("site_url", "")).rstrip("/")
    urls = [
        f"  <url><loc>{html.escape(base)}/</loc></url>",
        f"  <url><loc>{html.escape(base)}/research/</loc></url>",
    ]
    for p in posts:
        loc = f"{base}/posts/{quote(p.slug)}/"
        lastmod = f"<lastmod>{p.updated or p.date}</lastmod>" if (p.updated or p.date) else ""
        urls.append(f"  <url><loc>{html.escape(loc)}</loc>{lastmod}</url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )


def build(include_drafts: bool = False) -> list[Post]:
    t0 = time.perf_counter()
    site = yaml.safe_load((ROOT / "site.yaml").read_text(encoding="utf-8"))
    posts, included_map = load_posts(site, include_drafts=include_drafts)

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.filters["date_cn"] = format_date_cn
    env.filters["date_en"] = format_date_en

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    (DIST_DIR / ".nojekyll").write_text("", encoding="utf-8")

    if STATIC_DIR.is_dir():
        shutil.copytree(STATIC_DIR, DIST_DIR, dirs_exist_ok=True)

    # Homepage
    home_tpl = env.get_template("home.html")
    (DIST_DIR / "index.html").write_text(
        home_tpl.render(
            site=site,
            posts=posts,
            active_nav="home",
            page_title=site["title"],
            canonical="/",
        ),
        encoding="utf-8",
    )

    # Research / Blog archive page
    research_dir = DIST_DIR / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    research_tpl = env.get_template("research.html")
    (research_dir / "index.html").write_text(
        research_tpl.render(
            site=site,
            posts=posts,
            active_nav="research",
            page_title=f"Research · {site['title']}",
            canonical="/research/",
        ),
        encoding="utf-8",
    )

    # 404
    tpl_404 = env.get_template("404.html")
    (DIST_DIR / "404.html").write_text(
        tpl_404.render(site=site, active_nav="", page_title=f"404 · {site['title']}", canonical="/404.html"),
        encoding="utf-8",
    )

    # Posts & bundle assets
    post_tpl = env.get_template("post.html")
    for idx, p in enumerate(posts):
        out_dir = DIST_DIR / "posts" / p.slug
        out_dir.mkdir(parents=True, exist_ok=True)
        prev_post = posts[idx + 1] if idx + 1 < len(posts) else None
        next_post = posts[idx - 1] if idx > 0 else None
        (out_dir / "index.html").write_text(
            post_tpl.render(
                site=site,
                post=p,
                prev_post=prev_post,
                next_post=next_post,
                active_nav="",
                wide_page=True,
                has_sidenotes=bool(p.sidenotes),
                page_title=f"{p.title} · {site['title']}",
                page_desc=p.summary,
                canonical=p.url,
            ),
            encoding="utf-8",
        )
        src_dir = p.src_dir or (POSTS_DIR / p.slug)
        skip_names = {"index.md", "index.html"} | included_map.get(p.slug, set())
        if src_dir.is_dir():
            for item in src_dir.iterdir():
                if item.name.startswith(".") or item.name in skip_names:
                    continue
                target = out_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, target)

        # Legacy /zh/posts/<slug>/ redirect stub (preserves old bookmarks & search links)
        write_redirect(DIST_DIR / "zh" / "posts" / p.slug / "index.html", p.url)

    # Legacy /zh/ redirects
    write_redirect(DIST_DIR / "zh" / "index.html", "/")
    write_redirect(DIST_DIR / "zh" / "posts" / "index.html", "/research/")

    # RSS & Sitemap
    (DIST_DIR / "feed.xml").write_text(build_rss(site, posts), encoding="utf-8")
    (DIST_DIR / "sitemap.xml").write_text(build_sitemap(site, posts), encoding="utf-8")

    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"Built {len(posts)} post(s) -> {DIST_DIR} in {dt_ms:.1f} ms")
    return posts


def _watch_snapshot() -> dict[str, float]:
    snap: dict[str, float] = {}
    for target in (ROOT / "site.yaml", POSTS_DIR, TEMPLATES_DIR, STATIC_DIR):
        if target.is_file():
            snap[str(target)] = target.stat().st_mtime
        elif target.is_dir():
            for dirpath, _, filenames in os.walk(target):
                for fn in filenames:
                    if fn.startswith("."):
                        continue
                    p = Path(dirpath) / fn
                    try:
                        snap[str(p)] = p.stat().st_mtime
                    except OSError:
                        pass
    return snap


def serve(port: int, include_drafts: bool) -> None:
    build(include_drafts=include_drafts)
    last_snap = _watch_snapshot()

    def _watcher() -> None:
        nonlocal last_snap
        while True:
            time.sleep(0.8)
            cur = _watch_snapshot()
            if cur != last_snap:
                last_snap = cur
                try:
                    build(include_drafts=include_drafts)
                except Exception as exc:
                    print(f"[watch] build error: {exc}", flush=True)

    threading.Thread(target=_watcher, daemon=True).start()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(DIST_DIR), **kwargs)

        def log_message(self, fmt: str, *args) -> None:
            pass

    class ReusableServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    httpd = None
    bound_port = port
    for candidate in range(port, port + 30):
        try:
            httpd = ReusableServer(("127.0.0.1", candidate), Handler)
            bound_port = candidate
            break
        except OSError as exc:
            if exc.errno != 98:
                raise
    if httpd is None:
        raise OSError(f"No free port available in range {port}..{port + 29}")

    with httpd:
        if bound_port != port:
            print(f"Port {port} is already in use; switched to {bound_port}.")
        print(f"Serving http://127.0.0.1:{bound_port}/  (auto-rebuild enabled, Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build or preview Mingkun Lei's static blog.")
    ap.add_argument("--drafts", action="store_true", help="Include draft: true posts")
    ap.add_argument("--serve", action="store_true", help="Start local preview server with auto-rebuild")
    ap.add_argument("--port", type=int, default=8000, help="Preview server port (default: 8000)")
    args = ap.parse_args()
    if args.serve:
        serve(args.port, include_drafts=args.drafts)
    else:
        build(include_drafts=args.drafts)


if __name__ == "__main__":
    main()
