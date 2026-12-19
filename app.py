"""先论空间 · XianLun Preprints

一个参考 arXiv.org 的中文预印本平台：提交论文 PDF、按分类浏览、检索、阅读摘要页。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request,
    send_file, session, url_for,
)
from markupsafe import Markup, escape

# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("WY_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "wenyuan.sqlite3"

SITE_NAME = os.environ.get("WY_SITE_NAME", "先论空间")
SITE_NAME_EN = "XianLun Preprints"
SITE_TAGLINE = "中文预印本开放平台"
SITE_DESC = "面向中文科研工作者的开放预印本平台：免费提交、即时公开、可全文检索。"

MAX_UPLOAD_MB = int(os.environ.get("WY_MAX_UPLOAD_MB", "50"))
ADMIN_PASSWORD = os.environ.get("WY_ADMIN_PASSWORD", "wenyuan-admin")
PER_PAGE = 25

CST = timezone(timedelta(hours=8))

LICENSES = [
    ("CC BY 4.0", "知识共享 署名 4.0（允许转载与改编，需署名）"),
    ("CC BY-SA 4.0", "知识共享 署名-相同方式共享 4.0"),
    ("CC BY-NC-SA 4.0", "知识共享 署名-非商业性使用-相同方式共享 4.0"),
    ("CC BY-NC-ND 4.0", "知识共享 署名-非商业性使用-禁止演绎 4.0"),
    ("arXiv 永久许可", "允许平台永久存储与分发，作者保留版权"),
    ("仅限浏览", "允许在本平台浏览与下载，禁止再分发"),
]

CATEGORIES = [
    ("cs.AI", "人工智能", "Artificial Intelligence", "机器学习理论、智能体、知识表示、推理与规划等。", 10),
    ("cs.CL", "计算语言学", "Computation and Language", "自然语言处理、大语言模型、语音与机器翻译等。", 20),
    ("cs.CV", "计算机视觉", "Computer Vision", "图像识别、生成模型、三维重建与多模态理解等。", 30),
    ("cs.LG", "机器学习", "Machine Learning", "统计学习方法、优化算法、表示学习与泛化理论等。", 40),
    ("cs.SE", "软件工程", "Software Engineering", "程序分析、测试、形式化验证与开发工具链等。", 50),
    ("cs.DC", "分布式与并行计算", "Distributed and Parallel Computing", "集群系统、云计算、一致性协议与高性能计算等。", 60),
    ("math.OC", "优化与控制", "Optimization and Control", "凸优化、随机优化、最优控制与运筹学等。", 70),
    ("math.ST", "统计理论", "Statistics Theory", "统计推断、高维统计、贝叶斯方法与渐近理论等。", 80),
    ("eess.SP", "信号处理", "Signal Processing", "信号估计、阵列处理、通信与信息论等。", 90),
    ("physics", "物理学", "Physics", "凝聚态、量子信息、粒子物理与交叉物理问题等。", 100),
    ("q-bio", "生物学", "Quantitative Biology", "生物信息学、系统生物学与计算神经科学等。", 110),
    ("econ", "经济学", "Economics", "微观与宏观理论、计量经济学与金融工程等。", 120),
    ("med", "医学", "Medicine", "临床研究、医学影像与公共卫生等。", 130),
    ("edu", "教育学", "Education", "教育测量、学习科学与教学技术等。", 140),
]
CATEGORY_MAP = {c[0]: {"code": c[0], "name_zh": c[1], "name_en": c[2], "description": c[3]} for c in CATEGORIES}

# --------------------------------------------------------------------------- #
# 数据库
# --------------------------------------------------------------------------- #
def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


PAPER_NOTES_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier  TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'note',   -- reply | question | note
    lang        TEXT NOT NULL DEFAULT 'zh',
    anchor      TEXT NOT NULL DEFAULT '',       -- 页/节锚点（可空）
    title       TEXT NOT NULL DEFAULT '',
    body        TEXT NOT NULL DEFAULT '',
    author      TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 100,
    created_at  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_notes_identifier ON paper_notes(identifier, sort_order);
"""


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    schema = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")
    last_error: Exception | None = None
    for attempt in range(5):
        db = sqlite3.connect(DB_PATH, timeout=30)
        try:
            db.executescript(schema)
            db.executescript(PAPER_NOTES_SCHEMA)
            db.executemany(
                "INSERT OR REPLACE INTO categories(code,name_zh,name_en,description,sort_order)"
                " VALUES (?,?,?,?,?)",
                CATEGORIES,
            )
            db.commit()
            return
        except sqlite3.OperationalError as exc:  # 多 worker 同时启动时的短暂锁竞争
            last_error = exc
            time.sleep(0.5 * (attempt + 1))
        finally:
            db.close()
    if last_error:
        raise last_error


