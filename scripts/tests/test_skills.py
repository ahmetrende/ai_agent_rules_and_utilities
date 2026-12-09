import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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
