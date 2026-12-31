"""Check the conventions used by FROST's OKF bundle and Markdown links."""

import re
import tomllib
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
TODO = ROOT / "TODO.md"


def body(path):
    # Ignore shell comments and example links in fenced code blocks.
    return re.sub(r"^```.*?^```", "", path.read_text(), flags=re.MULTILINE | re.DOTALL)


class Documentation(unittest.TestCase):
    def test_bundle(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        self.assertEqual(ROOT / project["readme"], DOCS / "README.md")
        for path in DOCS.rglob("*.md"):
            with self.subTest(page=path.relative_to(ROOT)):
                text = path.read_text()
                index = path.name == "index.md"
                if path != DOCS / "index.md":
                    parent = path.parent.parent if index else path.parent
                    target = path.relative_to(parent).as_posix()
                    self.assertIn(f"]({target})", (parent / "index.md").read_text())
                if path == DOCS / "README.md" or (index and path.parent != DOCS):
                    self.assertTrue(text.startswith("# "))
                    continue
                start, header, content = text.split("---\n", 2)
                self.assertEqual(start, "")
                keys = [key.value for key, value in yaml.compose(header).value]
                self.assertEqual(len(keys), len(set(keys)))
                meta = yaml.safe_load(header)
                for field in (
                    "title",
                    "description",
                    "okf_version" if index else "type",
                ):
                    self.assertIsInstance(meta[field], str)
                    self.assertTrue(meta[field].strip())
                if index:
                    self.assertEqual(meta["okf_version"], "0.3")
                else:
                    self.assertEqual(
                        content.strip().splitlines()[0], "# " + meta["title"]
                    )

    def test_code_examples(self):
        for path in DOCS.rglob("*.md"):
            with self.subTest(page=path.relative_to(ROOT)):
                fence = None
                language = None
                for number, line in enumerate(path.read_text().splitlines(), 1):
                    line = line.strip()
                    if fence:
                        if line == fence:
                            fence = None
                        elif language in {"shell", "sh", "bash"}:
                            self.assertFalse(line.startswith("$ "), number)
                    elif match := re.match(r"^(`{3,}|~{3,})(.*)", line):
                        fence, info = match.groups()
                        self.assertTrue(
                            info.strip(), f"Unlabeled block at line {number}"
                        )
                        language = info.split()[0]
                self.assertIsNone(fence, "Unclosed code block")

    def test_issue_markers(self):
        for path in (DOCS / "issues").glob("frost-*.md"):
            with self.subTest(issue=path.name):
                text = body(path)
                if "**Open.**" in text:
                    continue
                marker = re.search(
                    r"Fixed on (\d{4}/\d{2}/\d{2}) in commit `[0-9a-f]{7,39}`\.", text
                )
                if marker:
                    datetime.strptime(marker[1], "%Y/%m/%d")
                else:
                    self.assertRegex(
                        text, r"(?im)^\**(dropped|superseded|could not reproduce)\b"
                    )

    def test_local_links(self):
        for path in [TODO, *DOCS.rglob("*.md")]:
            for url in re.findall(r"\]\(([^)]+)\)", body(path)):
                link = urlsplit(url)
                if link.scheme or link.netloc:
                    continue
                with self.subTest(page=path.relative_to(ROOT), link=url):
                    target = path.parent / unquote(link.path) if link.path else path
                    self.assertTrue(target.is_file())
                    if link.fragment:
                        headings = re.findall(r"^#+ (.+)$", body(target), re.MULTILINE)
                        anchors = {
                            re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-")
                            for h in headings
                        }
                        self.assertIn(unquote(link.fragment), anchors)

    def test_backlog(self):
        rules, lists = TODO.read_text().split("\n## Status list\n")
        statuses = set(re.findall(r"^\| ([A-Z][a-z ]+) \|", rules, re.MULTILINE))
        register, rest = lists.split("\n## Priority list\n")
        priority, items = rest.split("\n## Items\n")
        registered = []
        pending = []
        previous = 0
        for row in register.strip().splitlines():
            with self.subTest(row=row):
                item, status = row.rsplit(" — ", 1)
                self.assertIn(status, statuses)
                (key,) = re.findall(r"FROST-(\d+)", item)
                self.assertGreater(int(key), previous)
                previous = int(key)
                registered.append(key)
                if status not in ("Done", "Dropped"):
                    pending.append(key)
        self.assertCountEqual(pending, re.findall(r"FROST-(\d+)", priority))
        described = []
        for category in re.split(r"^### ", items, flags=re.MULTILINE)[1:]:
            name, *entries = category.split("\n#### ")
            self.assertTrue(entries, name)
            for entry in entries:
                title, description, references = entry.strip().split("\n\n", 2)
                with self.subTest(title=title):
                    (key,) = re.findall(r"FROST-(\d+)", title)
                    described.append(key)
                    self.assertTrue(description.strip())
                    if "No doc yet" not in references:
                        targets = re.findall(r"\]\((docs/[^)#]+)", references)
                        self.assertTrue(
                            any(
                                f"FROST-{key}" in (ROOT / path).read_text()
                                for path in targets
                            )
                        )
        self.assertCountEqual(registered, described)
