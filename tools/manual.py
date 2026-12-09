#!/usr/bin/env python3
"""Render the dealer manual, docs/driver-manual.md, as the driver's Documentation tab.

Not ported: Apple TV's manual is hand-written HTML kept in its driver's www/. Here the manual is
Markdown that reads on GitHub and in Composer from one source, and tools/build.sh renders it into
the staged www/documentation.html with the changelog marker (`<!-- CHANGELOG -->`, replaced by
tools/changelog.py's fragment, docs/changelog-design.md section 3) at the bottom.

Usage: tools/manual.py [--file docs/driver-manual.md] [--name "Series X Media Source (community)"]
Prints the page on stdout. Exit 0, or 1 with one "file:line: reason" line a problem.

The Markdown subset (anything else is refused rather than guessed at, since the tab is shown in an
embedded Internet Explorer control and must stay static, tools/check_doc_tabs.py):
  # Title              the page's h1; the paragraphs up to the first ## are its subtitle
  ## Heading, ### Heading   h2 and h3 with an id from the text; [TOC] on a line of its own lists the h2s
  paragraphs, "- " and "* " bullets, "1. " numbered lists (one level), "> " notes, pipe tables
  **bold**, *italic*, `code`, [text](https://...), [text](mailto:...), [text](#anchor),
  ![alt](images/file.png) (a relative path inside www/)
No raw HTML, no fenced code blocks, no nested lists, no other link targets.
Standard library only.
"""

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FILE = os.path.join("docs", "driver-manual.md")
DEFAULT_NAME = "Series X Media Source (community)"
CHANGELOG_MARKER = "<!-- CHANGELOG -->"

STYLE = """body { font-family: "Segoe UI", Arial, Helvetica, sans-serif; font-size: 14px;
  line-height: 1.45; color: #222; background: #fff; margin: 16px 24px; max-width: 900px; }
h1 { font-size: 22px; margin: 0 0 4px 0; }
h2 { font-size: 17px; margin: 26px 0 8px 0; padding-bottom: 3px; border-bottom: 1px solid #c8c8c8; }
h3 { font-size: 15px; margin: 18px 0 6px 0; }
p { margin: 8px 0; }
ul, ol { margin: 6px 0 10px 0; }
li { margin: 3px 0; }
table { border-collapse: collapse; margin: 10px 0 16px 0; }
th, td { border: 1px solid #b8b8b8; padding: 4px 8px; vertical-align: top; text-align: left; }
th { background: #ececec; }
code { font-family: Consolas, "Courier New", monospace; font-size: 13px; background: #f2f2f2; padding: 0 3px; }
img { max-width: 100%; }
.note { background: #f6f6ea; border: 1px solid #d8d8c0; padding: 6px 10px; margin: 10px 0; }
.subtitle { color: #555; margin: 0 0 14px 0; }
.toc li { margin: 2px 0; }"""

LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]*)\)")
ORDERED_RE = re.compile(r"(\d{1,3})[.)] +(.*)")
BULLET_RE = re.compile(r"[-*] +(.*)")
TABLE_SEPARATOR_RE = re.compile(r"\|? *:?-{1,}:? *(\| *:?-{1,}:? *)*\|?")
SAFE_SCHEMES = ("http", "https", "mailto")


class ManualError(Exception):
    def __init__(self, line, message):
        super().__init__(message)
        self.line = line
        self.message = message


def escape(text):
    """text for HTML: & < > and both quotes as references, every non-ASCII character as &#N;."""
    for char, reference in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;"), ("'", "&#39;")):
        text = text.replace(char, reference)
    return text.encode("ascii", "xmlcharrefreplace").decode("ascii")


def slug(text):
    text = re.sub(r"[`*_]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "section"


def check_target(target, image, line):
    if image:
        parts = target.split("/")
        if (
            re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target)
            or target.startswith(("/", "\\"))
            or ".." in parts
            or "" in parts
        ):
            raise ManualError(line, "an image must be a relative path inside www/, not %r" % target)
        return
    scheme = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):", target)
    if scheme:
        if scheme.group(1).lower() not in SAFE_SCHEMES:
            raise ManualError(line, "a link may use http, https or mailto only, not %r" % target)
    elif not target.startswith("#") or len(target) < 2:
        raise ManualError(line, "a link is an http(s) or mailto address or a #anchor of this page, not %r" % target)


