"""Pemeriksaan statis docker-compose.yml (tanpa Docker): port publik, mount ro skrip root, variabel baru."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
COMPOSE = open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8").read()
ENV_EXAMPLE = open(os.path.join(ROOT, ".env.example"), encoding="utf-8").read()


class ComposeTest(unittest.TestCase):
    def test_published_ports_only_allowed(self):
        ports = set(re.findall(r'^\s+- "(\d+):\d+"', COMPOSE, re.M))
        self.assertEqual(ports, {"25", "80", "443", "465", "587", "993"})

    def test_root_scripts_are_read_only_in_admin_container(self):
        # Skrip yang dijalankan root di mailserver tidak boleh bisa ditimpa panel (folder config/dms rw)
        for name in sorted(os.listdir(os.path.join(ROOT, "config", "dms"))):
            if name.endswith((".sh", ".cf")) and name not in ("postfix-send-access.cf", "postfix-receive-access.cf"):
                self.assertIn("./config/dms/%s:/dms/%s:ro" % (name, name), COMPOSE, name)

    def test_alert_and_cert_sync_wiring(self):
        for frag in ("./data/certs:/certs\n", "./data/caddy:/caddy-data:ro", "./backups:/backups:ro",
                     "ALERTS_ENABLED: ${ALERTS_ENABLED:-1}", "ALERT_DISK_PERCENT: ${ALERT_DISK_PERCENT:-85}"):
            self.assertIn(frag, COMPOSE)
        patches = open(os.path.join(ROOT, "config", "dms", "user-patches.sh"), encoding="utf-8").read()
        self.assertIn("cert-sync:60:600", patches)
        self.assertIn("stack-alerts:60:900", patches)
        self.assertIn("pensiun-digest:60:3600", patches)
        self.assertIn("ADMIN_HOSTNAME: ${ADMIN_HOSTNAME:-admin-mail.${DOMAIN}}", COMPOSE[:COMPOSE.index("\n  admin:")])

    def test_new_env_vars_documented_with_defaults(self):
        for var, default in (("ALERTS_ENABLED", "1"), ("ALERT_DISK_PERCENT", "85"), ("ALERT_CERT_DAYS", "14"),
                             ("ALERT_BACKUP_MAX_HOURS", "48"), ("ALERT_REPEAT_HOURS", "24")):
            self.assertRegex(ENV_EXAMPLE, r"(?m)^%s=%s$" % (var, default))
            self.assertIn("${%s:-%s}" % (var, default), COMPOSE)

    def test_mailops_wiring(self):
        # Panel: req rw, out ro, tanpa data/archive dan tanpa data/mailops/state
        for frag in ("./data/mailops/req:/mailops/req\n", "./data/mailops/out:/mailops/out:ro", "./data/pensiun:/pensiun\n",
                     "ADMIN_MAILOPS_DIR: /mailops", "ADMIN_PENSIUN_DIR: /pensiun"):
            self.assertIn(frag, COMPOSE)
        admin = COMPOSE[COMPOSE.index("\n  admin:"):COMPOSE.index("\n  caddy:")]
        admin = "\n".join(l for l in admin.splitlines() if not l.strip().startswith("#"))
        self.assertNotIn("data/archive", admin)
        self.assertNotIn("data/mailops/state", admin)
        self.assertNotIn("./data/mailops:", admin)
        self.assertNotIn("/var/archive", admin)
        # Mailserver: folder kerja dan variabel
        mail = COMPOSE[COMPOSE.index("\n  mailserver:"):COMPOSE.index("\n  roundcube:")]
        for frag in ("./data/mailops:/var/mailops\n", "./data/archive:/var/archive\n", "./data/pensiun:/var/pensiun:ro",
                     "MAILOPS_DOMAIN: ${DOMAIN}", "ARCHIVE_ENCRYPTION: ${ARCHIVE_ENCRYPTION:-auto}",
                     "BACKUP_AGE_RECIPIENT: ${BACKUP_AGE_RECIPIENT:-}", "BACKUP_GPG_RECIPIENT: ${BACKUP_GPG_RECIPIENT:-}",
                     "LASTLOGIN_COLLECT: ${LASTLOGIN_COLLECT:-1}"):
            self.assertIn(frag, mail)
        patches = open(os.path.join(ROOT, "config", "dms", "user-patches.sh"), encoding="utf-8").read()
        self.assertIn("mailops-worker intake", patches)
        self.assertIn("flock -n /var/mailops/state/.lock timeout 7200", patches)
        self.assertIn("chmod 700 /var/mailops/state", patches)

    def test_pensiun_and_purge_env_vars_documented_with_defaults(self):
        for var, default in (("MAILBOX_PURGE_ENABLED", "1"), ("MAILBOX_PURGE_GRACE_DAYS", "30"), ("ARCHIVE_ENCRYPTION", "auto"),
                             ("PENSIUN_WARN_MONTHS", "3"), ("PENSIUN_CONTRACT_WARN_DAYS", "60"),
                             ("PENSIUN_CONVENTION", "akhir_bulan"), ("PENSIUN_DIGEST_ENABLED", "1"), ("PENSIUN_DIGEST_DAY", "1"),
                             ("INACTIVE_DAYS", "180"), ("LASTLOGIN_COLLECT", "1")):
            self.assertRegex(ENV_EXAMPLE, r"(?m)^%s=%s$" % (var, default))
            self.assertIn("${%s:-%s}" % (var, default), COMPOSE)


if __name__ == "__main__":
    unittest.main()
