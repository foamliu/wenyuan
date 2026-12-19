"""端到端流程测试：投稿 → 摘要页 → 重复提交 → 后台登录 → 下架/恢复 → 删除。

在服务器上运行（venv）：
    cd /home/liuyang/wenyuan && WY_DATA_DIR=... ./venv/bin/python test_flow.py
"""
from __future__ import annotations

import http.cookiejar
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = "http://127.0.0.1"
ADMIN_PASSWORD = "WenYuan@2035"
PDF_SRC = "/home/liuyang/wenyuan/data/uploads/WY-2026-0001.pdf"

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
failures = []


def check(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    if not cond:
        failures.append(name)
    print(f"[{status}] {name} {extra}")


def get(path):
    try:
        with opener.open(BASE + path, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def post_form(path, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(BASE + path, data=body, method="POST")
    try:
        with opener.open(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.url
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.url


def post_multipart(path, fields, file_field):
    boundary = "----wy" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        )
    name, filename, content = file_field
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/pdf\r\n\r\n".encode() + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    req = urllib.request.Request(BASE + path, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with opener.open(req, timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.url
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.url


def csrf_of(html):
    m = re.search(r'name="_csrf" value="([^"]+)"', html)
    return m.group(1) if m else ""


with open(PDF_SRC, "rb") as fh:
    pdf_bytes = fh.read() + b"\n% e2e-test-copy " + uuid.uuid4().hex.encode() + b"\n"

status, html = get("/submit")
token = csrf_of(html)
check("GET /submit", status == 200 and bool(token))

title = "端到端测试论文：中文预印本平台投稿流程验证"
fields = {
    "_csrf": token,
    "title": title,
    "authors": "测试员甲，测试员乙",
    "affiliation": "先论空间测试实验室",
    "category": "cs.SE",
    "crosslist": "cs.CL",
    "abstract": "本文用于验证中文预印本平台的投稿链路，包括元数据校验、PDF 上传、正文抽取、编号分配、"
                "摘要页展示以及后台审核操作。测试内容不构成真实研究成果，仅用于系统自检与回归验证。"
                "我们检查了表单 CSRF 保护、重复文件拦截、下架与恢复、彻底删除等关键行为，并记录结果。",
    "keywords": "端到端测试，投稿流程，预印本平台",
    "comments": "2 页，自动化测试",
    "license": "CC BY 4.0",
    "submitter_name": "自动测试脚本",
    "submitter_email": "tester@example.com",
    "agree": "yes",
}
status, html, url = post_multipart("/submit", fields, ("pdf", "test.pdf", pdf_bytes))
m = re.search(r"/abs/(WY-\d{4}-\d{4})", url or "")
identifier = m.group(1) if m else ""
check("POST /submit 创建论文", status == 200 and bool(identifier), f"-> {identifier}")

if identifier:
    status, page = get(f"/abs/{identifier}")
    check("摘要页可访问", status == 200 and title in page)
    check("摘要页含 BibTeX", "@misc" in page)
    status, pdf_head = 0, b""
    with opener.open(f"{BASE}/pdf/{identifier}", timeout=30) as r:
        status, pdf_head = r.status, r.read(8)
    check("PDF 可下载", status == 200 and pdf_head.startswith(b"%PDF-"))

    # 重复提交（同一 PDF 内容）
    status, html2 = get("/submit")
    fields2 = dict(fields)
    fields2["_csrf"] = csrf_of(html2)
    fields2["title"] = title + "（重复）"
    status, html2, _ = post_multipart("/submit", fields2, ("pdf", "dup.pdf", pdf_bytes))
    check("重复 PDF 被拒绝", status == 409 and "已提交过" in html2, f"status={status}")

    # 缺少 CSRF
    status, html3, _ = post_multipart("/submit", {k: v for k, v in fields.items() if k != "_csrf"},
                                      ("pdf", "x.pdf", pdf_bytes + b"x"))
    check("缺少 CSRF 被拒绝", status == 400, f"status={status}")

    # ---- 后台 ----
    status, page = get("/admin")
    check("未登录访问后台 403", status == 403)
    status, page = get("/admin/login")
    login_token = csrf_of(page)
    status, page, _ = post_form("/admin/login", {"_csrf": login_token, "password": "wrong-pass"})
    check("错误口令被拒绝", status == 401, f"status={status}")
    status, page = get("/admin/login")
    login_token = csrf_of(page)
    status, page, _ = post_form("/admin/login", {"_csrf": login_token, "password": ADMIN_PASSWORD})
    check("正确口令登录成功", status == 200 and "管理后台" in page)
    admin_token = csrf_of(page)

    status, page, _ = post_form(f"/admin/paper/{identifier}/toggle", {"_csrf": admin_token})
    check("下架成功", status == 200 and "已下架" in page)
    try:
        st, _ = get(f"/abs/{identifier}")
        hidden_ok = st == 404
    except urllib.error.HTTPError as e:
        hidden_ok = e.code == 404
    check("下架后公开页 404", hidden_ok)

    status, page, _ = post_form(f"/admin/paper/{identifier}/toggle", {"_csrf": admin_token})
    check("恢复成功", status == 200 and "重新公开" in page)
    st, page = get(f"/abs/{identifier}")
    check("恢复后公开页 200", st == 200)

    status, page, _ = post_form(f"/admin/paper/{identifier}/delete", {"_csrf": admin_token})
    check("删除成功", status == 200 and "彻底删除" in page)
    try:
        st, _ = get(f"/abs/{identifier}")
        deleted_ok = st == 404
    except urllib.error.HTTPError as e:
        deleted_ok = e.code == 404
    check("删除后 404", deleted_ok)

print()
if failures:
    print("失败项：", failures)
    sys.exit(1)
print("全部端到端测试通过。")
