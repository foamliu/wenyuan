#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""先论空间 · 最小用户系统

设计要点：
- SQLite 单表 users，与现有库同文件，不引入新依赖
- 口令用 pbkdf2_sha256（hashlib / secrets 标准库），每用户独立盐
- 会话复用 Flask session，登录态字段 user_id
- 只做「登录 / 登出 / 会话识别」，不做邮箱验证、找回密码等重流程

CLI 用法（在服务器上执行）：
    python3 users.py create  <email> <password> [--name 昵称] [--admin]
    python3 users.py passwd  <email> <new_password>
    python3 users.py list
    python3 users.py disable <email>
    python3 users.py enable  <email>
"""
import hashlib
import hmac
import os
import secrets
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("WY_DATA_DIR", BASE_DIR / "data")) / "wenyuan.sqlite3"

PBKDF2_ROUNDS = 260_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL DEFAULT '',
    pw_hash       TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    last_login_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
"""


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.executescript(SCHEMA)
    return con


def make_hash(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             bytes.fromhex(salt), PBKDF2_ROUNDS)
    return "pbkdf2_sha256$%d$%s$%s" % (PBKDF2_ROUNDS, salt, dk.hex())


def verify_hash(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


def create_user(email, password, name="", is_admin=False):
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        raise ValueError("邮箱格式无效")
    if len(password or "") < 8:
        raise ValueError("口令至少 8 位")
    con = connect()
    try:
        con.execute(
            "INSERT INTO users(email,name,pw_hash,is_admin,is_active,created_at) "
            "VALUES (?,?,?,?,1,?)",
            (email, name or email.split("@")[0], make_hash(password),
             1 if is_admin else 0, _now()))
        con.commit()
        return con.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]
    finally:
        con.close()


def set_password(email, password):
    if len(password or "") < 8:
        raise ValueError("口令至少 8 位")
    con = connect()
    try:
        cur = con.execute("UPDATE users SET pw_hash=? WHERE email=? COLLATE NOCASE",
                          (make_hash(password), email.strip()))
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def authenticate(email, password):
    """成功返回用户行(dict)，失败返回 None。"""
    con = connect()
    try:
        row = con.execute(
            "SELECT id,email,name,pw_hash,is_admin,is_active FROM users "
            "WHERE email=? COLLATE NOCASE", ((email or "").strip(),)).fetchone()
        if not row or not row[5]:
            return None
        if not verify_hash(password or "", row[3]):
            return None
        con.execute("UPDATE users SET last_login_at=? WHERE id=?", (_now(), row[0]))
        con.commit()
        return {"id": row[0], "email": row[1], "name": row[2],
                "is_admin": bool(row[4])}
    finally:
        con.close()


def get_user(user_id):
    con = connect()
    try:
        row = con.execute(
            "SELECT id,email,name,is_admin,is_active FROM users WHERE id=?",
            (user_id,)).fetchone()
        if not row or not row[4]:
            return None
        return {"id": row[0], "email": row[1], "name": row[2], "is_admin": bool(row[3])}
    finally:
        con.close()


def _cli(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[1]
    try:
        if cmd == "create":
            admin = "--admin" in argv
            name = ""
            if "--name" in argv:
                name = argv[argv.index("--name") + 1]
            uid = create_user(argv[2], argv[3], name, admin)
            print("created id=%d email=%s admin=%s" % (uid, argv[2], admin))
        elif cmd == "passwd":
            n = set_password(argv[2], argv[3])
            print("updated %d row(s)" % n)
        elif cmd == "list":
            con = connect()
            for r in con.execute(
                    "SELECT id,email,name,is_admin,is_active,created_at,last_login_at "
                    "FROM users ORDER BY id"):
                print(r)
            con.close()
        elif cmd in ("disable", "enable"):
            con = connect()
            cur = con.execute("UPDATE users SET is_active=? WHERE email=? COLLATE NOCASE",
                              (0 if cmd == "disable" else 1, argv[2]))
            con.commit()
            con.close()
            print("%s: %d row(s)" % (cmd, cur.rowcount))
        else:
            print("unknown command:", cmd)
            return 1
    except ValueError as ex:
        print("ERROR:", ex)
        return 2
    except sqlite3.IntegrityError:
        print("ERROR: 该邮箱已存在")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
