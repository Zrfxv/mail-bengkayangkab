"""Konfigurasi dari variabel lingkungan."""
import ipaddress
import os
from dataclasses import dataclass, field


@dataclass
class Config:
    dms_dir: str = "/dms"
    mail_dir: str = "/var/mail"
    data_dir: str = "/data"
    usage_report: str = "/var/usage/usage-report.tsv"
    domain: str = "bengkayangkab.go.id"
    default_quota_mb: int = 1024
    bind: str = "0.0.0.0"
    port: int = 8080
    trusted_proxy: str = "172.28.0.0/24"
    mail_log: str = "/var/log/mail/mail.log"
    idle_timeout: int = 900        # 15 menit
    absolute_timeout: int = 28800  # 8 jam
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
        c.mail_log = env.get("ADMIN_MAIL_LOG", c.mail_log)
        return c
