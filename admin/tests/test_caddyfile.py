"""Caddyfile harus valid dengan ADMIN_BASIC_HASH seperti yang dikirim Docker Compose."""
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CADDY = os.environ.get("CADDY_BIN") or shutil.which("caddy") or os.path.join(ROOT, "..", ".scratch", "caddy")
HASH = "$2a$14$5GbxkA9ZkpkdJ.0OpAZML.6g4135ixLS.CUb5IqOnCSFWuokwhjmG"


class ComposeDefaultTest(unittest.TestCase):
    def test_compose_never_passes_empty_hash(self):
        with open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8") as f:
            m = re.search(r"ADMIN_BASIC_HASH: \$\{ADMIN_BASIC_HASH:-([^}]*)\}", f.read())
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "nonaktif")  # ':-' juga mengganti nilai kosong dari .env


@unittest.skipUnless(os.path.isfile(CADDY) and os.access(CADDY, os.X_OK), "binary caddy tidak ada")
class CaddyValidateTest(unittest.TestCase):
    def validate(self, hash_value):
        env = dict(os.environ, XDG_DATA_HOME="/tmp", XDG_CONFIG_HOME="/tmp", MAIL_HOSTNAME="mail.example.id",
                   DOMAIN="example.id", ADMIN_HOSTNAME="admin.example.id", CADDY_TLS="internal")
        env.pop("ADMIN_BASIC_HASH", None)
        if hash_value is not None:
            env["ADMIN_BASIC_HASH"] = hash_value
        return subprocess.run([CADDY, "validate", "--config", os.path.join(ROOT, "config/caddy/Caddyfile"),
                               "--adapter", "caddyfile"], env=env, capture_output=True, text=True, timeout=60)

    def test_unset_sentinel_and_real_hash(self):
        for v in (None, "nonaktif", HASH):
            r = self.validate(v)
            self.assertEqual(r.returncode, 0, (v, r.stderr[-400:]))


if __name__ == "__main__":
    unittest.main()
