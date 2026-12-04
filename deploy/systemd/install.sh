#!/bin/sh
set -eu

app_dir=/opt/contestly
state_dir=/var/lib/contestly
settings_dir=/etc/contestly

if [ "$(id -u)" -ne 0 ] || [ "$(pwd -P)" != "$app_dir" ]; then
    echo "Run as root from $app_dir." >&2
    exit 1
fi

python3 -m venv "$app_dir/.venv"
"$app_dir/.venv/bin/python" -m pip install --no-cache-dir -r requirements.txt

if ! id -u contestly >/dev/null 2>&1; then
    useradd --system --user-group --home-dir "$state_dir" --shell /usr/sbin/nologin contestly
fi
install -d -m 0750 -o contestly -g contestly "$state_dir" "$state_dir/catalogue" "$state_dir/backups"

if [ ! -f "$state_dir/catalogue/contests.json" ]; then
    runuser -u contestly -- cp -R "$app_dir/data/." "$state_dir/catalogue/"
fi

install -d -m 0750 "$settings_dir"
if [ ! -e "$settings_dir/contestly.env" ]; then
    install -m 0640 deploy/systemd/contestly.env.example "$settings_dir/contestly.env"
fi

install -m 0644 deploy/systemd/contestly.service \
    deploy/systemd/contestly-collect.service deploy/systemd/contestly-collect.timer \
    deploy/systemd/contestly-backup.service deploy/systemd/contestly-backup.timer \
    deploy/systemd/contestly-monitor.service deploy/systemd/contestly-monitor.timer \
    deploy/systemd/batchwatch-monitor.service deploy/systemd/batchwatch-monitor.timer \
    /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now contestly.service
