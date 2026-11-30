"""Konfigurasi dari variabel lingkungan."""
import ipaddress
import os
from dataclasses import dataclass, field


def _num(env, key, default, lo, hi):
    """Bilangan bulat dari lingkungan; nilai kosong, bukan angka, atau di luar batas memakai nilai bawaan."""
    try:
        v = int(str(env.get(key, "")).strip())
    except ValueError:
        return default
    return v if lo <= v <= hi else default


@dataclass
class Config:
    dms_dir: str = "/dms"
    mail_dir: str = "/var/mail"
    data_dir: str = "/data"
    usage_report: str = "/var/usage/usage-report.tsv"
    domain: str = "bengkayangkab.go.id"
    default_quota_mb: int = 50
    bind: str = "0.0.0.0"
    port: int = 8080
    trusted_proxy: str = "172.28.0.0/24"
    webmail_url: str = ""          # tautan "Cek Email" di halaman Kelola (kosong = tanpa tautan)
    holdq_dir: str = "/holdq"      # req/ (panel menulis) dan out/ (laporan dari mailserver)
    mail_log: str = "/var/log/mail/mail.log"
    idle_timeout: int = 1200       # 20 menit diam
    absolute_timeout: int = 28800  # 8 jam sejak login
    enroll_ttl: int = 900          # masa berlaku pendaftaran 2FA yang belum selesai (15 menit)
    audit_retention_days: int = 365  # 0 = tidak pernah dipangkas
    trust_days: int = 30           # masa perangkat tepercaya (lewati 2FA); 0 = fitur mati
    auto_suspend: bool = True       # AUTO_SUSPEND_ENABLED
    as_per_hour: int = 100          # penerima per jam (0 = batas mati)
    as_per_day: int = 500           # penerima per 24 jam (0 = batas mati)
    as_max_rcpt: int = 0            # penerima per surel (0 = mati)
    as_action: str = "hold"         # hold | suspend
    as_exempt: tuple = ()           # alamat yang dikecualikan
    pensiun_dir: str = "/pensiun"  # status.tsv untuk ringkasan bulanan (ditulis panel)
    mailops_dir: str = "/mailops"  # req/ (panel menulis) dan out/ (laporan arsip dan pembersihan)
    lastlogin_file: str = "/var/usage/last-login.tsv"
    pensiun_warn_months: int = 3          # PENSIUN_WARN_MONTHS: jendela "pensiun segera"
    pensiun_contract_warn_days: int = 60  # PENSIUN_CONTRACT_WARN_DAYS: jendela "kontrak segera"
    pensiun_convention: str = "akhir_bulan"  # PENSIUN_CONVENTION: akhir_bulan | tanggal_lahir
    inactive_days: int = 180              # INACTIVE_DAYS: batas "Tidak aktif"
    purge_enabled: bool = True            # MAILBOX_PURGE_ENABLED
    purge_grace_days: int = 30            # MAILBOX_PURGE_GRACE_DAYS
    max_body: int = 16384
    quota_min_mb: int = 10
    quota_max_mb: int = 102400
    secure_cookie: bool = True
    static_dir: str = field(default_factory=lambda: os.path.join(os.path.dirname(__file__), "static"))

    def proxy_net(self):
        return ipaddress.ip_network(self.trusted_proxy, strict=False)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        c = cls()
        c.dms_dir = env.get("ADMIN_DMS_DIR", c.dms_dir)
        c.mail_dir = env.get("ADMIN_MAIL_DIR", c.mail_dir)
        c.data_dir = env.get("ADMIN_DATA_DIR", c.data_dir)
        c.usage_report = env.get("ADMIN_USAGE_REPORT", c.usage_report)
        c.domain = env.get("ALLOWED_DOMAIN", c.domain).strip().lower()
        c.default_quota_mb = int(env.get("DEFAULT_QUOTA_MB", c.default_quota_mb))
        c.bind = env.get("ADMIN_BIND", c.bind)
        c.port = int(env.get("PORT", c.port))
        c.trusted_proxy = env.get("TRUSTED_PROXY", c.trusted_proxy)
        c.webmail_url = env.get("ADMIN_WEBMAIL_URL", c.webmail_url).strip()
        c.holdq_dir = env.get("ADMIN_HOLDQ_DIR", c.holdq_dir)
        c.mail_log = env.get("ADMIN_MAIL_LOG", c.mail_log)
        c.pensiun_dir = env.get("ADMIN_PENSIUN_DIR", c.pensiun_dir)
        c.mailops_dir = env.get("ADMIN_MAILOPS_DIR", c.mailops_dir)
        c.lastlogin_file = env.get("ADMIN_LASTLOGIN_FILE", c.lastlogin_file)
        c.pensiun_warn_months = _num(env, "PENSIUN_WARN_MONTHS", c.pensiun_warn_months, 1, 24)
        c.pensiun_contract_warn_days = _num(env, "PENSIUN_CONTRACT_WARN_DAYS", c.pensiun_contract_warn_days, 1, 365)
        conv = str(env.get("PENSIUN_CONVENTION", "")).strip().lower()
        c.pensiun_convention = conv if conv in ("akhir_bulan", "tanggal_lahir") else c.pensiun_convention
        c.inactive_days = _num(env, "INACTIVE_DAYS", c.inactive_days, 1, 3650)
        c.purge_enabled = str(env.get("MAILBOX_PURGE_ENABLED", "1")).strip() != "0"
        c.purge_grace_days = _num(env, "MAILBOX_PURGE_GRACE_DAYS", c.purge_grace_days, 0, 3650)
        c.idle_timeout = _num(env, "ADMIN_SESSION_IDLE_MIN", c.idle_timeout // 60, 1, 24 * 60) * 60
        c.absolute_timeout = _num(env, "ADMIN_SESSION_MAX_HOURS", c.absolute_timeout // 3600, 1, 72) * 3600
        c.enroll_ttl = _num(env, "ADMIN_ENROLL_MINUTES", c.enroll_ttl // 60, 1, 120) * 60
        c.audit_retention_days = _num(env, "AUDIT_RETENTION_DAYS", c.audit_retention_days, 0, 36500)
        c.trust_days = _num(env, "ADMIN_TRUST_DAYS", c.trust_days, 0, 365)
        c.auto_suspend = str(env.get("AUTO_SUSPEND_ENABLED", "1")).strip() != "0"
        c.as_per_hour = _num(env, "AUTO_SUSPEND_PER_HOUR", c.as_per_hour, 0, 10**9)
        c.as_per_day = _num(env, "AUTO_SUSPEND_PER_DAY", c.as_per_day, 0, 10**9)
        c.as_max_rcpt = _num(env, "AUTO_SUSPEND_MAX_RCPT_PER_MSG", c.as_max_rcpt, 0, 10**9)
        act = str(env.get("AUTO_SUSPEND_ACTION", "hold")).strip().lower()
        c.as_action = act if act in ("hold", "suspend") else "hold"
        c.as_exempt = tuple(x for x in (t.strip().lower() for t in str(env.get("AUTO_SUSPEND_EXEMPT", "")).split(",")) if x)
        return c
