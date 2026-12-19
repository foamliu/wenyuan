"""重新抽取所有论文 PDF 的页数与正文（用于升级文本规范化后重建全文索引）。

用法：
    WY_DATA_DIR=/home/liuyang/wenyuan/data venv/bin/python reindex.py
"""
from __future__ import annotations

import sqlite3

import app as wy


def main() -> int:
    db = sqlite3.connect(wy.DB_PATH)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT id, identifier, pdf_path FROM papers ORDER BY id").fetchall()
    updated = 0
    for row in rows:
        path = wy.UPLOAD_DIR / (row["pdf_path"] or "")
        if not row["pdf_path"] or not path.exists():
            print(f"跳过 {row['identifier']}：PDF 缺失")
            continue
        pages, text = wy.probe_pdf(path)
        db.execute(
            "UPDATE papers SET page_count=?, fulltext=? WHERE id=?",
            (pages, text, row["id"]),
        )
        updated += 1
        print(f"{row['identifier']}: {pages} 页, 正文 {len(text)} 字")
    db.commit()
    db.close()
    print(f"完成：重建 {updated} 篇的全文索引。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
