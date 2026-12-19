#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""先论空间 · Agent 上传 API

设计原则（重要）：
    平台只提供「中立的上传通道」。
    不抓取任何第三方内容，不翻译，不改编。
    由调用方（Agent / 用户）自行负责内容来源的合法性与授权。

接口：
    POST /api/v1/papers       上传（multipart/form-data）
    GET  /api/v1/papers/<id>  查询
    GET  /api/v1/schema       返回字段说明

鉴权：
    请求头  X-API-Key: <WY_API_KEY>
"""
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, jsonify, request

# --------------------------------------------------------------------------- #
# 配置（由 app.py 注入）
# --------------------------------------------------------------------------- #
bp = Blueprint("agent_api", __name__)

_API_KEY = os.environ.get("WY_API_KEY", "")
_MAX_ZIP_MB = int(os.environ.get("WY_MAX_UPLOAD_MB", "50"))
_RATE_PER_HOUR = 30
_rate_bucket = {}

CATEGORIES = {
    "cs.AI": "人工智能", "cs.CL": "计算语言学", "cs.CV": "计算机视觉",
    "cs.LG": "机器学习", "cs.SE": "软件工程", "cs.DC": "分布式与并行计算",
    "math.OC": "优化与控制", "math.ST": "统计理论", "eess.SP": "信号处理",
    "physics": "物理学", "q-bio": "定量生物学", "econ": "经济学", "med": "医学",
}

LICENSES = ["CC BY 4.0", "CC BY-SA 4.0", "CC BY-NC 4.0", "CC BY-NC-SA 4.0",
            "CC0 1.0", "arXiv 非独占许可", "arXiv 永久许可", "仅限浏览"]

SCHEMA_DOC = {
    "endpoint": "POST /api/v1/papers",
    "content_type": "multipart/form-data",
    "auth": "X-API-Key: <your key>",
    "fields": {
        "file": "必填。ZIP 包，内含 1 个 PDF（以及可选 source/ 源码目录）",
        "identifier": ("选填。自定义论文编号，兼容 arXiv：新式 2310.08560v2、"
                       "旧式 hep-th/9901001（斜杠会存为连字符 hep-th-9901001）。"
                       "留空则自动分配 WY-YYYY-NNNN；重复会返回 409"),
        "title": "必填。论文标题，4-200 字符",
        "authors": "必填。作者，逗号分隔",
        "affiliation": "选填。机构，<=200 字符",
        "abstract": "必填。摘要，50-5000 字符",
        "category": "必填。见 categories 字段，如 cs.AI",
        "crosslist": "选填。交叉分类",
        "keywords": "选填。逗号分隔，<=300 字符",
        "comments": "选填。备注，如页数",
        "license": "必填。见 licenses 字段",
        "submitter_name": "必填。提交人姓名",
        "submitter_email": "必填。联系邮箱",
        "source_url": "选填。原始出处链接（强烈建议填写，用于溯源与合规声明）",
        "source_note": "选填。内容来源与授权说明（如：原文 licensed CC BY 4.0）",
        "translation_of": "选填。若为译本，填写原文出处（如 arXiv:2310.08560v2）",
        "translator": "选填。译者署名",
    },
    "categories": CATEGORIES,
    "licenses": LICENSES,
    "limits": {"max_zip_mb": _MAX_ZIP_MB, "rate_per_hour": _RATE_PER_HOUR},
    "response": {
        "ok": True,
        "identifier": "WY-2026-0011",
        "url": "https://xianlun.cn/abs/WY-2026-0011",
        "pdf_sha256": "...",
        "warnings": [],
    },
}


def _db():
    from app import get_db
    return get_db()


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rate_ok(ip):
    now = time.time()
    hits = [t for t in _rate_bucket.get(ip, []) if now - t < 3600]
    if len(hits) >= _RATE_PER_HOUR:
        _rate_bucket[ip] = hits
        return False
    hits.append(now)
    _rate_bucket[ip] = hits
    return True


@bp.route("/api/v1/schema", methods=["GET"])
def api_schema():
    return jsonify(SCHEMA_DOC)

@bp.route("/api/v1/papers", methods=["POST"])
def api_upload():
    from app import (DATA_DIR, UPLOAD_DIR, next_identifier, normalize_identifier,
                     probe_pdf, normalize_pdf_text)

    key = request.headers.get("X-API-Key", "")
    if not _API_KEY:
        return jsonify(ok=False, error="服务端未配置 WY_API_KEY，API 未启用"), 503
    if key != _API_KEY:
        return jsonify(ok=False, error="API Key 无效"), 401

    ip = request.remote_addr or "0.0.0.0"
    if not _rate_ok(ip):
        return jsonify(ok=False, error="请求过于频繁（每小时 %d 次）" % _RATE_PER_HOUR), 429

    f = request.form
    warnings = []
    data = {
        "title": (f.get("title") or "").strip(),
        "authors": (f.get("authors") or "").strip(),
        "affiliation": (f.get("affiliation") or "").strip()[:200],
        "abstract": (f.get("abstract") or "").strip(),
        "category": (f.get("category") or "").strip(),
        "crosslist": (f.get("crosslist") or "").strip(),
        "keywords": (f.get("keywords") or "").strip()[:300],
        "comments": (f.get("comments") or "").strip()[:200],
        "license": (f.get("license") or "").strip(),
        "submitter_name": (f.get("submitter_name") or "").strip()[:80],
        "submitter_email": (f.get("submitter_email") or "").strip()[:120],
        "source_url": (f.get("source_url") or "").strip()[:500],
        "source_note": (f.get("source_note") or "").strip()[:500],
        "identifier": (f.get("identifier") or "").strip(),
        "translation_of": (f.get("translation_of") or "").strip()[:200],
        "translator": (f.get("translator") or "").strip()[:200],
    }

    errors = []
    if len(data["title"]) < 4:
        errors.append("title 至少 4 个字符")
    if len(data["title"]) > 200:
        errors.append("title 不能超过 200 字符")
    if not data["authors"]:
        errors.append("authors 不能为空（逗号分隔）")
    if len(data["abstract"]) < 50:
        errors.append("abstract 至少 50 个字符")
    if len(data["abstract"]) > 5000:
        errors.append("abstract 不能超过 5000 字符")
    if data["category"] not in CATEGORIES:
        errors.append("category 无效，可选：%s" % ", ".join(CATEGORIES))
    if data["crosslist"] and data["crosslist"] not in CATEGORIES:
        errors.append("crosslist 无效")
    if data["crosslist"] == data["category"]:
        data["crosslist"] = ""
    if data["license"] not in LICENSES:
        errors.append("license 无效，可选：%s" % ", ".join(LICENSES))
    if not data["submitter_name"]:
        errors.append("submitter_name 不能为空")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", data["submitter_email"]):
        errors.append("submitter_email 格式无效")

    ident_req = data.get("identifier") or ""
    if ident_req:
        normalized, ident_err = normalize_identifier(ident_req)
        if ident_err:
            errors.append(ident_err)
        else:
            data["identifier"] = normalized

    upload = request.files.get("file")
    if not upload or not upload.filename:
        errors.append("file 不能为空（需上传 ZIP）")
    elif not upload.filename.lower().endswith(".zip"):
        errors.append("file 必须是 .zip 格式")

    if errors:
        return jsonify(ok=False, errors=errors), 400
    if not data["source_url"]:
        warnings.append("未填写 source_url，建议提供原文出处以便溯源")

    return _handle_zip(upload, data, warnings, ip)




def _handle_zip(upload, data, warnings, ip):
    from app import DATA_DIR, UPLOAD_DIR, next_identifier, probe_pdf, normalize_pdf_text

    fd, tmp_zip = tempfile.mkstemp(suffix=".zip", dir=str(DATA_DIR))
    os.close(fd)
    tmp_zip_path = Path(tmp_zip)
    tmp_pdf_path = None
    try:
        upload.save(tmp_zip_path)
        size = tmp_zip_path.stat().st_size
        if size == 0:
            return jsonify(ok=False, errors=["上传的 ZIP 为空"]), 400
        if size > _MAX_ZIP_MB * 1024 * 1024:
            return jsonify(ok=False, errors=["ZIP 超过 %d MB" % _MAX_ZIP_MB]), 400
        if not zipfile.is_zipfile(tmp_zip_path):
            return jsonify(ok=False, errors=["不是有效的 ZIP 文件"]), 400

        pdf_member = None
        src_count = 0
        with zipfile.ZipFile(tmp_zip_path) as zf:
            for info in zf.infolist():
                name = info.filename
                if name.startswith("__MACOSX/") or name.endswith("/"):
                    continue
                if ".." in name or name.startswith("/") or name.startswith("\\"):
                    return jsonify(ok=False, errors=["ZIP 含非法路径: %s" % name]), 400
                low = name.lower()
                if low.endswith(".pdf") and pdf_member is None:
                    pdf_member = info
                elif low.endswith((".tex", ".bib", ".cls", ".sty", ".png",
                                   ".jpg", ".jpeg", ".eps")):
                    src_count += 1

            if pdf_member is None:
                return jsonify(ok=False, errors=["ZIP 内未找到 PDF 文件"]), 400
            if pdf_member.file_size > _MAX_ZIP_MB * 1024 * 1024:
                return jsonify(ok=False, errors=["ZIP 内 PDF 过大"]), 400

            fd, tmp_name = tempfile.mkstemp(suffix=".pdf", dir=str(DATA_DIR))
            os.close(fd)
            tmp_pdf_path = Path(tmp_name)
            with zf.open(pdf_member) as src, open(tmp_pdf_path, "wb") as dst:
                dst.write(src.read())
        if src_count:
            warnings.append("ZIP 内含 %d 个源码/图片文件，本次仅保存 PDF" % src_count)

        with open(tmp_pdf_path, "rb") as fh:
            if fh.read(5) != b"%PDF-":
                return jsonify(ok=False, errors=["ZIP 内的 PDF 缺少 %PDF- 头"]), 400

        sha = hashlib.sha256()
        with open(tmp_pdf_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                sha.update(chunk)
        digest = sha.hexdigest()

        db = _db()
        dup = db.execute("SELECT identifier FROM papers WHERE pdf_sha256 = ?",
                         (digest,)).fetchone()
        if dup:
            return jsonify(ok=False, error="内容重复，已存在：%s" % dup[0],
                           identifier=dup[0]), 409

        pages, fulltext = probe_pdf(tmp_pdf_path)
        fulltext = normalize_pdf_text(fulltext)
        pdf_size = tmp_pdf_path.stat().st_size

        ident = (data.get("identifier") or "").strip() or next_identifier(db)
        if data.get("identifier"):
            exists = db.execute(
                "SELECT identifier FROM papers WHERE identifier = ?", (ident,)
            ).fetchone()
            if exists:
                return jsonify(ok=False, error="identifier 已存在：%s" % ident,
                               identifier=ident), 409
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_pdf_path, UPLOAD_DIR / (ident + ".pdf"))
        tmp_pdf_path = None

        now = _utcnow()
        db.execute(
            """INSERT INTO papers
               (identifier, title, authors, affiliation, abstract, category,
                crosslist, keywords, comments, license, submitter_name,
                submitter_email, pdf_path, pdf_size, pdf_sha256, page_count,
                fulltext, status, featured, views, downloads, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'published',0,0,0,?,?)""",
            (ident, data["title"], data["authors"], data["affiliation"],
             data["abstract"], data["category"], data["crosslist"],
             data["keywords"], data["comments"], data["license"],
             data["submitter_name"], data["submitter_email"],
             ident + ".pdf", pdf_size, digest, pages, fulltext, now, now))

        db.execute(
            """CREATE TABLE IF NOT EXISTS submission_provenance (
                   identifier  TEXT PRIMARY KEY,
                   source_url  TEXT NOT NULL DEFAULT '',
                   source_note TEXT NOT NULL DEFAULT '',
                   channel     TEXT NOT NULL DEFAULT 'agent-api',
                   client_ip   TEXT NOT NULL DEFAULT '',
                   created_at  TEXT NOT NULL,
                   translation_of TEXT NOT NULL DEFAULT '',
                   translator     TEXT NOT NULL DEFAULT '',
                   submitter      TEXT NOT NULL DEFAULT '')""")
        db.execute(
            "INSERT OR REPLACE INTO submission_provenance "
            "(identifier,source_url,source_note,channel,client_ip,created_at,"
            " translation_of,translator,submitter) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (ident, data["source_url"], data["source_note"], "agent-api", ip, now,
             data.get("translation_of", ""), data.get("translator", ""),
             data.get("submitter_email", "")))
        db.commit()

        return jsonify(ok=True, identifier=ident,
                       url="https://xianlun.cn/abs/" + ident,
                       pdf_sha256=digest, page_count=pages,
                       warnings=warnings), 201
    finally:
        for p in (tmp_zip_path, tmp_pdf_path):
            try:
                if p and Path(p).exists():
                    os.remove(p)
            except OSError:
                pass




@bp.route("/api/v1/papers/<identifier>", methods=["GET"])
def api_get(identifier):
    key = request.headers.get("X-API-Key", "")
    if _API_KEY and key != _API_KEY:
        return jsonify(ok=False, error="API Key 无效"), 401
    db = _db()
    row = db.execute(
        """SELECT identifier, title, authors, abstract, category, keywords,
                  license, page_count, views, downloads, created_at, pdf_sha256
           FROM papers WHERE identifier = ?""", (identifier,)).fetchone()
    if not row:
        return jsonify(ok=False, error="未找到 %s" % identifier), 404
    keys = ["identifier", "title", "authors", "abstract", "category", "keywords",
            "license", "page_count", "views", "downloads", "created_at",
            "pdf_sha256"]
    out = dict(zip(keys, row))
    prov = db.execute(
        "SELECT source_url, source_note, channel FROM submission_provenance "
        "WHERE identifier = ?", (identifier,)).fetchone()
    if prov:
        out["source_url"], out["source_note"], out["channel"] = prov
    out["url"] = "https://xianlun.cn/abs/" + identifier
    return jsonify(ok=True, paper=out)


@bp.route("/api/v1/papers", methods=["GET"])
def api_list():
    key = request.headers.get("X-API-Key", "")
    if _API_KEY and key != _API_KEY:
        return jsonify(ok=False, error="API Key 无效"), 401
    limit = min(int(request.args.get("limit", 20)), 100)
    db = _db()
    rows = db.execute(
        "SELECT identifier, title, category, created_at FROM papers "
        "WHERE status='published' ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return jsonify(ok=True, count=len(rows),
                   items=[{"identifier": r[0], "title": r[1],
                           "category": r[2], "created_at": r[3]} for r in rows])


@bp.route("/docs/agent-api", methods=["GET"])
def api_docs():
    """在线查看 Agent 接入文档。"""
    import html
    from flask import Response
    from pathlib import Path
    from app import BASE_DIR

    md_path = Path(BASE_DIR) / "AGENT_API.md"
    if not md_path.exists():
        return Response("文档未部署", status=404, mimetype="text/plain")
    text = md_path.read_text(encoding="utf-8")

    page = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>先论 · Agent 上传接口文档</title>
<style>
body{margin:0;background:#f6f5f2;color:#1c1c1c;font:15px/1.75 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:32px 20px 80px}
pre{background:#1e1e1e;color:#d4d4d4;padding:16px;border-radius:8px;overflow:auto;font-size:13px;line-height:1.6}
code{font-family:Consolas,Monaco,monospace}
p code,li code,td code{background:#e8e6e1;padding:1px 6px;border-radius:4px;font-size:13px;color:#a4161a}
table{border-collapse:collapse;width:100%;margin:16px 0;font-size:14px}
th,td{border:1px solid #ddd9d2;padding:8px 12px;text-align:left}
th{background:#eeece7;font-weight:600}
h1{font-size:26px;border-bottom:2px solid #a4161a;padding-bottom:12px}
h2{font-size:20px;margin-top:36px;color:#a4161a}
h3{font-size:16px;margin-top:24px}
blockquote{border-left:3px solid #a4161a;margin:16px 0;padding:8px 16px;background:#fff;color:#555}
a{color:#a4161a}
</style></head><body><div class="wrap"><div class="notice"><b>非商业 · 仅供学习与研究</b>：本平台为非营利学术交流平台，仅提供存储与检索服务，不编辑、不翻译、不改编内容。内容由上传者自行上传并对其合法性负责；不得上传未经授权的他人作品译本或改编件。<a href="/about#disclaimer">完整免责声明</a></div>__BODY__</div></body></html>"""

    # 极简 Markdown 渲染（够用即可）
    import re as _re
    out = []
    in_code = False
    in_table = False
    buf = []

    def flush_table():
        nonlocal in_table, buf
        if not in_table:
            return
        rows = [r for r in buf if r.strip()]
        if rows:
            html_t = ["<table>"]
            for i, r in enumerate(rows):
                if _re.match(r"^\|?[\s:\-|]+\|?$", r):
                    continue
                cells = [c.strip() for c in r.strip().strip("|").split("|")]
                tag = "th" if i == 0 else "td"
                html_t.append("<tr>" + "".join(
                    "<%s>%s</%s>" % (tag, html.escape(c), tag) for c in cells) + "</tr>")
            html_t.append("</table>")
            out.append("\n".join(html_t))
        buf = []
        in_table = False

    for line in text.split("\n"):
        if line.startswith("```"):
            if in_code:
                out.append("</code></pre>")
                in_code = False
            else:
                flush_table()
                lang = line[3:].strip()
                out.append('<pre><code class="lang-%s">' % lang)
                in_code = True
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if line.strip().startswith("|"):
            in_table = True
            buf.append(line)
            continue
        flush_table()
        if line.startswith("# "):
            out.append("<h1>%s</h1>" % html.escape(line[2:]))
        elif line.startswith("## "):
            out.append("<h2>%s</h2>" % html.escape(line[3:]))
        elif line.startswith("### "):
            out.append("<h3>%s</h3>" % html.escape(line[4:]))
        elif line.startswith("> "):
            out.append("<blockquote>%s</blockquote>" % html.escape(line[2:]))
        elif line.strip() in ("---", "***"):
            out.append("<hr>")
        elif line.strip() == "":
            out.append("")
        elif line.startswith("- ") or line.startswith("* "):
            out.append("<li>%s</li>" % html.escape(line[2:]))
        else:
            out.append("<p>%s</p>" % html.escape(line))
    flush_table()
    if in_code:
        out.append("</code></pre>")

    body = "\n".join(out)
    # 行内代码与链接
    body = _re.sub(r"`([^`\n]+)`", r"<code>\1</code>", body)
    body = _re.sub(r"&lt;(https?://[^&\s]+)&gt;", r'<a href="\1">\1</a>', body)
    body = _re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', body)

    return Response(page.replace("__BODY__", body), mimetype="text/html")


