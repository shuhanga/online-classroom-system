#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/classroom_system"
DATA_DIR="/opt/classroom/data"
SERVICE_NAME="classroom"
PORT="10003"
REPO_URL="https://github.com/shuhanga/online-classroom-system.git"

if [[ "${EUID}" -ne 0 ]]; then
  echo "请使用 sudo 运行：sudo bash deploy/install_ubuntu.sh"
  exit 1
fi

if [[ ! -f "app/main.py" || ! -f "requirements.txt" ]]; then
  echo "请在项目根目录运行本脚本（需要看到 app/main.py 和 requirements.txt）。"
  exit 1
fi

echo "[1/7] 安装系统依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y python3 python3-venv python3-pip python3-dev build-essential ca-certificates curl

echo "[2/7] 准备程序目录"
mkdir -p "$APP_DIR" "$DATA_DIR"
if [[ "$(pwd)" != "$APP_DIR" ]]; then
  cp -a . "$APP_DIR/"
fi
cd "$APP_DIR"

echo "[3/7] 创建 Python 虚拟环境并安装依赖"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip wheel
.venv/bin/pip install -r requirements.txt

echo "[4/7] 配置环境变量"
if [[ ! -f .env ]]; then
  SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  read -rp "教师登录账号 [teacher]：" TEACHER_USER
  TEACHER_USER="${TEACHER_USER:-teacher}"
  read -rsp "设置教师登录密码（输入不显示）：" TEACHER_PASS
  echo
  while [[ ${#TEACHER_PASS} -lt 12 ]]; do
    echo "密码至少需要 12 位，请重新设置。"
    read -rsp "教师登录密码：" TEACHER_PASS
    echo
  done
  cat > .env <<EOF
SECRET_KEY=$SECRET
TEACHER_USERNAME=$TEACHER_USER
TEACHER_PASSWORD=$TEACHER_PASS
CLASSROOM_DATA=$DATA_DIR
MAX_UPLOAD_MB=12
COOKIE_SECURE=0
EOF
  chmod 600 .env
else
  echo "检测到已有 .env，保留现有配置。"
fi

echo "[5/7] 创建 systemd 服务"
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=Online Classroom System
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

echo "[6/7] 启动服务并配置防火墙"
systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "$PORT/tcp" comment "Online Classroom"
fi

echo "[7/7] 检查服务状态"
sleep 2
if systemctl is-active --quiet "$SERVICE_NAME"; then
  echo
  echo "部署完成。"
  echo "访问地址：http://服务器IP:$PORT"
  echo "健康检查：http://127.0.0.1:$PORT/health"
  echo "服务状态：systemctl status $SERVICE_NAME"
  echo "查看日志：journalctl -u $SERVICE_NAME -f"
else
  echo "服务启动失败，最近日志如下："
  journalctl -u "$SERVICE_NAME" -n 80 --no-pager || true
  exit 1
fi
