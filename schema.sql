PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS categories (
    code        TEXT PRIMARY KEY,
    name_zh     TEXT NOT NULL,
    name_en     TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order  INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS papers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier      TEXT NOT NULL UNIQUE,          -- WY-2026-0001
    title           TEXT NOT NULL,
    authors         TEXT NOT NULL,                 -- 以逗号分隔的原始作者串
    affiliation     TEXT NOT NULL DEFAULT '',
    abstract        TEXT NOT NULL,
    category        TEXT NOT NULL REFERENCES categories(code),
    crosslist       TEXT NOT NULL DEFAULT '',      -- 可选的交叉分类代码
    keywords        TEXT NOT NULL DEFAULT '',      -- 逗号分隔
    comments        TEXT NOT NULL DEFAULT '',      -- 页数/图表数等
    license         TEXT NOT NULL DEFAULT 'CC BY 4.0',
    submitter_name  TEXT NOT NULL DEFAULT '',
    submitter_email TEXT NOT NULL DEFAULT '',
    pdf_path        TEXT NOT NULL DEFAULT '',      -- 相对 uploads/ 的文件名
    pdf_size        INTEGER NOT NULL DEFAULT 0,
    pdf_sha256      TEXT NOT NULL DEFAULT '',
    page_count      INTEGER NOT NULL DEFAULT 0,
    fulltext        TEXT NOT NULL DEFAULT '',      -- pdftotext 抽取的正文
    status          TEXT NOT NULL DEFAULT 'published',  -- published | hidden
    featured        INTEGER NOT NULL DEFAULT 0,
    views           INTEGER NOT NULL DEFAULT 0,
    downloads       INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,                 -- ISO8601 UTC
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_papers_cat_created ON papers(category, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_papers_created ON papers(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_papers_status ON papers(status, created_at DESC);

CREATE TABLE IF NOT EXISTS admin_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    action     TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    ip         TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
