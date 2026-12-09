"""Unit tests for tools/manual.py: the dealer manual (docs/driver-manual.md) rendered as the Documentation tab.

Not ported: Apple TV's manual is hand-written HTML. The rendering stays inside the subset the tab may use
(tools/check_doc_tabs.py checks the result again in the build), and refuses what it cannot show.

Run: python3 -B -m unittest discover -s tools/tests -v
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)

import manual  # noqa: E402


def refused(text):
    try:
        manual.render(text)
    except manual.ManualError as error:
        return error
    raise AssertionError("not refused: %r" % text)


class RenderTest(unittest.TestCase):
    def test_a_page_with_a_title_sections_lists_and_the_changelog_marker_at_the_bottom(self):
        page = manual.render(
            "# Demo\n\nA subtitle.\n\n## Setup\n\n1. first\n2. second\n\n## Limits\n\n- one\n- two\n"
            "  continued\n\n### Detail\n\nText with `code`, **bold**, *italic* and a [link](https://example.com/a?b=1&c=2).\n"
        )
        self.assertIn("<title>Series X Media Source (community) - documentation</title>", page)
        self.assertIn("<h1>Demo</h1>\n" + '<p class="subtitle">A subtitle.</p>', page)
        self.assertIn('<h2 id="setup">Setup</h2>', page)
        self.assertIn("<ol>\n<li>first</li>\n<li>second</li>\n</ol>", page)
        self.assertIn("<li>two continued</li>", page)
        self.assertIn('<h3 id="detail">Detail</h3>', page)
        self.assertIn(
            '<p>Text with <code>code</code>, <b>bold</b>, <i>italic</i> and a <a href="https://example.com/a?b=1&amp;c=2">link</a>.</p>',
            page,
        )
        self.assertEqual(page.count("<!-- CHANGELOG -->"), 1)
        self.assertEqual(
            len(re.findall(r"^<!-- CHANGELOG -->$", page, re.M)), 1, "on a line of its own, as build.sh wants"
        )
        self.assertLess(page.index("Detail"), page.index("<!-- CHANGELOG -->"))

    def test_text_is_escaped_and_non_ascii_becomes_a_reference(self):
        page = manual.render('# T\n\nR&D <3 café "quoted"\n')
        self.assertIn("R&amp;D &lt;3 caf&#233; &quot;quoted&quot;", page)
        self.assertTrue(page.isascii())

    def test_toc_lists_the_h2s_and_checks_the_anchors(self):
        page = manual.render("# T\n\n[TOC]\n\n## One\n\nsee [two](#two)\n\n## Two\n\ntext\n")
        self.assertIn('<ol class="toc">\n<li><a href="#one">One</a></li>\n<li><a href="#two">Two</a></li>\n</ol>', page)
        self.assertIn("a link names #nowhere", refused("# T\n\n## One\n\n[x](#nowhere)\n").message)

    def test_tables_and_notes(self):
        page = manual.render("# T\n\n> Keep a backup.\n> Then update.\n\n| A | B |\n| --- | --- |\n| 1 | `x` |\n")
        self.assertIn('<div class="note">Keep a backup. Then update.</div>', page)
        self.assertIn("<tr><th>A</th><th>B</th></tr>\n<tr><td>1</td><td><code>x</code></td></tr>", page)
        self.assertIn("a table row has 1 cells", refused("# T\n\n| A | B |\n| - | - |\n| 1 |\n").message)

    def test_images_are_relative_paths_inside_www(self):
        self.assertIn('<img src="images/a.png" alt="alt">', manual.render("# T\n\n![alt](images/a.png)\n"))
        for target in ("https://example.com/a.png", "/a.png", "../a.png", "images//a.png", "file:a.png"):
            with self.subTest(target=target):
                refused("# T\n\n![alt](%s)\n" % target)

    def test_what_the_tab_must_not_run_or_reach_is_refused(self):
        for text, reason in (
            ("# T\n\n<script>alert(1)</script>\n", "no HTML"),
            ("# T\n\n<b>x</b>\n", "no HTML"),
            ("# T\n\n[x](javascript:alert(1))\n", "http, https or mailto"),
            ("# T\n\n[x](data:text/html,x)\n", "http, https or mailto"),
            ("# T\n\n[x](other.md)\n", "an http(s) or mailto address or a #anchor"),
            ("# T\n\n```\ncode\n```\n", "no fenced code blocks"),
            ("# T\n\n- a\n  - nested\n", "no nested lists"),
            ("# T\n\n`open\n", "unclosed `code`"),
            ("# T\n\n**open\n", "unclosed **bold**"),
            ("No title\n", "starts with a # title"),
            ("# One\n\n# Two\n", "one # title only"),
            ("# T\n\n## Same\n\n## Same\n", "two headings give the anchor"),
        ):
            with self.subTest(text=text):
                self.assertIn(reason, refused(text).message)

    def test_an_error_names_its_line(self):
        self.assertEqual(refused("# T\n\nfine\n\n<div>x</div>\n").line, 5)

    def test_comments_for_the_authors_never_reach_the_page(self):
        page = manual.render("# T\n\n<!-- a note to the author -->\n\ntext\n")
        self.assertNotIn("note to the author", page)


class MainTest(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, "-I", os.path.join(TOOLS, "manual.py"), *args], capture_output=True, text=True
        )

    def test_the_committed_manual_renders_and_passes_the_doc_tabs_check(self):
        path = os.path.join(ROOT, "docs", "driver-manual.md")
        if not os.path.isfile(path):
            self.skipTest("docs/driver-manual.md is not in this checkout")
        done = self.run_tool("--file", path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.count("<!-- CHANGELOG -->"), 1)
        with tempfile.TemporaryDirectory() as tmp:
            page = os.path.join(tmp, "documentation.html")
            with open(page, "w", encoding="utf-8") as handle:
                handle.write(done.stdout)
            checked = subprocess.run(
                [sys.executable, "-I", os.path.join(TOOLS, "check_doc_tabs.py"), page], capture_output=True, text=True
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_a_problem_is_one_line_and_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("# T\n\n<b>x</b>\n")
            done = self.run_tool("--file", path)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, "")
        self.assertRegex(done.stderr, r":3: no HTML in the manual")

    def test_a_missing_file_is_exit_1(self):
        self.assertEqual(self.run_tool("--file", "/nonexistent/manual.md").returncode, 1)


if __name__ == "__main__":
    unittest.main()
