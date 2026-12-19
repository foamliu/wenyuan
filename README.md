# 先论空间 · XianLun Preprints

参考 [arXiv.org](https://arxiv.org/) 的中文预印本平台：上传 PDF、按学科浏览、摘要页、全文检索、引用导出与轻量审核后台。

- 线上地址：<http://xianlun.cn/>（旧站「格物化学」保留在 <http://xianlun.cn/chemsim/>）
- 技术栈：Python 3.12 + Flask 3 + SQLite（WAL）+ gunicorn(gthread) + nginx
- 依赖外部命令：`pdfinfo` / `pdftotext`（poppler-utils）用于统计页数与抽取 PDF 全文

## 功能

| 模块 | 说明 |
| --- | --- |
| 首页 | 平台简介、编辑推荐、最新提交、分类统计、最多阅读 |
| 分类浏览 | 14 个学科分类，分页，支持交叉分类归属 |
| 检索 | 标题/作者/摘要/关键词 + PDF 全文（LIKE 多词 AND，按命中权重排序并高亮），可按分类过滤 |
| 摘要页 | 编号、完整元数据、BibTeX 引用、在线预览、下载、同分类推荐 |
| 投稿 | 表单校验、CSRF、蜜罐反垃圾、IP 限流（10 篇/小时）、PDF 头校验、SHA-256 去重、自动编号 `WY-YYYY-NNNN`（也支持投稿人自填编号，兼容 arXiv `2310.08560v2`） |
| 后台 | 口令登录（失败限流）、下架/恢复、推荐、删除、元数据编辑、操作日志 |
| 开放数据 | `/rss.xml`、`/api/papers.json`（支持 `?cat=`、`?q=`） |
| 设计 | 中文衬线排版、响应式、深色模式、打印样式、无障碍焦点态 |

## 目录结构

```
wenyuan/
├─ app.py                 # Flask 应用（路由 / 数据访问 / 投稿 / 后台）
├─ schema.sql             # 表结构（papers / categories / admin_log）
├─ seed.py                # 生成 10 篇示例中文论文（Chrome 无头打印 PDF）
├─ requirements.txt
├─ data/                  # 运行时生成：wenyuan.sqlite3、uploads/、secret_key
├─ static/                # style.css / app.js / submit.js / favicon.svg
├─ templates/             # Jinja2 模板
└─ deploy/
   ├─ wenyuan.service     # systemd 单元（gunicorn 127.0.0.1:8501）
   ├─ nginx-wenyuan.conf  # nginx 站点（默认站点 → 反代；旧站挂 /chemsim/）
   └─ deploy.sh           # 服务器端一键部署脚本
```

## 本地运行

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
WY_ADMIN_PASSWORD=dev ./venv/bin/python app.py
# http://127.0.0.1:8501
```

## 服务器部署（xianlun.cn）

```bash
# 1. 上传代码（本地）
python _tools/ssh_exec.py putdir ./wenyuan /home/liuyang

# 2. 部署（服务器）
cd /home/liuyang/wenyuan
SUDO_PASS='<sudo 密码>' ADMIN_PASSWORD='<后台口令>' \
PIP_INDEX_URL='https://pypi.tuna.tsinghua.edu.cn/simple' bash deploy/deploy.sh

# 3. 生成示例数据（可选，使用本机 Chrome 无头打印 PDF）
WY_DATA_DIR=/home/liuyang/wenyuan/data ./venv/bin/python seed.py --reset

# 4. 回归测试（投稿 / 去重 / 后台审核全链路，16 项断言）
WY_DATA_DIR=/home/liuyang/wenyuan/data ./venv/bin/python test_flow.py

# 5. 重建全文索引（升级文本抽取规则后执行）
WY_DATA_DIR=/home/liuyang/wenyuan/data ./venv/bin/python reindex.py
```

`deploy.sh` 会：建虚拟环境并装依赖 → 初始化数据库 → 安装并重启 systemd 服务 →
把静态资源发布到 `/var/www/wenyuan-static`（nginx 无法穿越 700 权限的家目录）→
备份旧 nginx 配置后写入新站点 → `nginx -t` 通过后 reload。

### 环境变量（systemd 单元内已设置）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WY_DATA_DIR` | `./data` | 数据库、上传文件、secret_key 所在目录 |
| `WY_ADMIN_PASSWORD` | `wenyuan-admin` | 管理后台口令（**部署时必须修改**） |
| `WY_MAX_UPLOAD_MB` | `50` | 单篇 PDF 上限（nginx 侧 `client_max_body_size 64m`） |
| `WY_SECRET_KEY` | 自动生成到 `data/secret_key` | Flask 会话密钥 |
| `WY_SITE_NAME` | `先论空间` | 站点名称 |

## 已部署实例

| 项目 | 值 |
| --- | --- |
| 站点地址 | <http://xianlun.cn/> |
| 旧站（格物化学） | <http://xianlun.cn/chemsim/> |
| 管理后台 | <http://xianlun.cn/admin/login>（口令见部署记录，systemd 中的 `WY_ADMIN_PASSWORD`） |
| 服务名 | `wenyuan.service`（gunicorn 127.0.0.1:8501，2 worker / 4 线程） |
| 数据目录 | `/home/liuyang/wenyuan/data`（SQLite + uploads + secret_key） |
| 代码目录 | `/home/liuyang/wenyuan` |
| 静态资源 | `/var/www/wenyuan-static`（部署时同步） |
| 旧站 nginx 备份 | `/root/chemsim.conf.bak.*` |

## 运维

```bash
sudo systemctl status wenyuan
sudo systemctl restart wenyuan
tail -f /home/liuyang/wenyuan/logs/error.log
sqlite3 /home/liuyang/wenyuan/data/wenyuan.sqlite3 'select identifier,title from papers;'
```

备份：`data/wenyuan.sqlite3` + `data/uploads/` 两个路径即可完整恢复。

## 回滚到旧站

```bash
sudo cp /root/chemsim.conf.bak.<时间戳> /etc/nginx/sites-available/chemsim.conf
sudo ln -sf /etc/nginx/sites-available/chemsim.conf /etc/nginx/sites-enabled/chemsim.conf
sudo rm -f /etc/nginx/sites-enabled/wenyuan.conf
sudo nginx -t && sudo systemctl reload nginx
```

## 说明与限制

- 平台不做同行评议，论文提交即公开；管理员可下架/删除。
- 全文检索基于 SQLite `LIKE`，数据量在数万篇内性能足够；更大规模建议接入 FTS5 trigram 或独立检索引擎。
- PDF 正文抽取依赖 poppler；扫描版 PDF 无可检索文本（元数据检索仍可用）。
- 单机部署，上传文件存放在本地磁盘；如需多机需外置对象存储与共享数据库。
