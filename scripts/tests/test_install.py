"""Tests of install.sh with a throwaway repo copy, HOME and config folder.

install_hooks.sh, install_subagents.sh, install_uzun_gorev.sh and codex_rules.py are stubs: they
have their own tests. Each stub writes its name and arguments to calls.log.
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STUBS = ("install_hooks.sh", "install_subagents.sh", "install_uzun_gorev.sh")
BLOCK = "<!-- mine:baslangic -->\nmy own line\n<!-- mine:bitis -->\n"


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="install-test."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.home = os.path.join(self.work, "home")
        self.config = os.path.join(self.home, ".claude")
        self.repo = os.path.join(self.home, "repo")
        self.calls = os.path.join(self.work, "calls.log")
        os.makedirs(self.config)
        os.makedirs(os.path.join(self.repo, "scripts"))
        for name in ("install.sh", "AGENTS.md", "scripts/install_hook.py", "scripts/hooks_settings.py",
                     "scripts/term_profile.py", "scripts/local_info.sh", "scripts/prune_backups.py"):
            if os.path.exists(os.path.join(REPO, name)):
                shutil.copy2(os.path.join(REPO, name), os.path.join(self.repo, name))
        for name in ("rules", "terms", "skills"):
            shutil.copytree(os.path.join(REPO, name), os.path.join(self.repo, name))
        for name in STUBS:
            self.write(os.path.join(self.repo, "scripts", name),
                       '#!/usr/bin/env bash\necho "%s $*" >> "%s"\n' % (name, self.calls), 0o755)
        self.write(os.path.join(self.repo, "scripts", "codex_rules.py"), "")
        self.claude_md = os.path.join(self.config, "CLAUDE.md")
        self.settings = os.path.join(self.config, "settings.json")

    # --- helpers

    def write(self, path, text, mode=0o644):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def run_script(self, *args, **options):
        env = dict(os.environ, HOME=self.home, XDG_CACHE_HOME=os.path.join(self.work, "cache"))
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "AI_AGENT_RULES_LOCAL_DIR"):
            env.pop(name, None)
        if "path" in options:
            env["PATH"] = options["path"] + os.pathsep + env["PATH"]
        script = os.path.join(options.get("repo", self.repo), "install.sh")
        done = subprocess.run([script] + list(args), env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode()

    def install(self):
        code, out = self.run_script()
        self.assertEqual(code, 0, out)
        return out

    def backups(self):
        folder = os.path.join(self.config, "backups")
        names = os.listdir(folder) if os.path.isdir(folder) else []
        return sorted(os.path.join(folder, name) for name in names if name.startswith("ai_agent_rules-"))

    def make_worktree(self, common_dir_file=True):
        """Turn the repo copy into a linked worktree (or a submodule) of <work>/main."""
        git_dir = os.path.join(self.work, "main", ".git", "worktrees", "copy")
        os.makedirs(git_dir)
        if common_dir_file:
            self.write(os.path.join(git_dir, "commondir"), "../..\n")
        self.write(os.path.join(self.repo, ".git"), "gitdir: %s\n" % git_dir)

    # --- a linked git worktree

    def test_install_from_a_linked_worktree_stops_and_writes_nothing(self):
        self.make_worktree()
        for args in ((), ("--preflight",)):
            code, out = self.run_script(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("worktree", out)
            self.assertIn(os.path.join(self.work, "main"), out)
        self.assertEqual(os.listdir(self.config), [])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "local")))
        self.assertFalse(os.path.exists(self.calls))

    def test_a_worktree_with_a_relative_git_path_stops_too(self):
        self.make_worktree()
        self.write(os.path.join(self.repo, ".git"), "gitdir: ../../main/.git/worktrees/copy\n")
        code, out = self.run_script()
        self.assertEqual(code, 1, out)
        self.assertIn(os.path.join(self.work, "main"), out)

    def test_a_real_git_worktree_stops(self):
        main = os.path.join(self.work, "real")
        shutil.copytree(self.repo, main)
        git = ["git", "-C", main, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
               "-c", "core.hooksPath=/dev/null"]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"], ["worktree", "add", "-q", self.work + "/wt"]):
            subprocess.run(git + args, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code, out = self.run_script(repo=os.path.join(self.work, "wt"))
        self.assertEqual(code, 1, out)
        self.assertIn(main, out)

    def test_a_submodule_can_install(self):
        self.make_worktree(common_dir_file=False)
        self.install()

    # --- CLAUDE.md

    def test_second_install_changes_nothing_and_makes_no_backup_folder(self):
        self.write(self.claude_md, "old line\n" + BLOCK)
        self.write(self.settings, '{"model": "x"}\n')
        self.install()
        first = self.backups()
        self.assertEqual(len(first), 1)
        before = {path: (os.stat(path).st_ino, os.stat(path).st_mtime_ns) for path in (self.claude_md, self.settings)}
        out = self.install()
        self.assertEqual(self.backups(), first)
        after = {path: (os.stat(path).st_ino, os.stat(path).st_mtime_ns) for path in before}
        self.assertEqual(after, before)
        self.assertIn("CLAUDE.md: unchanged", out)
        self.assertIn("Backup folder:  none", out)

    def test_changed_claude_md_is_backed_up_and_keeps_its_marked_block(self):
        old = "old line\n" + BLOCK
        self.write(self.claude_md, old)
        out = self.install()
        text = self.read(self.claude_md)
        self.assertIn("@~/repo/AGENTS.md\n", text)
        self.assertIn(BLOCK, text)
        self.assertNotIn("old line", text)
        self.assertIn("old line", out)
        self.assertEqual(self.read(os.path.join(self.backups()[0], "CLAUDE.md")), old)

    def test_a_failure_while_the_text_is_built_leaves_the_old_claude_md(self):
        old = "old line\n" + BLOCK
        self.write(self.claude_md, old)
        # awk builds the marked blocks. This one writes half of a line and fails.
        fake = os.path.join(self.work, "bin")
        self.write(os.path.join(fake, "awk"), "#!/bin/sh\nprintf half\nexit 3\n", 0o755)
        code, out = self.run_script(path=fake)
        self.assertNotEqual(code, 0, out)
        self.assertEqual(self.read(self.claude_md), old)
        self.assertEqual([name for name in os.listdir(self.config) if "CLAUDE.md" in name], ["CLAUDE.md"])

    def test_mode_of_claude_md_is_kept(self):
        self.write(self.claude_md, "old line\n", 0o600)
        self.install()
        self.assertEqual(stat.S_IMODE(os.stat(self.claude_md).st_mode), 0o600)

    def test_relative_symlink_becomes_a_file_and_its_block_is_kept(self):
        target = os.path.join(self.config, "elsewhere", "rules.md")
        self.write(target, BLOCK)
        os.symlink("elsewhere/rules.md", self.claude_md)
        self.install()
        self.assertFalse(os.path.islink(self.claude_md))
        self.assertIn(BLOCK, self.read(self.claude_md))
        self.assertEqual(self.read(target), BLOCK)
        self.assertEqual(self.read(os.path.join(self.backups()[0], "CLAUDE.md")), BLOCK)

    def test_a_folder_named_claude_md_is_moved_to_the_backup(self):
        self.write(os.path.join(self.claude_md, "file"), "x")
        self.install()
        self.assertTrue(os.path.isfile(self.claude_md))
        self.assertEqual(self.read(os.path.join(self.backups()[0], "CLAUDE.md", "file")), "x")

    def test_check_is_in_sync_after_an_install(self):
        self.write(self.claude_md, "old line\n" + BLOCK)
        self.install()
        code, out = self.run_script("--check-rules")
        self.assertEqual(code, 0, out)

    # --- the other steps

    def test_a_failed_term_profile_does_not_stop_the_install(self):
        self.write(os.path.join(self.repo, "terms", "pairs.tsv"), "one field only\n")
        out = self.install()
        self.assertIn("WARNING: scripts/term_profile.py failed", out)
        self.assertIn("install_hooks.sh \n", self.read(self.calls))
        self.assertIn("install_subagents.sh \n", self.read(self.calls))
        self.assertIn("SessionStart", self.read(self.settings))

    def test_replaced_skill_goes_to_the_backup(self):
        self.write(os.path.join(self.config, "skills", "humanizer", "SKILL.md"), "mine")
        self.install()
        self.assertTrue(os.path.islink(os.path.join(self.config, "skills", "humanizer")))
        self.assertEqual(self.read(os.path.join(self.backups()[0], "claude-skill-humanizer", "SKILL.md")), "mine")

    def test_time_of_the_last_install_is_recorded_on_every_run(self):
        marker = os.path.join(self.config, "backups", ".ai_agent_rules-installed")
        self.install()
        os.utime(marker, (1000, 1000))
        self.install()
        self.assertGreater(os.stat(marker).st_mtime, 1000)


if __name__ == "__main__":
    unittest.main()
