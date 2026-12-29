# 在线课堂答题与作业系统（MVP）

当前版本按已确认的方案实现：
- 一个主教师账户；学生由教师导入账号密码。
- 教师创建课程并生成邀请链接；学生登录后通过链接加入课程。
- 实时发布单选、多选、填空题，可附图片；每题独立倒计时。
- 客观题自动评分，教师可以修改分数和评语。
- 作业支持文字、图片/PDF附件、截止时间；截止后默认禁止提交，教师可在作业批改页开放补交。
- 手机、平板、电脑浏览器适配。

## 本地试运行

需要 Python 3.11 或更新版本。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

设置环境变量后启动（生产环境请使用真正的随机密钥和强密码）：

```bash
export SECRET_KEY='替换为随机长字符串'
export TEACHER_USERNAME='teacher'
export TEACHER_PASSWORD='设置教师强密码'
uvicorn app.main:app --host 0.0.0.0 --port 10003
```

访问 `http://服务器IP:10003`。默认用户名由 `TEACHER_USERNAME` 决定；密码由 `TEACHER_PASSWORD` 决定。首次启动时创建主教师账户。**如果数据库已经创建，之后修改环境变量不会自动重置已有教师密码。**

## 学生导入格式

CSV 或 XLSX，第一行可选表头，列顺序：
1. 学号/登录账号
2. 姓名
3. 初始密码（可选，缺省为 `123456`）

示例 CSV：

```csv
学号,姓名,初始密码
20260001,张三,Abc123456
20260002,李四,Def123456
```

导入后，在课程管理中点击“将全部已导入学生加入课程”。教师将课程邀请链接发给学生；学生必须先登录，再打开邀请链接。

## Ubuntu + 宝塔部署建议

建议独立目录 `/opt/classroom_system`、独立服务端口 `10003`，不要覆盖已有站点。将项目解压到该目录：

```bash
cd /opt/classroom_system
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

创建专用运行用户并准备数据目录：

```bash
useradd --system --home /opt/classroom_system --shell /usr/sbin/nologin classroom
mkdir -p /opt/classroom/data
chown -R classroom:classroom /opt/classroom
```

将 `.env.example` 复制为 `.env` 并修改密钥、教师账号密码。生产环境请使用 systemd 环境文件或受限权限的环境文件，不要把真实密码提交到代码仓库。

`/etc/systemd/system/classroom.service` 示例：

```ini
[Unit]
Description=Online Classroom System
After=network.target

[Service]
Type=simple
User=classroom
Group=classroom
WorkingDirectory=/opt/classroom_system
EnvironmentFile=/opt/classroom_system/.env
Environment=CLASSROOM_DATA=/opt/classroom/data
ExecStart=/opt/classroom_system/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 10003
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

启用服务：

```bash
systemctl daemon-reload
systemctl enable --now classroom
systemctl status classroom
curl http://127.0.0.1:10003/health
```

宝塔 Nginx 新建站点或反向代理，代理目标为 `http://127.0.0.1:10003`。Nginx 配置参考：

```nginx
location / {
    proxy_pass http://127.0.0.1:10003;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 3600;
    client_max_body_size 15m;
}
```

如果使用 HTTPS，请启用 HTTPS 并将 `COOKIE_SECURE=1`。WebSocket 需要保留 Upgrade 相关配置。

## 重要说明 / 下一阶段

这是可启动的第一版 MVP，尚未完成生产环境验收。上线给真实学生使用前建议继续完成：
- 学生账号首次登录改密、密码重置流程和登录限速。
- CSRF 防护、细粒度权限测试、审计日志。
- 更完善的实时课堂状态同步、断线重连和服务器端统一倒计时。
- Excel 成绩导出、作业附件预览、批量下载。
- 数据库备份、文件备份、删除课程/学生的安全流程。
- 上传文件内容检测、配额和防滥用。
- 自动评分规则（填空题同义答案、空格/标点处理）配置。
- 时区设置。目前数据库内部时间按 UTC 存储，页面展示尚未做时区本地化；部署前应统一设置和测试时区。

请先在内网测试，不要直接将未加固的 MVP 暴露到公网。
