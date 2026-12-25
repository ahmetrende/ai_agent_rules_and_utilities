import contextlib
import io
import os
import re
import shlex
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from uzun_gorev import cli, worklist  # noqa: E402


def all_skills():
    """The names in the ALL_SKILLS line of install.sh."""
    with open(os.path.join(REPO, "install.sh"), encoding="utf-8") as handle:
        match = re.search(r"^ALL_SKILLS=\(([^)]*)\)", handle.read(), re.M)
    return match.group(1).split() if match else []


def front_matter(path):
    """The front matter of a SKILL.md file, as raw text."""
    with open(path, encoding="utf-8") as handle:
        match = re.match(r"^---\n(.*?)\n---\n", handle.read(), re.S)
    return match.group(1) if match else ""


class SkillTests(unittest.TestCase):
    def test_every_skill_folder_is_installed_and_named_like_its_folder(self):
        root = os.path.join(REPO, "skills")
        folders = sorted(
            name for name in os.listdir(root) if os.path.isfile(os.path.join(root, name, "SKILL.md"))
        )
        self.assertEqual(sorted(all_skills()), folders)
        for name in folders:
            head = front_matter(os.path.join(root, name, "SKILL.md"))
            self.assertRegex(head, r"(?m)^name: %s$" % re.escape(name))
            self.assertRegex(head, r"(?m)^description:")

    def test_oturum_tasi_reads_the_marker_the_pane_writes(self):
        head = front_matter(os.path.join(REPO, "skills", "oturum-tasi", "SKILL.md"))
        self.assertIn("[oturum:tasima v1]", head)
        path = os.path.join(REPO, "local-mods", "oturum", "hooks", "register.tsx")
        with open(path, encoding="utf-8") as handle:
            self.assertIn(
                "const TRANSFER_HEAD = \"[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.\"",
                handle.read(),
            )


class LongTaskTests(unittest.TestCase):
    def commands(self, path):
        """Every command of a Markdown file that starts with uzun-gorev, without a prompt or SSH."""
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        blocks = re.findall(r"```\w*\n(.*?)```", text, re.S)
        spans = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
        lines = [line.strip() for block in blocks for line in block.splitlines()] + spans
        return [match.group(1) for line in lines
                for match in [re.search(r"(?:^|/)uzun-gorev ([a-z][^'|]*)", line)] if match]

    def test_the_commands_in_the_skill_and_the_docs_are_real(self):
        for path in ("skills/uzun-gorev/SKILL.md", "docs/uzun_gorev.md"):
            found = self.commands(os.path.join(REPO, path))
            self.assertGreater(len(found), 5, path)
            for command in found:
                words = [re.sub(r"[<>\[\]]", "", word) for word in shlex.split(command.replace("[", "").replace("]", ""))]
                with self.subTest(path=path, command=command), contextlib.redirect_stderr(io.StringIO()):
                    words = ["4" if word == "no" else word for word in words]
                    cli.parser().parse_args(words)

    def test_runbooks_have_every_part(self):
        folder = os.path.join(REPO, "runbooks")
        names = [name for name in os.listdir(folder) if name.endswith(".md")]
        self.assertTrue(names)
        for name in names:
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            head = front_matter(path)
            with self.subTest(name):
                self.assertRegex(head, r"(?m)^ad: %s$" % re.escape(name[:-3]))
                self.assertRegex(head, r"(?m)^aciklama: \S")
                self.assertRegex(head, r"(?m)^mcp: (evet|hayir)$")
                parts = re.split(r"(?m)^## ", text)
                titles = [part.split("\n")[0] for part in parts[1:]]
                self.assertEqual(titles, ["Sorular", "Sınırlar", "İş listesi"])
                rows = worklist.parse(parts[3])
                self.assertGreater(len(rows), 1)
                self.assertEqual({row.mark for row in rows}, {worklist.OPEN})
                self.assertNotRegex(text, r"\b\d{1,3}(\.\d{1,3}){3}\b|/home/|/Users/|@\w+\.\w+")
