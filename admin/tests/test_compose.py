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

    def test_new_env_vars_documented_with_defaults(self):
        for var, default in (("ALERTS_ENABLED", "1"), ("ALERT_DISK_PERCENT", "85"), ("ALERT_CERT_DAYS", "14"),
                             ("ALERT_BACKUP_MAX_HOURS", "48"), ("ALERT_REPEAT_HOURS", "24")):
            self.assertRegex(ENV_EXAMPLE, r"(?m)^%s=%s$" % (var, default))
            self.assertIn("${%s:-%s}" % (var, default), COMPOSE)


if __name__ == "__main__":
    unittest.main()
