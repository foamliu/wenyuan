#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""arXiv 元数据索引抓取器

使用 arXiv 官方 API（export.arxiv.org/api/query）获取论文元数据：
标题、摘要、作者、分类、发布日期、原文链接。

严格遵守 arXiv 使用条款：
- 请求间隔 >= 3 秒（官方要求）
- 只获取元数据，不下载全文 PDF
- 不做全文复制或翻译

用法:
    python3 arxiv_index.py --cats cs.AI,cs.LG,cs.CL --max 500
    python3 arxiv_index.py --cats cs.AI --max 2000 --start 0
"""
import argparse
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(os.environ.get("WY_DATA_DIR", os.path.join(BASE_DIR, "data")),
                       "wenyuan.sqlite3")

API = "https://export.arxiv.org/api/query"
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}
USER_AGENT = "XianLun-Preprint-Index/1.0 (metadata only; contact: foamliu@gmail.com)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS arxiv_papers (
    arxiv_id      TEXT PRIMARY KEY,
    version       TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL,
    authors       TEXT NOT NULL DEFAULT '',
    abstract      TEXT NOT NULL DEFAULT '',
    primary_cat   TEXT NOT NULL DEFAULT '',
    categories    TEXT NOT NULL DEFAULT '',
    abs_url       TEXT NOT NULL DEFAULT '',
    pdf_url       TEXT NOT NULL DEFAULT '',
    published     TEXT NOT NULL DEFAULT '',
    updated       TEXT NOT NULL DEFAULT '',
    comment       TEXT NOT NULL DEFAULT '',
    journal_ref   TEXT NOT NULL DEFAULT '',
    doi           TEXT NOT NULL DEFAULT '',
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ax_pub ON arxiv_papers(published DESC);
CREATE INDEX IF NOT EXISTS idx_ax_cat ON arxiv_papers(primary_cat);
"""


def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def fetch(cat, start, max_results):
    q = urllib.parse.urlencode({
        "search_query": "cat:%s" % cat,
        "start": start,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    req = urllib.request.Request(API + "?" + q, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for e in root.findall("atom:entry", NS):
        raw_id = e.findtext("atom:id", "", NS)           # http://arxiv.org/abs/2012.12104v1
        m = re.search(r"abs/(.+)$", raw_id)
        if not m:
            continue
        full = m.group(1)                                 # 2012.12104v1
        base_id = re.sub(r"v\d+$", "", full)
        ver = full[len(base_id):]

        authors = []
        for a in e.findall("atom:author", NS):
            n = a.findtext("atom:name", "", NS)
            if n:
                authors.append(clean(n))

        cats = [c.get("term", "") for c in e.findall("atom:category", NS)]
        prim = e.findtext("arxiv:primary_category", "", NS)

        pdf_url = ""
        abs_url = ""
        for l in e.findall("atom:link", NS):
            if l.get("title") == "pdf":
                pdf_url = l.get("href", "")
            elif l.get("rel") == "alternate":
                abs_url = l.get("href", "")

        rows.append((
            base_id,
            ver,
            clean(e.findtext("atom:title", "", NS)),
            ", ".join(authors),
            clean(e.findtext("atom:summary", "", NS)),
            prim,
            ", ".join(cats),
            abs_url or ("https://arxiv.org/abs/" + base_id),
            pdf_url or ("https://arxiv.org/pdf/" + base_id),
            e.findtext("atom:published", "", NS),
            e.findtext("atom:updated", "", NS),
            clean(e.findtext("arxiv:comment", "", NS)),
            clean(e.findtext("arxiv:journal_ref", "", NS)),
            clean(e.findtext("arxiv:doi", "", NS)),
            now,
        ))
    return rows


def save(rows):
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.executescript(SCHEMA)
    before = con.execute("SELECT COUNT(*) FROM arxiv_papers").fetchone()[0]
    con.executemany(
        "INSERT OR REPLACE INTO arxiv_papers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows
    )
    con.commit()
    after = con.execute("SELECT COUNT(*) FROM arxiv_papers").fetchone()[0]
    con.close()
    return before, after


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cats", default="cs.AI,cs.LG,cs.CL,cs.CV",
                    help="逗号分隔的 arXiv 分类")
    ap.add_argument("--max", type=int, default=500, help="每个分类抓取条数")
    ap.add_argument("--start", type=int, default=0)
    args = ap.parse_args()

    cats = [c.strip() for c in args.cats.split(",") if c.strip()]
    total_new = 0
    for cat in cats:
        print("[%s] fetching up to %d ..." % (cat, args.max), flush=True)
        got = 0
        start = args.start
        while got < args.max:
            batch = min(200, args.max - got)
            try:
                rows = parse(fetch(cat, start, batch))
            except Exception as ex:
                print("  ERROR: %s" % ex, flush=True)
                break
            if not rows:
                break
            before, after = save(rows)
            got += len(rows)
            start += len(rows)
            print("  +%d  (db total %d)" % (after - before, after), flush=True)
            time.sleep(3.0)          # arXiv 要求 >= 3s
            if len(rows) < batch:
                break
        total_new += got
    print("DONE. entries processed: %d" % total_new)


if __name__ == "__main__":
    main()
