#!/bin/bash
# Odpalamy RAZ na tymczasowej EC2 (Amazon Linux 2023), potem robimy z niej AMI.
# Uzycie (z katalogu domowego):
#   sudo dnf install -y git
#   git clone https://github.com/lil-mixail/alledrogo.git     # repo prywatne -> login + token tylko do odczytu
#   sudo bash alledrogo/deploy/build_ami.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"

dnf install -y python3.11 python3.11-pip
id alledrogo >/dev/null 2>&1 || useradd --system --create-home --home-dir /opt/alledrogo alledrogo

rm -rf /opt/alledrogo/app
mkdir -p /opt/alledrogo/app
cp -r "$SRC"/. /opt/alledrogo/app/
rm -rf /opt/alledrogo/app/.git          # w obrazie nie trzymamy historii ani tokena

python3.11 -m venv /opt/alledrogo/venv
/opt/alledrogo/venv/bin/pip install --upgrade pip
/opt/alledrogo/venv/bin/pip install -r /opt/alledrogo/app/requirements.txt

# statyki zbieramy przy budowie obrazu (baza nie jest potrzebna)
cd /opt/alledrogo/app
DJANGO_DEBUG=False DJANGO_SECRET_KEY=build DATABASE_URL=sqlite:////tmp/build.db \
  /opt/alledrogo/venv/bin/python manage.py collectstatic --noinput

chown -R alledrogo:alledrogo /opt/alledrogo
install -m 644 deploy/alledrogo.service /etc/systemd/system/alledrogo.service
systemctl daemon-reload

# --- hardening systemu (OS hardening dla L4/L9) ---

# automatyczne aktualizacje bezpieczenstwa
dnf install -y dnf-automatic
sed -i 's/^apply_updates = no/apply_updates = yes/' /etc/dnf/automatic.conf
sed -i 's/^upgrade_type = default/upgrade_type = security/' /etc/dnf/automatic.conf
systemctl enable --now dnf-automatic.timer

# usuniecie zbednych uslug/pakietow, ktorych aplikacja nie uzywa
systemctl disable --now cups.service 2>/dev/null || true
systemctl disable --now avahi-daemon.service 2>/dev/null || true
dnf remove -y cups avahi 2>/dev/null || true

# auditd
dnf install -y audit
cat >> /etc/audit/rules.d/hardening.rules << 'RULES'
-w /etc/passwd -p wa -k identity
-w /etc/shadow -p wa -k identity
-w /etc/group -p wa -k identity
-w /etc/sudoers -p wa -k scope
-w /etc/crontab -p wa -k cron
-w /var/spool/cron/ -p wa -k cron
RULES
systemctl enable --now auditd

# sysctl: wylaczenie przekierowan ICMP, wlaczenie rp_filter
cat > /etc/sysctl.d/99-hardening.conf << 'SYSCTL'
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
fs.protected_fifos = 2
fs.protected_regular = 2
kernel.kptr_restrict = 2
kernel.sysrq = 0
kernel.yama.ptrace_scope = 1
kernel.perf_event_paranoid = 3
net.core.bpf_jit_harden = 2
net.ipv4.conf.all.log_martians = 1
net.ipv4.conf.default.log_martians = 1
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
SYSCTL
sysctl --system

# dodatkowe hardenowanie SSH (przyda sie gdyby trzeba bylo awaryjnie wlaczyc z powrotem)
mkdir -p /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/99-hardening.conf << "SSHCFG"
AllowTcpForwarding no
X11Forwarding no
AllowAgentForwarding no
Compression no
MaxAuthTries 3
MaxSessions 2
ClientAliveCountMax 2
TCPKeepAlive no
LogLevel VERBOSE
SSHCFG


# uprawnienia do plikow systemowych
chmod 644 /etc/passwd
chmod 640 /etc/shadow
# na Amazon Linux 2023 cron nie jest domyslnie zainstalowany, wiec tych plikow i katalogow moze nie byc
# (bez tego warunku find/chmod konczy sie bledem i przez set -e caly build AMI sie przerywa)
if [ -f /etc/crontab ]; then chmod 600 /etc/crontab; fi
for d in /etc/cron.d /etc/cron.daily /etc/cron.hourly /etc/cron.weekly /etc/cron.monthly; do
  if [ -d "$d" ]; then chmod 700 "$d"; fi
done

# SSH wylaczony - dostep tylko przez SSM Session Manager (tak jak na stagingu)
systemctl disable sshd   # bez --now: Packer polaczony jest przez SSH, zatrzymanie teraz zerwalaby build; usluga po prostu nie wstanie przy nastepnym boocie AMI

# usluga startuje dopiero z user data (tam powstaje /etc/alledrogo.env)
rm -rf "$SRC"
echo "Gotowe. Teraz: EC2 -> Actions -> Image and templates -> Create image"
