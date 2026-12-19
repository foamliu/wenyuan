#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""先论空间 · 用户登录路由（最小实现）

挂在主应用上：
    from user_routes import bp as user_bp
    app.register_blueprint(user_bp)

提供：
    GET/POST /login    登录
    POST     /logout   登出
    GET      /account  当前账号信息
"""
import time

from flask import (Blueprint, flash, redirect, render_template, request,
                   session, url_for)

import users

bp = Blueprint("user_auth", __name__)

_LOGIN_FAILS = {}
MAX_FAILS = 8
FAIL_WINDOW = 600


def current_user():
    """返回当前登录用户 dict 或 None。供模板与其它路由复用。"""
    uid = session.get("user_id")
    if not uid:
        return None
    return users.get_user(uid)


def _too_many(ip):
    now = time.time()
    hits = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < FAIL_WINDOW]
    _LOGIN_FAILS[ip] = hits
    return len(hits) >= MAX_FAILS


def _record_fail(ip):
    _LOGIN_FAILS.setdefault(ip, []).append(time.time())


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("index"))

    if request.method == "POST":
        ip = request.remote_addr or "-"
        if _too_many(ip):
            flash("尝试次数过多，请 10 分钟后再试。", "error")
            return render_template("login.html"), 429

        email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""

        if request.form.get("website"):
            flash("请求被拒绝。", "error")
            return render_template("login.html"), 400

        user = users.authenticate(email, password)
        if user:
            session.clear()
            session["user_id"] = user["id"]
            session["user_email"] = user["email"]
            session["user_name"] = user["name"]
            session.permanent = True
            _LOGIN_FAILS.pop(ip, None)
            nxt = request.args.get("next") or ""
            if nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("index"))

        _record_fail(ip)
        flash("邮箱或口令不正确。", "error")
        return render_template("login.html", email=email), 401

    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@bp.route("/account")
def account():
    user = current_user()
    if not user:
        return redirect(url_for("user_auth.login", next=url_for("user_auth.account")))
    return render_template("account.html", user=user)
