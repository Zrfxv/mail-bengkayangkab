"""Caddyfile harus valid dengan ADMIN_BASIC_HASH seperti yang dikirim Docker Compose."""
import json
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


@unittest.skipUnless(os.path.isfile(CADDY) and os.access(CADDY, os.X_OK), "binary caddy tidak ada")
class AdminLimitsAndLogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, XDG_DATA_HOME="/tmp", XDG_CONFIG_HOME="/tmp", MAIL_HOSTNAME="mail.example.id",
                   DOMAIN="example.id", ADMIN_HOSTNAME="admin.example.id", CADDY_TLS="internal")
        env.pop("ADMIN_BASIC_HASH", None)
        r = subprocess.run([CADDY, "adapt", "--config", os.path.join(ROOT, "config/caddy/Caddyfile"),
                            "--adapter", "caddyfile"], env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-400:]
        cls.cfg = json.loads(r.stdout)

    def test_import_path_has_larger_limit_only_there(self):
        found = {}

        def walk(o):
            if isinstance(o, dict):
                hs = o.get("handle")
                if isinstance(hs, list) and any(h.get("handler") == "request_body" and h.get("max_size") in (64000, 600000)
                                                for h in hs if isinstance(h, dict)):
                    size = [h["max_size"] for h in hs if h.get("handler") == "request_body"][0]
                    found[size] = json.dumps(o.get("match"))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(self.cfg["apps"]["http"]["servers"])
        self.assertEqual(set(found), {64000, 600000}, found)
        self.assertIn("/pensiun/import", found[600000])
        self.assertNotIn('"not"', found[600000])
        self.assertIn('"not"', found[64000])  # semua jalur lain tetap 64KB
        self.assertIn("/pensiun/import", found[64000])
        self.assertGreater(600000, 512 * 1024 + 8192)  # cukup untuk IMPORT_MAX + pembatas multipart

    def test_admin_access_log_drops_search_query_and_referer(self):
        logs = self.cfg["logging"]["logs"]
        hits = [l["encoder"]["fields"] for l in logs.values() if "request>uri" in json.dumps(l.get("encoder", {}).get("fields", {}))]
        self.assertTrue(hits)
        f = hits[0]
        self.assertEqual(f["request>uri"]["filter"], "query")
        self.assertIn({"type": "delete", "parameter": "q"}, f["request>uri"]["actions"])
        self.assertEqual(f["request>headers>Referer"]["filter"], "delete")


if __name__ == "__main__":
    unittest.main()