def inline(text, line):
    """One run of text as HTML: `code`, **bold**, *italic*, links and images; everything else escaped."""
    if re.search(r"<[A-Za-z/!]", text):
        raise ManualError(line, "no HTML in the manual: write Markdown")
    out, index = [], 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text) and not text[index + 1].isalnum():
            out.append(escape(text[index + 1]))
            index += 2
        elif char == "`":
            end = text.find("`", index + 1)
            if end < 0:
                raise ManualError(line, "unclosed `code`: a backtick with no partner")
            out.append("<code>%s</code>" % escape(text[index + 1 : end]))
            index = end + 1
        elif text.startswith("**", index):
            end = text.find("**", index + 2)
            if end < 0:
                raise ManualError(line, "unclosed **bold**")
            out.append("<b>%s</b>" % inline(text[index + 2 : end], line))
            index = end + 2
        elif char == "*" and not text[index + 1 : index + 2].isspace():
            end = text.find("*", index + 1)
            if end < 0:
                raise ManualError(line, "unclosed *italic*")
            out.append("<i>%s</i>" % inline(text[index + 1 : end], line))
            index = end + 1
        elif char in "[!":
            link = LINK_RE.match(text, index)
            if not link:
                out.append(escape(char))
                index += 1
                continue
            image, label, target = link.groups()
            check_target(target, bool(image), line)
            if image:
                out.append('<img src="%s" alt="%s">' % (escape(target), escape(label)))
            else:
                out.append('<a href="%s">%s</a>' % (escape(target), inline(label, line)))
            index = link.end()
        else:
            out.append(escape(char))
            index += 1
    return "".join(out)