def next_identifier(db: sqlite3.Connection) -> str:
    """生成 WY-YYYY-NNNN 形式的编号（按年递增）。"""
    year = datetime.now(CST).year
    prefix = f"WY-{year}-"
    row = db.execute(
        "SELECT MAX(CAST(substr(identifier, ?) AS INTEGER)) AS n FROM papers WHERE identifier LIKE ?",
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()
    return f"{prefix}{(row['n'] or 0) + 1:04d}"


# --------------------------------------------------------------------------- #
# 论文编号（identifier）：支持用户自定义，兼容 arXiv 编号
# --------------------------------------------------------------------------- #
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
ARXIV_NEW_RE = re.compile(r"^\d{4}\.\d{4,5}(?:v\d{1,3})?$")          # 2310.08560v2
ARXIV_OLD_RE = re.compile(r"^[a-z][a-z-]*(?:\.[A-Za-z]{2})?/\d{7}(?:v\d{1,3})?$")  # hep-th/9901001
RESERVED_IDENTIFIERS = {"new", "api", "admin", "pdf", "abs", "submit", "login", "logout"}


def normalize_identifier(raw: str) -> tuple[str, str | None]:
    """把用户填写的编号规范化；返回 (编号, 错误信息)。

    - 留空返回 ("", None)，表示交给平台自动分配 WY-YYYY-NNNN；
    - 兼容 arXiv：新式 2310.08560v2 原样保留；旧式 hep-th/9901001 的 "/" 会被
      换成 "-"（hep-th-9901001），因为 /abs/<identifier> 路由不允许斜杠；
    - 其余只允许字母、数字、点、下划线、连字符，长度 3-64。
    """
    ident = (raw or "").strip().replace("／", "/")
    if not ident:
        return "", None
    if ARXIV_OLD_RE.match(ident):
        ident = ident.replace("/", "-")
    if not IDENTIFIER_RE.match(ident):
        return "", ("编号只能包含字母、数字、点、下划线、连字符（3–64 个字符），"
                    "例如 2310.08560v2 或 WY-2026-0001；"
                    "旧式 arXiv 编号 hep-th/9901001 会存为 hep-th-9901001。")
    if ident.lower() in RESERVED_IDENTIFIERS:
        return "", f"「{ident}」是平台保留字，请换一个编号。"
    return ident, None


def is_arxiv_identifier(ident: str) -> bool:
    return bool(ARXIV_NEW_RE.match(ident or "")
                or re.match(r"^[a-z][a-z-]*(?:\.[A-Za-z]{2})?-\d{7}(?:v\d{1,3})?$", ident or ""))



# --------------------------------------------------------------------------- #
# 文本工具
# --------------------------------------------------------------------------- #
def split_authors(raw: str) -> list[str]:
    parts = re.split(r"[,，;；、]\s*", raw or "")
    return [p.strip() for p in parts if p.strip()]


def split_keywords(raw: str) -> list[str]:
    return split_authors(raw)


def like_escape(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def highlight(text: str, terms: list[str], limit: int | None = None) -> Markup:
    """先转义再用 <mark> 高亮命中的检索词；limit 为上下文字符窗口。"""
    text = re.sub(r"\s+", " ", text or "").strip()
    if limit and len(text) > limit:
        lowered = text.lower()
        pos = -1
        for t in terms:
            pos = lowered.find(t.lower())
            if pos >= 0:
                break
        if pos < 0:
            snippet = text[:limit]
        else:
            start = max(0, pos - limit // 3)
            snippet = ("…" if start else "") + text[start:start + limit]
            if start + limit < len(text):
                snippet += "…"
        text = snippet
    safe = str(escape(text))
    for t in sorted({t for t in terms if t}, key=len, reverse=True):
        pattern = re.compile(re.escape(escape(t)), re.IGNORECASE)
        safe = pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", safe)
    return Markup(safe)


def strip_enum(text):
    """把 ①②③ 编号的行拆成纯文本 bullet 列表（去掉行首 ①②③…/•/- 标记，丢弃空行）。"""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        while line[:1] in ("①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩", "⑪", "⑫"):
            line = line[1:].strip()
        if line[:2] in ("- ", "• ", "* "):
            line = line[2:].strip()
        if line:
            out.append(line)
    return out


def fmt_date(iso: str, with_time: bool = False) -> str:
    try:
        dt = datetime.fromisoformat(iso).astimezone(CST)
    except Exception:
        return iso or ""
    return dt.strftime("%Y年%m月%d日 %H:%M" if with_time else "%Y年%m月%d日")


def rfc822(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso).astimezone(CST)
    except Exception:
        dt = datetime.now(CST)
    return dt.strftime("%a, %d %b %Y %H:%M:%S +0800")


def human_size(n: int) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


# --------------------------------------------------------------------------- #
# 应用实例
# --------------------------------------------------------------------------- #
def _load_secret_key() -> str:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret_key"
    if path.exists():
        key = path.read_text(encoding="utf-8").strip()
        if key:
            return key
    key = secrets.token_urlsafe(48)
    path.write_text(key, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=(MAX_UPLOAD_MB + 8) * 1024 * 1024,
    SECRET_KEY=os.environ.get("WY_SECRET_KEY") or _load_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SEND_FILE_MAX_AGE_DEFAULT=3600,
)
app.json.ensure_ascii = False
app.teardown_appcontext(close_db)
app.jinja_env.filters.update(
    fmt_date=fmt_date, human_size=human_size, authors=split_authors, keywords=split_keywords,
    hl=highlight, strip_enum=strip_enum,
)


@app.context_processor
def inject_globals():
    try:
        db = get_db()
        cats = db.execute("SELECT * FROM categories ORDER BY sort_order").fetchall()
        stats = db.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(views),0) AS views,"
            " COALESCE(SUM(downloads),0) AS downloads,"
            " COUNT(DISTINCT CASE WHEN category <> '' THEN category END) AS cats_used"
            " FROM papers WHERE status='published'"
        ).fetchone()
        recent_cats = db.execute(
            "SELECT category, COUNT(*) AS n FROM papers WHERE status='published'"
            " GROUP BY category ORDER BY n DESC LIMIT 6"
        ).fetchall()
        cat_counts = {
            r["category"]: r["n"]
            for r in db.execute(
                "SELECT category, COUNT(*) AS n FROM papers WHERE status='published' GROUP BY category"
            ).fetchall()
        }
    except Exception:  # 数据库异常时仍能渲染错误页
        cats, recent_cats, cat_counts = [], [], {}
        stats = {"total": 0, "views": 0, "downloads": 0, "cats_used": 0}
    return {
        "site_name": SITE_NAME,
        "site_name_en": SITE_NAME_EN,
        "site_tagline": SITE_TAGLINE,
        "site_desc": SITE_DESC,
        "categories": cats,
        "category_map": CATEGORY_MAP,
        "recent_cats": recent_cats,
        "cat_counts": cat_counts,
        "stats": stats,
        "licenses": LICENSES,
        "max_upload_mb": MAX_UPLOAD_MB,
        "is_admin": bool(session.get("admin")),
        "current_user": _current_user(),
        "current_year": datetime.now(CST).year,
        "csrf_token": csrf_token,
    }


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'",
    )
    return resp


