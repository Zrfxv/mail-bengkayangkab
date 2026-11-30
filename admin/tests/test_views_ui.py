import os
import tempfile
import unittest
from unittest import mock

from app import views


class UiMarkupTest(unittest.TestCase):
    def test_header_has_accessible_drawer_toggle(self):
        ctx = {"user": "a", "role": "superadmin", "csrf": "x", "flash": []}
        html = views.page("T", "", ctx)
        self.assertIn('data-nav-toggle aria-expanded="false" aria-controls="navdrawer"', html)
        self.assertIn('id="navdrawer"', html)
        self.assertNotIn("<script>", html)
        # Sebelum masuk hanya ada tombol Tema: tanpa hamburger dan laci
        out = views.page("T", "", {"flash": []})
        self.assertNotIn("data-nav-toggle", out)
        self.assertIn("data-theme-toggle", out)

    def test_restriction_cards_keep_field_names(self):
        ctx = {"user": "a", "role": "superadmin", "csrf": "x", "flash": []}
        a = {"email": "u@x.id", "disabled": False, "send": "allow", "receive": "allow"}
        html = views._restrictions_card(ctx, a, "u@x.id")
        for n in ("receive", "send", "login"):
            self.assertIn('name="%s"' % n, html)
        self.assertIn('class="opt"', html)

    def test_footer_shows_version_from_file_with_fallback(self):
        ctx = {"flash": []}
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "VERSION")
            with open(f, "w") as fh:
                fh.write("1.0.0\n")
            with mock.patch.dict(os.environ, {"ADMIN_VERSION_FILE": f}):
                self.assertIn("Versi 1.0.0", views.page("T", "", ctx))
            with mock.patch.dict(os.environ, {"ADMIN_VERSION_FILE": os.path.join(d, "tidak-ada")}), \
                    mock.patch("os.path.join", side_effect=lambda *a: "/nonexistent/x"):
                self.assertIn("Versi tidak diketahui", views.page("T", "", ctx))

    def test_repo_version_file_and_compose_mount(self):
        root = os.path.join(os.path.dirname(__file__), "..", "..")
        with open(os.path.join(root, "VERSION")) as fh:
            self.assertEqual(fh.read().strip(), "1.1.1")
        with open(os.path.join(root, "docker-compose.yml")) as fh:
            self.assertIn("./VERSION:/srv/VERSION:ro", fh.read())


if __name__ == "__main__":
    unittest.main()
