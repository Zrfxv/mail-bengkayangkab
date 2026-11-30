import unittest

from app import views


class UiMarkupTest(unittest.TestCase):
    def test_header_has_accessible_drawer_toggle(self):
        ctx = {"user": "a", "role": "superadmin", "csrf": "x", "flash": []}
        html = views.page("T", "", ctx)
        self.assertIn('data-nav-toggle aria-expanded="false" aria-controls="navdrawer"', html)
        self.assertIn('id="navdrawer"', html)
        self.assertNotIn("<script>", html)

    def test_restriction_cards_keep_field_names(self):
        ctx = {"user": "a", "role": "superadmin", "csrf": "x", "flash": []}
        a = {"email": "u@x.id", "disabled": False, "send": "allow", "receive": "allow"}
        html = views._restrictions_card(ctx, a, "u@x.id")
        for n in ("receive", "send", "login"):
            self.assertIn('name="%s"' % n, html)
        self.assertIn('class="opt"', html)


if __name__ == "__main__":
    unittest.main()