def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def csrf_ok() -> bool:
    sent = request.form.get("_csrf", "")
    return bool(sent) and hmac.compare_digest(sent, session.get("_csrf", ""))


def require_admin():
    if not session.get("admin"):
        abort(403)


# --------------------------------------------------------------------------- #
# 查询
# --------------------------------------------------------------------------- #
def get_paper(identifier: str, include_hidden: bool = False):
    sql = "SELECT * FROM papers WHERE identifier = ?"
    if not include_hidden:
        sql += " AND status = 'published'"
    return get_db().execute(sql, (identifier,)).fetchone()


def get_paper_notes(identifier: str):
    """该论文的中文旁注（折叠旁注），按 sort_order 排序；无则返回 []。

    表 `paper_notes` 可能尚未创建（旧库）→ 容错返回 []。
    """
    try:
        return get_db().execute(
            "SELECT * FROM paper_notes WHERE identifier = ? ORDER BY sort_order, id",
            (identifier,),
        ).fetchall()
    except sqlite3.Error:
        return []


def count_papers(category: str | None = None) -> int:
    sql = "SELECT COUNT(*) FROM papers WHERE status='published'"
    args: list = []
    if category:
        sql += " AND (category = ? OR crosslist = ?)"
        args += [category, category]
    return get_db().execute(sql, args).fetchone()[0]


def list_papers(category: str | None = None, page: int = 1, per_page: int = PER_PAGE):
    sql = ("SELECT identifier, title, authors, abstract, category, crosslist, keywords,"
           " comments, created_at, views, downloads FROM papers WHERE status='published'")
    args: list = []
    if category:
        sql += " AND (category = ? OR crosslist = ?)"
        args += [category, category]
    sql += " ORDER BY featured DESC, created_at DESC LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return get_db().execute(sql, args).fetchall()


