#!/bin/sh
# Run only in a freshly installed Debian target.
set -eu
cd /opt/mango-nas
test -s image.tar.gz
chmod 755 /opt/mango-nas
chmod 644 compose.yaml
sha256sum -c image.sha256
for pkg in docker.io docker-compose python3 smartmontools mdadm samba nfs-kernel-server openssh-server; do
    test "$(dpkg-query -W -f='${db:Status-Status}' "$pkg")" = installed
done
systemctl disable smbd nmbd nfs-server
install -m 644 installer/mango-*.service installer/mango-*.timer /etc/systemd/system/
python3 hostctl.py setup
systemctl enable docker.service mango-first.service mango-agent.timer
cat >> /etc/motd <<'MESSAGE'

Mango NAS 0.2.1 Preview | Debian 13 amd64
  sudo systemctl status mango-first
  cd /opt/mango-nas && sudo docker compose exec web python manage.py admin
  SSH tunnel from PC: ssh -L 18440:127.0.0.1:18440 USER@SERVER
  Open http://127.0.0.1:18440 in your browser.
MESSAGE