def table_cells(row):
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def render(text, name=DEFAULT_NAME):
    """The whole page for the manual's Markdown text. Raises ManualError."""
    lines = text.split("\n")
    body, headings = [], []
    title = None
    subtitle_open = False
    paragraph = []  # (line number, text)
    index = 0

    def flush():
        if paragraph:
            first = paragraph[0][0]
            html = inline(" ".join(part for _n, part in paragraph), first)
            body.append('<p class="subtitle">%s</p>' % html if subtitle_open else "<p>%s</p>" % html)
            del paragraph[:]

    while index < len(lines):
        raw = lines[index].rstrip()
        number = index + 1
        stripped = raw.strip()
        index += 1
        if not stripped:
            flush()
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            raise ManualError(number, "no fenced code blocks: use `code` spans")
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue  # a comment for the manual's authors; it never reaches the page
        heading = re.match(r"(#{1,3}) +(.*?) *#*$", stripped)
        if heading:
            flush()
            level, label = len(heading.group(1)), heading.group(2)
            if level == 1:
                if title is not None:
                    raise ManualError(number, "one # title only")
                title = label
                body.append("<h1>%s</h1>" % inline(label, number))
                subtitle_open = True
            else:
                subtitle_open = False
                anchor = slug(label)
                headings.append((level, label, anchor))
                body.append('<h%d id="%s">%s</h%d>' % (level, anchor, inline(label, number), level))
            continue
        if stripped == "[TOC]":
            flush()
            body.append("<!-- TOC -->")
            continue
        if stripped.startswith(">"):
            flush()
            quote = [stripped[1:].strip()]
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(lines[index].strip()[1:].strip())
                index += 1
            body.append('<div class="note">%s</div>' % inline(" ".join(part for part in quote if part), number))
            continue
        if BULLET_RE.fullmatch(stripped) or ORDERED_RE.fullmatch(stripped):
            flush()
            ordered = ORDERED_RE.fullmatch(stripped) is not None
            matcher = ORDERED_RE if ordered else BULLET_RE
            items = []
            index -= 1
            while index < len(lines):
                item = lines[index]
                found = matcher.fullmatch(item.strip())
                if item.startswith((" ", "\t")) and found and items:
                    raise ManualError(index + 1, "no nested lists")
                if found and not item.startswith((" ", "\t")):
                    items.append([index + 1, found.group(found.lastindex)])
                elif item.strip() and item.startswith((" ", "\t")) and items:
                    items[-1][1] += " " + item.strip()  # a continuation line
                elif not item.strip() and index + 1 < len(lines) and matcher.fullmatch(lines[index + 1].strip()):
                    pass  # a blank line between items of one list
                else:
                    break
                index += 1
            tag = "ol" if ordered else "ul"
            body.append("<%s>" % tag)
            body.extend("<li>%s</li>" % inline(item_text, item_no) for item_no, item_text in items)
            body.append("</%s>" % tag)
            subtitle_open = False
            continue
        if "|" in stripped and index < len(lines) and TABLE_SEPARATOR_RE.fullmatch(lines[index].strip()):
            flush()
            head = table_cells(stripped)
            index += 1
            rows = []
            while index < len(lines) and "|" in lines[index]:
                rows.append((index + 1, table_cells(lines[index])))
                index += 1
            body.append("<table>")
            body.append("<tr>%s</tr>" % "".join("<th>%s</th>" % inline(cell, number) for cell in head))
            for row_no, cells in rows:
                if len(cells) != len(head):
                    raise ManualError(row_no, "a table row has %d cells, the header %d" % (len(cells), len(head)))
                body.append("<tr>%s</tr>" % "".join("<td>%s</td>" % inline(cell, row_no) for cell in cells))
            body.append("</table>")
            subtitle_open = False
            continue
        if raw.startswith((" ", "\t")) and not paragraph:
            raise ManualError(number, "no indented code blocks or nested lists")
        paragraph.append((number, stripped))
    flush()
    if title is None:
        raise ManualError(1, "the manual starts with a # title")
    toc = [heading for heading in headings if heading[0] == 2]
    if "<!-- TOC -->" in body:
        listing = ["<h3>Contents</h3>", '<ol class="toc">']
        listing.extend('<li><a href="#%s">%s</a></li>' % (anchor, inline(label, 1)) for _l, label, anchor in toc)
        listing.append("</ol>")
        body[body.index("<!-- TOC -->") : body.index("<!-- TOC -->") + 1] = listing
    seen = {}
    for _level, label, anchor in headings:
        if anchor in seen:
            raise ManualError(1, "two headings give the anchor #%s (%r): reword one" % (anchor, label))
        seen[anchor] = label
    for item in body:
        for target in re.findall(r'<a href="#([^"]*)"', item):
            if target not in seen and target != "changelog":
                raise ManualError(1, "a link names #%s, which no heading of the manual has" % target)
    head = (
        '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN" "http://www.w3.org/TR/html4/strict.dtd">\n'
        "<html>\n<head>\n"
        "<!-- Generated by tools/build.sh from docs/driver-manual.md (tools/manual.py): "
        "edit the Markdown, not this file. -->\n"
        '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
        '<meta http-equiv="X-UA-Compatible" content="IE=edge">\n'
        "<title>%s - documentation</title>\n"
        '<style type="text/css">\n%s\n</style>\n</head>\n<body>\n\n' % (escape(name), STYLE)
    )
    return head + "\n".join(body) + "\n\n" + CHANGELOG_MARKER + "\n\n</body>\n</html>\n"


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--file", default=os.path.join(ROOT, DEFAULT_FILE), help="the manual (default %s)" % DEFAULT_FILE
    )
    parser.add_argument("--name", default=DEFAULT_NAME, help="the driver's name, for the page title")
    return parser


def main(argv):
    args = build_parser().parse_args(argv)
    try:
        with open(args.file, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        print("manual.py: %s" % error, file=sys.stderr)
        return 1
    try:
        page = render(text, args.name)
    except ManualError as error:
        print("%s:%d: %s" % (os.path.relpath(args.file, ROOT), error.line, error.message), file=sys.stderr)
        return 1
    sys.stdout.write(page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
