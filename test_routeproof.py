import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from routeproof import audit

SITE = "https://example.org"


class Tests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write(
            "index.html",
            f'<link rel="canonical" href="{SITE}/"><a href="/docs/#a%20b">Docs</a>',
        )
        self.write(
            "docs/index.html",
            f'<link rel="canonical" href="{SITE}/docs/"><div id="a b"></div><img src="image.jpg">',
        )
        self.write("docs/image.jpg", "")
        self.write("robots.txt", f"Sitemap: {SITE}/sitemap.xml")
        self.write(
            "sitemap.xml",
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{SITE}/</loc></url><url><loc>{SITE}/docs/</loc></url></urlset>',
        )

    def write(self, name: str, text: str) -> None:
        p = self.root / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(text, encoding="utf8")

    def codes(self) -> set[str]:
        issues = audit(self.root, SITE)["findings"]
        assert isinstance(issues, list)
        return {x["code"] for x in issues}

    def test_clean(self) -> None:
        self.assertEqual(self.codes(), set())

    def test_links(self) -> None:
        self.write(
            "index.html",
            '<a href="/docs#lost"></a><a href="/dead"></a><script src="x.js"></script>',
        )
        self.assertEqual(
            self.codes(),
            {
                "canonical",
                "broken-anchor",
                "broken-link",
                "missing-asset",
                "sitemap-target",
                "unlisted",
            },
        )

    def test_island(self) -> None:
        self.write("a.html", '<a href="/b"></a>')
        self.write("b.html", '<a href="/a"></a>')
        self.assertIn("orphan", self.codes())

    def test_hidden(self) -> None:
        self.write(
            "docs/index.html",
            '<meta name="robots" content="noindex,follow"><div id="a b"></div>',
        )
        self.assertEqual(self.codes(), {"sitemap-target"})

    def test_duplicate(self) -> None:
        self.write("docs.html", '<div id="x"></div><div id="x"></div>')
        self.assertTrue({"duplicate-id", "route-collision"} <= self.codes())

    def test_xml(self) -> None:
        self.write("sitemap.xml", "<bad>")
        self.assertEqual(self.codes(), {"invalid-sitemap"})

    def test_cli(self) -> None:
        cmd = [sys.executable, "routeproof.py", str(self.root), "--json", "--origin"]
        for origin, status in [
            (SITE, 0),
            ("https://preview.example.org", 1),
            ("invalid", 2),
        ]:
            r = subprocess.run(
                cmd + [origin], check=False, capture_output=True, text=True
            )
            self.assertEqual(r.returncode, status)
            if status != 2:
                self.assertEqual(json.loads(r.stdout)["pages"], 2)