def search_papers(query: str, category: str | None = None, include_fulltext: bool = True):
    """多关键词 AND 检索（标题/作者/摘要/关键词/PDF 全文），并按命中权重排序。"""
    terms = [t for t in re.split(r"\s+", (query or "").strip()) if t][:8]
    if not terms:
        return [], []
    fields = ["title", "authors", "abstract", "keywords"]
    if include_fulltext:
        fields.append("fulltext")
    where = []
    args: list = []
    for term in terms:
        pattern = f"%{like_escape(term)}%"
        ors = " OR ".join(f"{f} LIKE ? ESCAPE '\\'" for f in fields)
        where.append(f"({ors})")
        args += [pattern] * len(fields)
    sql = ("SELECT identifier, title, authors, abstract, category, crosslist, keywords,"
           " comments, created_at, fulltext FROM papers WHERE status='published'")
    sql_args = list(args)
    if category:
        sql += " AND (category = ? OR crosslist = ?)"
        sql_args += [category, category]
    sql += " AND " + " AND ".join(where)
    sql += " ORDER BY created_at DESC LIMIT 400"

    rows = get_db().execute(sql, sql_args).fetchall()
    scored = []
    for row in rows:
        title = (row["title"] or "").lower()
        authors = (row["authors"] or "").lower()
        kws = (row["keywords"] or "").lower()
        abstract = (row["abstract"] or "").lower()
        full = (row["fulltext"] or "").lower()
        score = 0.0
        for term in terms:
            t = term.lower()
            score += 6 * title.count(t) + 3 * kws.count(t) + 2.5 * authors.count(t)
            score += 1.5 * abstract.count(t) + 0.4 * full.count(t)
        scored.append((score, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [row for _, row in scored], terms


# --------------------------------------------------------------------------- #
# 公开路由
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    db = get_db()
    featured = db.execute(
        "SELECT identifier, title, authors, abstract, category, keywords, created_at"
        " FROM papers WHERE status='published' AND featured=1"
        " ORDER BY created_at DESC LIMIT 3"
    ).fetchall()
    latest = list_papers(page=1, per_page=12)
    popular = db.execute(
        "SELECT identifier, title, authors, category, views, downloads FROM papers"
        " WHERE status='published' ORDER BY views DESC, created_at DESC LIMIT 5"
    ).fetchall()
    return render_template(
        "index.html", featured=featured, latest=latest, popular=popular,
        total=count_papers(), active_cat=None,
    )


@app.route("/list/<code>/")
@app.route("/list/<code>")
def category_list(code: str):
    cat = CATEGORY_MAP.get(code)
    if not cat:
        abort(404)
    page = max(1, request.args.get("page", 1, type=int))
    total = count_papers(code)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(page, pages)
    rows = list_papers(code, page)
    return render_template(
        "list.html", papers=rows, category=cat, total=total, page=page, pages=pages,
        active_cat=code,
    )


@app.route("/search")
def search():
    q = (request.args.get("q") or "").strip()[:120]
    code = (request.args.get("cat") or "").strip()
    category = CATEGORY_MAP.get(code)
    page = max(1, request.args.get("page", 1, type=int))
    results, terms = search_papers(q, category["code"] if category else None)
    total = len(results)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(page, pages)
    window = results[(page - 1) * PER_PAGE: page * PER_PAGE]
    return render_template(
        "search.html", q=q, results=window, terms=terms, total=total, page=page,
        pages=pages, category=category, active_cat=category["code"] if category else None,
    )


@app.route("/abs/<identifier>")
@app.route("/abs/<identifier>/")
def abstract_page(identifier: str):
    row = get_paper(identifier)
    if not row:
        abort(404)
    db = get_db()
    db.execute("UPDATE papers SET views = views + 1 WHERE id = ?", (row["id"],))
    db.commit()
    related = db.execute(
        "SELECT identifier, title, authors, created_at FROM papers"
        " WHERE status='published' AND id != ? AND (category = ? OR crosslist = ?)"
        " ORDER BY created_at DESC LIMIT 5",
        (row["id"], row["category"], row["category"]),
    ).fetchall()
    bibtex = build_bibtex(row)
    notes = get_paper_notes(row["identifier"])
    return render_template(
        "abs.html", paper=row, related=related, bibtex=bibtex,
        active_cat=row["category"], notes=notes,
    )


@app.route("/pdf/<identifier>")
def pdf_view(identifier: str):
    row = get_paper(identifier)
    if not row or not row["pdf_path"]:
        abort(404)
    path = UPLOAD_DIR / row["pdf_path"]
    if not path.exists():
        abort(404)
    resp = send_file(
        path, mimetype="application/pdf", as_attachment=False,
        download_name=f"{identifier}.pdf", conditional=True, max_age=0,
    )
    resp.headers["Content-Disposition"] = f'inline; filename="{identifier}.pdf"'
    resp.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
    return resp


@app.route("/pdf/<identifier>/download")
def pdf_download(identifier: str):
    row = get_paper(identifier)
    if not row or not row["pdf_path"]:
        abort(404)
    path = UPLOAD_DIR / row["pdf_path"]
    if not path.exists():
        abort(404)
    db = get_db()
    db.execute("UPDATE papers SET downloads = downloads + 1 WHERE id = ?", (row["id"],))
    db.commit()
    return send_file(
        path, mimetype="application/pdf", as_attachment=True,
        download_name=f"{identifier}.pdf", conditional=True,
    )


@app.route("/about")
def about():
    return render_template("about.html", active_cat=None)


@app.route("/robots.txt")
def robots():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /pdf/*/download\n"
        f"Sitemap: http://xianlun.cn/sitemap.xml\n"
    )
    return app.response_class(body, mimetype="text/plain; charset=utf-8")


@app.route("/sitemap.xml")
def sitemap():
    rows = get_db().execute(
        "SELECT identifier, updated_at FROM papers WHERE status='published'"
        " ORDER BY created_at DESC LIMIT 5000"
    ).fetchall()
    urls = [
        "  <url><loc>http://xianlun.cn/</loc></url>",
        "  <url><loc>http://xianlun.cn/about</loc></url>",
        "  <url><loc>http://xianlun.cn/submit</loc></url>",
    ]
    for code in CATEGORY_MAP:
        urls.append(f"  <url><loc>http://xianlun.cn/list/{code}</loc></url>")
    for r in rows:
        urls.append(
            f"  <url><loc>http://xianlun.cn/abs/{r['identifier']}</loc>"
            f"<lastmod>{r['updated_at'][:10]}</lastmod></url>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls) + "\n</urlset>\n"
    )
    return app.response_class(xml, mimetype="application/xml; charset=utf-8")


# --------------------------------------------------------------------------- #
# 工具：引用 / RSS
# --------------------------------------------------------------------------- #
def build_bibtex(row) -> str:
    authors = split_authors(row["authors"])
    first_author = authors[0] if authors else "anonymous"
    surname = re.sub(r"[^A-Za-z0-9]", "", first_author.split()[-1])
    year = row["created_at"][:4]
    ident = row["identifier"] or ""
    # 编号可能是 arXiv 式（2310.08560v2）或自定义串，BibTeX key 只保留字母数字
    seq = re.sub(r"[^0-9A-Za-z]", "", ident.split("-")[-1] or ident)[:20]
    key = f"wy{year}{seq}" if not surname else f"{surname.lower()}{year}{seq}"
    return "\n".join([
        "@misc{" + key + ",",
        f"  title        = {{{row['title']}}},",
        f"  author       = {{{' and '.join(authors)}}},",
        f"  year         = {{{year}}},",
        f"  howpublished = {{{SITE_NAME} {row['identifier']}}},",
        f"  note         = {{{row['category']}{(' / ' + row['crosslist']) if row['crosslist'] else ''}}},",
        f"  url          = {{http://xianlun.cn/abs/{row['identifier']}}}",
        "}",
    ])


def build_rss(rows) -> str:
    items = []
    for r in rows:
        link = f"http://xianlun.cn/abs/{r['identifier']}"
        desc = escape(re.sub(r"\s+", " ", r["abstract"] or ""))[:600]
        items.append(
            "    <item>\n"
            f"      <title>{escape(r['title'])}</title>\n"
            f"      <link>{link}</link>\n"
            f"      <guid isPermaLink=\"true\">{link}</guid>\n"
            f"      <pubDate>{rfc822(r['created_at'])}</pubDate>\n"
            f"      <category>{escape(CATEGORY_MAP.get(r['category'], {}).get('name_zh', r['category']))}</category>\n"
            f"      <description>{desc}</description>\n"
            "    </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>{escape(SITE_NAME)} · 最新预印本</title>\n"
        "    <link>http://xianlun.cn/</link>\n"
        f"    <description>{escape(SITE_DESC)}</description>\n"
        "    <language>zh-CN</language>\n"
        "    <atom:link href=\"http://xianlun.cn/rss.xml\" rel=\"self\" type=\"application/rss+xml\" />\n"
        + "\n".join(items) + "\n"
        "  </channel>\n"
        "</rss>\n"
    )


@app.route("/rss.xml")
def rss():
    rows = get_db().execute(
        "SELECT identifier, title, authors, abstract, category, created_at FROM papers"
        " WHERE status='published' ORDER BY created_at DESC LIMIT 40"
    ).fetchall()
    return app.response_class(build_rss(rows), mimetype="application/rss+xml; charset=utf-8")


@app.route("/api/papers.json")
def api_papers():
    code = (request.args.get("cat") or "").strip()
    category = CATEGORY_MAP.get(code)
    q = (request.args.get("q") or "").strip()
    if q:
        rows, _ = search_papers(q, category["code"] if category else None)
        rows = rows[:50]
    else:
        rows = list_papers(category["code"] if category else None, 1, 50)
    return jsonify({
        "count": len(rows),
        "papers": [
            {
                "identifier": r["identifier"],
                "title": r["title"],
                "authors": split_authors(r["authors"]),
                "category": r["category"],
                "abstract": r["abstract"],
                "created_at": r["created_at"],
                "url": url_for("abstract_page", identifier=r["identifier"], _external=True),
                "pdf": url_for("pdf_view", identifier=r["identifier"], _external=True),
            }
            for r in rows
        ],
    })



# --------------------------------------------------------------------------- #
# 投稿
# --------------------------------------------------------------------------- #
UPLOAD_HITS: dict[str, list[float]] = {}
UPLOAD_LIMIT_PER_HOUR = 10


def rate_limited(ip: str) -> bool:
    now = time.time()
    hits = [t for t in UPLOAD_HITS.get(ip, []) if now - t < 3600]
    if len(hits) >= UPLOAD_LIMIT_PER_HOUR:
        UPLOAD_HITS[ip] = hits
        return True
    hits.append(now)
    UPLOAD_HITS[ip] = hits
    return False


CJK_CLASS = r"\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff00-\uffef"


def normalize_pdf_text(text: str) -> str:
    """规范化 PDF 抽取文本：中文之间的换行直接拼接，其余换行视为空格。

    pdftotext 会按版面折行，若不处理，「超参数选择」会被拆成「超参数\\n选择」，
    导致跨行的短语检索失败。
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(rf"(?<=[{CJK_CLASS}])\n+(?=[{CJK_CLASS}])", "", text)
    text = re.sub(r"\n+", " ", text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return text.strip()


def probe_pdf(path: Path) -> tuple[int, str]:
    """返回 (页数, 抽取正文)。依赖 poppler-utils（pdfinfo / pdftotext）。"""
    pages = 0
    text = ""
    try:
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=20)
        m = re.search(rb"^Pages:\s+(\d+)", info.stdout, re.M)
        if m:
            pages = int(m.group(1))
    except Exception:
        pass
    try:
        proc = subprocess.run(
            ["pdftotext", "-q", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, timeout=90,
        )
        text = proc.stdout.decode("utf-8", "replace")
    except Exception:
        text = ""
    return pages, normalize_pdf_text(text)[:400000]


def validate_submission(form) -> tuple[dict, list[str]]:
    data = {
        "title": (form.get("title") or "").strip(),
        "authors": (form.get("authors") or "").strip(),
        "affiliation": (form.get("affiliation") or "").strip()[:200],
        "abstract": (form.get("abstract") or "").strip(),
        "category": (form.get("category") or "").strip(),
        "crosslist": (form.get("crosslist") or "").strip(),
        "keywords": (form.get("keywords") or "").strip()[:300],
        "comments": (form.get("comments") or "").strip()[:200],
        "license": (form.get("license") or "").strip(),
        "submitter_name": (form.get("submitter_name") or "").strip()[:80],
        "submitter_email": (form.get("submitter_email") or "").strip()[:120],
        "identifier": (form.get("identifier") or "").strip(),
    }
    data["identifier"], ident_error = normalize_identifier(data["identifier"])
    errors: list[str] = []
    if ident_error:
        errors.append(ident_error)
    if len(data["title"]) < 4:
        errors.append("标题至少需要 4 个字符。")
    if len(data["title"]) > 200:
        errors.append("标题不能超过 200 个字符。")
    if not split_authors(data["authors"]):
        errors.append("请填写作者（多位作者用逗号分隔）。")
    if len(data["abstract"]) < 50:
        errors.append("摘要至少需要 50 个字符，建议 200–1500 字。")
    if len(data["abstract"]) > 5000:
        errors.append("摘要不能超过 5000 个字符。")
    if data["category"] not in CATEGORY_MAP:
        errors.append("请选择一个有效的分类。")
    if data["crosslist"] and data["crosslist"] not in CATEGORY_MAP:
        errors.append("交叉分类无效。")
    if data["crosslist"] == data["category"]:
        data["crosslist"] = ""
    if data["license"] not in {item[0] for item in LICENSES}:
        errors.append("请选择一个许可协议。")
    if not data["submitter_name"]:
        errors.append("请填写提交人姓名。")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", data["submitter_email"]):
        errors.append("请填写有效的联系邮箱。")
    if form.get("agree") != "yes":
        errors.append("请阅读并同意提交条款。")
    if (form.get("website") or "").strip():
        errors.append("提交被拒绝。")
    return data, errors




@app.route("/submit", methods=["GET", "POST"])
def submit():
    if request.method == "GET":
        return render_template("submit.html", form={}, errors=[], active_cat=None)

    form = request.form
    if not csrf_ok():
        abort(400, "表单已过期，请刷新页面后重试。")
    if rate_limited(request.remote_addr or "0.0.0.0"):
        return render_template(
            "submit.html", form=form, active_cat=None,
            errors=["提交过于频繁，请稍后再试（每 IP 每小时最多 10 篇）。"],
        ), 429

    data, errors = validate_submission(form)
    upload = request.files.get("pdf")
    tmp_path: Path | None = None
    if not upload or not upload.filename:
        errors.append("请上传论文 PDF 文件。")
    elif not upload.filename.lower().endswith(".pdf"):
        errors.append("只接受 .pdf 格式的文件。")
    if errors:
        return render_template("submit.html", form=form, errors=errors, active_cat=None), 400

    fd, tmp_name = tempfile.mkstemp(suffix=".pdf", dir=str(DATA_DIR))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        upload.save(tmp_path)
        size = tmp_path.stat().st_size
        if size == 0:
            errors.append("上传的文件为空。")
        elif size > MAX_UPLOAD_MB * 1024 * 1024:
            errors.append(f"文件超过 {MAX_UPLOAD_MB} MB 限制。")
        else:
            with open(tmp_path, "rb") as fh:
                head = fh.read(5)
            if head != b"%PDF-":
                errors.append("文件不是有效的 PDF（缺少 %PDF- 文件头）。")
        if errors:
            return render_template("submit.html", form=form, errors=errors, active_cat=None), 400

        sha = hashlib.sha256()
        with open(tmp_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                sha.update(chunk)
        digest = sha.hexdigest()

        db = get_db()
        dup = db.execute(
            "SELECT identifier FROM papers WHERE pdf_sha256 = ? AND status='published'", (digest,)
        ).fetchone()
        if dup:
            errors.append(f"该 PDF 已提交过，编号为 {dup['identifier']}。")
            return render_template("submit.html", form=form, errors=errors, active_cat=None), 409

        pages, fulltext = probe_pdf(tmp_path)
        if pages > 400:
            errors.append("PDF 页数过多（上限 400 页）。")
            return render_template("submit.html", form=form, errors=errors, active_cat=None), 400

        now = utcnow()
        custom_ident = data.get("identifier") or ""
        if custom_ident:
            taken = db.execute(
                "SELECT identifier FROM papers WHERE identifier = ?", (custom_ident,)
            ).fetchone()
            if taken:
                errors.append(f"编号 {custom_ident} 已被占用，请换一个。")
                return render_template("submit.html", form=form, errors=errors, active_cat=None), 409
        for _attempt in range(5):
            identifier = custom_ident or next_identifier(db)
            filename = f"{identifier}.pdf"
            try:
                db.execute(
                    "INSERT INTO papers(identifier,title,authors,affiliation,abstract,category,"
                    "crosslist,keywords,comments,license,submitter_name,submitter_email,pdf_path,"
                    "pdf_size,pdf_sha256,page_count,fulltext,status,created_at,updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'published',?,?)",
                    (identifier, data["title"], data["authors"], data["affiliation"], data["abstract"],
                     data["category"], data["crosslist"], data["keywords"], data["comments"],
                     data["license"], data["submitter_name"], data["submitter_email"], filename,
                     size, digest, pages, fulltext, now, now),
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                if custom_ident:
                    errors.append(f"编号 {custom_ident} 已被占用，请换一个。")
                    return render_template("submit.html", form=form, errors=errors,
                                           active_cat=None), 409
                continue
            os.replace(tmp_path, UPLOAD_DIR / filename)
            tmp_path = None
            flash(f"提交成功！论文编号 {identifier}，已即时公开。", "success")
            return redirect(url_for("abstract_page", identifier=identifier))
        errors.append("系统繁忙，编号分配失败，请稍后重试。")
        return render_template("submit.html", form=form, errors=errors, active_cat=None), 503
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# 管理后台
# --------------------------------------------------------------------------- #
LOGIN_FAILS: dict[str, list[float]] = {}
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if not csrf_ok():
            abort(400, "表单已过期，请刷新后重试。")
        ip = request.remote_addr or "-"
        now = time.time()
        fails = [t for t in LOGIN_FAILS.get(ip, []) if now - t < 600]
        if len(fails) >= 8:
            flash("尝试次数过多，请 10 分钟后再试。", "error")
            return render_template("admin_login.html"), 429
        if hmac.compare_digest(request.form.get("password", ""), ADMIN_PASSWORD):
            session.clear()
            session["admin"] = True
            session.permanent = True
            session["_csrf"] = secrets.token_urlsafe(32)
            LOGIN_FAILS.pop(ip, None)
            return redirect(url_for("admin_dashboard"))
        fails.append(now)
        LOGIN_FAILS[ip] = fails
        flash("管理口令不正确。", "error")
        return render_template("admin_login.html"), 401
    if session.get("admin"):
        return redirect(url_for("admin_dashboard"))
    return render_template("admin_login.html")


@app.post("/admin/logout")
def admin_logout():
    if csrf_ok():
        session.clear()
    return redirect(url_for("index"))


def log_action(action: str, target: str = ""):
    db = get_db()
    db.execute(
        "INSERT INTO admin_log(action,target,ip,created_at) VALUES (?,?,?,?)",
        (action, target, request.remote_addr or "", utcnow()),
    )
    db.commit()


@app.route("/admin")
def admin_dashboard():
    require_admin()
    status = (request.args.get("status") or "").strip()
    q = (request.args.get("q") or "").strip()[:80]
    sql = "SELECT * FROM papers WHERE 1=1"
    args: list = []
    if status in ("published", "hidden"):
        sql += " AND status = ?"
        args.append(status)
    if q:
        sql += " AND (title LIKE ? ESCAPE '\\' OR identifier LIKE ? ESCAPE '\\' OR authors LIKE ? ESCAPE '\\')"
        pattern = f"%{like_escape(q)}%"
        args += [pattern, pattern, pattern]
    sql += " ORDER BY created_at DESC LIMIT 200"
    papers = get_db().execute(sql, args).fetchall()
    logs = get_db().execute("SELECT * FROM admin_log ORDER BY id DESC LIMIT 20").fetchall()
    return render_template(
        "admin.html", papers=papers, logs=logs, q=q, status=status, active_cat=None,
    )


@app.post("/admin/paper/<identifier>/toggle")
def admin_toggle(identifier: str):
    require_admin()
    if not csrf_ok():
        abort(400)
    db = get_db()
    row = get_paper(identifier, include_hidden=True)
    if not row:
        abort(404)
    new_status = "hidden" if row["status"] == "published" else "published"
    db.execute("UPDATE papers SET status=?, updated_at=? WHERE id=?", (new_status, utcnow(), row["id"]))
    db.commit()
    log_action(f"status:{new_status}", identifier)
    flash(f"{identifier} 已{'下架' if new_status == 'hidden' else '重新公开'}。", "success")
    return redirect(request.referrer or url_for("admin_dashboard"))


@app.post("/admin/paper/<identifier>/feature")
def admin_feature(identifier: str):
    require_admin()
    if not csrf_ok():
        abort(400)
    db = get_db()
    row = get_paper(identifier, include_hidden=True)
    if not row:
        abort(404)
    featured = 0 if row["featured"] else 1
    db.execute("UPDATE papers SET featured=? WHERE id=?", (featured, row["id"]))
    db.commit()
    log_action(f"feature:{featured}", identifier)
    flash("已更新推荐位。" if featured else "已取消推荐。", "success")
    return redirect(request.referrer or url_for("admin_dashboard"))


@app.post("/admin/paper/<identifier>/delete")
def admin_delete(identifier: str):
    require_admin()
    if not csrf_ok():
        abort(400)
    db = get_db()
    row = get_paper(identifier, include_hidden=True)
    if not row:
        abort(404)
    if row["pdf_path"]:
        (UPLOAD_DIR / row["pdf_path"]).unlink(missing_ok=True)
    db.execute("DELETE FROM papers WHERE id=?", (row["id"],))
    db.commit()
    log_action("delete", identifier)
    flash(f"{identifier} 已彻底删除。", "success")
    return redirect(url_for("admin_dashboard"))



@app.route("/admin/paper/<identifier>/edit", methods=["GET", "POST"])
def admin_edit(identifier: str):
    require_admin()
    db = get_db()
    row = get_paper(identifier, include_hidden=True)
    if not row:
        abort(404)
    if request.method == "GET":
        return render_template("admin_edit.html", paper=row, errors=[], active_cat=None)

    if not csrf_ok():
        abort(400)
    form = request.form
    data, errors = validate_submission(form)
    if errors:
        merged = dict(row)
        merged.update({k: form.get(k, "") for k in form.keys()})
        return render_template("admin_edit.html", paper=merged, errors=errors, active_cat=None), 400
    db.execute(
        "UPDATE papers SET title=?,authors=?,affiliation=?,abstract=?,category=?,crosslist=?,"
        "keywords=?,comments=?,license=?,updated_at=? WHERE id=?",
        (data["title"], data["authors"], data["affiliation"], data["abstract"], data["category"],
         data["crosslist"], data["keywords"], data["comments"], data["license"], utcnow(), row["id"]),
    )
    db.commit()
    log_action("edit", identifier)
    flash(f"{identifier} 元数据已更新。", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/paper/<identifier>/rekey")
def admin_rekey(identifier: str):
    """修改论文编号（例如把自动编号换成 arXiv 编号），同时重命名 PDF 文件。"""
    require_admin()
    if not csrf_ok():
        abort(400)
    db = get_db()
    row = get_paper(identifier, include_hidden=True)
    if not row:
        abort(404)

    new_ident, err = normalize_identifier(request.form.get("new_identifier", ""))
    if err:
        flash(err, "error")
        return redirect(url_for("admin_edit", identifier=identifier))
    if not new_ident:
        flash("新编号不能为空。", "error")
        return redirect(url_for("admin_edit", identifier=identifier))
    if new_ident == identifier:
        flash("编号未变化。", "success")
        return redirect(url_for("admin_edit", identifier=identifier))
    if db.execute("SELECT 1 FROM papers WHERE identifier = ?", (new_ident,)).fetchone():
        flash(f"编号 {new_ident} 已被占用。", "error")
        return redirect(url_for("admin_edit", identifier=identifier))

    old_pdf = UPLOAD_DIR / (row["pdf_path"] or f"{identifier}.pdf")
    new_name = f"{new_ident}.pdf"
    new_pdf = UPLOAD_DIR / new_name
    if old_pdf != new_pdf and old_pdf.exists():
        os.replace(old_pdf, new_pdf)

    db.execute(
        "UPDATE papers SET identifier=?, pdf_path=?, updated_at=? WHERE id=?",
        (new_ident, new_name, utcnow(), row["id"]),
    )
    try:  # 溯源表存在时同步改编号（该表由 Agent API 按需创建）
        db.execute(
            "UPDATE submission_provenance SET identifier=? WHERE identifier=?",
            (new_ident, identifier),
        )
    except sqlite3.OperationalError:
        pass
    db.commit()
    log_action("rekey:%s->%s" % (identifier, new_ident), new_ident)
    flash(f"编号已改为 {new_ident}。", "success")
    return redirect(url_for("abstract_page", identifier=new_ident))


# --------------------------------------------------------------------------- #
# 错误处理
# --------------------------------------------------------------------------- #
@app.errorhandler(403)
def err_403(_e):
    return render_template("error.html", code=403, msg="没有访问权限。", active_cat=None), 403


@app.errorhandler(404)
def err_404(_e):
    return render_template("error.html", code=404, msg="页面或论文不存在，可能已被作者或管理员撤下。",
                           active_cat=None), 404


@app.errorhandler(413)
def err_413(_e):
    return render_template(
        "error.html", code=413, msg=f"上传内容过大，单个 PDF 上限 {MAX_UPLOAD_MB} MB。", active_cat=None
    ), 413


@app.errorhandler(400)
def err_400(e):
    return render_template("error.html", code=400, msg=getattr(e, "description", "请求无效。"),
                           active_cat=None), 400


@app.errorhandler(500)
def err_500(_e):
    return render_template("error.html", code=500, msg="服务器内部错误，请稍后重试。", active_cat=None), 500


# --------------------------------------------------------------------------- #
# Agent 上传 API
# --------------------------------------------------------------------------- #
from agent_api import bp as agent_api_bp
app.register_blueprint(agent_api_bp)

# 用户登录
# --------------------------------------------------------------------------- #
from user_routes import bp as user_bp, current_user as _current_user
app.register_blueprint(user_bp)


# --------------------------------------------------------------------------- #
# 启动
# --------------------------------------------------------------------------- #
init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("WY_PORT", "8501")), debug=False)
