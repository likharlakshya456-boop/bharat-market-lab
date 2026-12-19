import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class TestGoogleSignInUi(unittest.TestCase):
    def test_auth_js_widget_contract(self):
        js = (WEB / "auth.js").read_text()
        self.assertIn("/api/auth/config", js)
        self.assertIn("/api/auth/me", js)
        self.assertIn("/api/auth/google", js)
        self.assertIn("/api/auth/logout", js)
        self.assertIn("https://accounts.google.com/gsi/client", js)
        self.assertIn("data-auth-slot", js)
        # signed-out visitors stay on landing; a successful sign-in lands on the terminal
        self.assertIn('location.assign("/terminal.html")', js)
        self.assertNotIn("location.reload()", js.split("function chip")[0])

    def test_landing_and_terminal_mount_the_widget(self):
        for name in ("landing.html", "terminal.html"):
            html = (WEB / name).read_text()
            self.assertIn("data-auth-slot", html, name)
            self.assertIn('/auth.js', html, name)

    def test_terminal_mirror_carries_the_widget(self):
        self.assertEqual((WEB / "index.html").read_text(), (WEB / "terminal.html").read_text())

    def test_csp_allows_google_identity_services(self):
        headers = (ROOT / "_headers").read_text()
        csp = [l for l in headers.splitlines() if "Content-Security-Policy" in l][0]
        self.assertIn("https://accounts.google.com", csp)
        self.assertIn("frame-src https://accounts.google.com", csp)
        self.assertIn("lh3.googleusercontent.com", csp)  # avatars


if __name__ == "__main__":
    unittest.main()
