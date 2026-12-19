#!/usr/bin/env bash
# 文渊预印本 · 服务器端部署脚本（在服务器上以 liuyang 用户运行）
#   SUDO_PASS='...' ADMIN_PASSWORD='...' bash deploy/deploy.sh
set -euo pipefail

APP_DIR="${APP_DIR:-/home/liuyang/wenyuan}"
VENV="$APP_DIR/venv"
SERVICE="wenyuan.service"
NGINX_SITE="/etc/nginx/sites-available/wenyuan.conf"

: "${SUDO_PASS:?need SUDO_PASS}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-wenyuan-$(date +%s)}"

sudo_run() { echo "${SUDO_PASS}" | sudo -S -p '' "$@"; }

echo "==> 1/6 目录准备"
mkdir -p "$APP_DIR/data/uploads" "$APP_DIR/logs"
chmod 700 "$APP_DIR/data"

echo "==> 2/6 Python 虚拟环境与依赖"
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
PIP_ARGS=(-q --disable-pip-version-check --timeout 90 --retries 5)
if [ -n "${PIP_INDEX_URL:-}" ]; then
    PIP_ARGS+=(-i "$PIP_INDEX_URL")
fi
"$VENV/bin/pip" install "${PIP_ARGS[@]}" --upgrade pip >/dev/null || true
"$VENV/bin/pip" install "${PIP_ARGS[@]}" -r "$APP_DIR/requirements.txt"
"$VENV/bin/python" -c "import flask, gunicorn; print('   Flask', flask.__version__, '/ gunicorn', gunicorn.__version__)"

echo "==> 3/6 初始化数据库"
cd "$APP_DIR"
WY_DATA_DIR="$APP_DIR/data" "$VENV/bin/python" -c "import app; print('   DB ready:', app.DB_PATH)"

echo "==> 4/6 安装 systemd 服务"
sed "s|__ADMIN_PASSWORD__|${ADMIN_PASSWORD}|g" "$APP_DIR/deploy/wenyuan.service" > "/tmp/${SERVICE}"
sudo_run install -m 644 "/tmp/${SERVICE}" "/etc/systemd/system/${SERVICE}"
sudo_run systemctl daemon-reload
sudo_run systemctl enable wenyuan.service >/dev/null 2>&1 || true
sudo_run systemctl restart wenyuan.service

echo "==> 5/6 配置 nginx（旧站配置自动备份）"
# 静态资源发布到 /var/www（nginx 无法穿越 700 权限的家目录）
sudo_run mkdir -p /var/www/wenyuan-static
sudo_run cp -a "$APP_DIR/static/." /var/www/wenyuan-static/
sudo_run chown -R root:root /var/www/wenyuan-static
sudo_run chmod -R a+rX /var/www/wenyuan-static

if [ -f /etc/nginx/sites-available/chemsim.conf ]; then
    sudo_run cp /etc/nginx/sites-available/chemsim.conf \
        "/root/chemsim.conf.bak.$(date +%Y%m%d-%H%M%S)"
fi
sudo_run install -m 644 "$APP_DIR/deploy/nginx-wenyuan.conf" "$NGINX_SITE"
sudo_run ln -sf "$NGINX_SITE" /etc/nginx/sites-enabled/wenyuan.conf
sudo_run rm -f /etc/nginx/sites-enabled/chemsim.conf
sudo_run nginx -t
sudo_run systemctl reload nginx

echo "==> 6/6 健康检查"
sleep 2
sudo_run systemctl --no-pager --lines=0 status wenyuan.service | head -5 || true
curl -s -o /dev/null -w '   http://127.0.0.1/ -> %{http_code}\n' http://127.0.0.1/
echo "   管理口令：${ADMIN_PASSWORD}"
