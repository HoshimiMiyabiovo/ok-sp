"""仓库隐私与体积体检工具的离线测试。

临时目录用 os.makedirs 自建（避开沙箱 mkdtemp 的 0700 坑）。
测试用敏感样例全部通过拼接构造，避免测试文件自身触发体检规则。
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import check_hygiene as hygiene

BS = chr(92)


def make_tmpdir():
    path = os.path.join(tempfile.gettempdir(), f"oksp_hygiene_{os.getpid()}_{time.time_ns()}")
    os.makedirs(path)  # 不带 mode，继承父目录授权
    return path


def uid_text(digits):
    return "UI" + "D" + ": " + digits


def win_user_text(name):
    return "C:" + BS + "Users" + BS + name


def drive_text(letter, name):
    return letter + ":" + BS + name


def host_text(prefix, suffix):
    return prefix + "-" + suffix


def github_token_text():
    return "gh" + "p_" + "A" * 36


def fine_grained_token_text():
    return "github" + "_pat_" + "B" * 30


def private_key_text():
    return "-----BE" + "GIN RSA PRIVATE KEY-----"


def aws_key_text():
    return "AK" + "IA" + "IOSFODNN7EXAMPLE"


class PrivacyPatternTest(unittest.TestCase):
    def assert_rule(self, content, rule, path="notes.txt"):
        issues = hygiene.scan_text_content(content, path)
        self.assertTrue(any(rule in issue for issue in issues), f"{content!r} -> {issues}")
        return issues

    def assert_clean(self, content, path="notes.txt"):
        issues = hygiene.scan_text_content(content, path)
        self.assertEqual(issues, [], f"{content!r} -> {issues}")

    def test_uid_tag_positive(self):
        self.assert_rule(uid_text("1234567890"), "GAME_UID_TAG")
        self.assert_rule("UI" + "D" + "：" + "1234567890", "GAME_UID_TAG")
        self.assert_rule("ui" + "d:123456", "GAME_UID_TAG")
        self.assert_rule("UI" + "D" + " 123456789012", "GAME_UID_TAG")

    def test_uid_prose_and_long_numbers_not_flagged(self):
        self.assert_clean("入库前请把 UID、昵称和延迟涂黑；UID 已涂黑。")
        self.assert_clean("UI" + "D" + "：已脱敏")
        self.assert_clean("UI" + "D" + " 标签")
        self.assert_clean("1234567890")
        self.assert_clean("1001234567")
        self.assert_clean("UI" + "D" + ": 12345")
        self.assert_clean("UI" + "D" + ": 1234567890123")
        self.assert_clean("GU" + "ID" + ": 1234567890")

    def test_windows_user_home_detected(self):
        issues = self.assert_rule(win_user_text("alice"), "WINDOWS_USER_HOME")
        self.assertEqual(len(issues), 1, issues)
        issues = self.assert_rule(win_user_text("bob").replace(BS, "/"), "WINDOWS_USER_HOME")
        self.assertEqual(len(issues), 1, issues)
        self.assert_rule(win_user_text("carol").replace(BS, BS + BS), "WINDOWS_USER_HOME")
        self.assert_clean(win_user_text("example"))
        self.assert_clean(win_user_text("username"))
        self.assert_clean(win_user_text("your_user"))
        self.assert_clean(win_user_text("user"))
        self.assert_clean(win_user_text("public"))
        self.assert_clean(win_user_text("default"))
        self.assert_clean("Windows 用户目录位于 C:" + BS + "Users 目录下")

    def test_macos_user_home_detected(self):
        self.assert_rule("/Us" + "ers/" + "alice/project", "MACOS_USER_HOME")
        self.assert_rule("file:///Us" + "ers/" + "alice", "MACOS_USER_HOME")
        self.assert_clean("/Us" + "ers/" + "example/project")
        self.assert_clean("/Us" + "ers/" + "shared")
        self.assert_clean("https://example.com/Us" + "ers/alice")

    def test_local_abs_drive_path_detected(self):
        self.assert_rule(drive_text("E", "GithubProject" + BS + "autoGame"), "LOCAL_ABS_DRIVE_PATH")
        self.assert_rule(drive_text("E", "RealDir"), "LOCAL_ABS_DRIVE_PATH")
        self.assert_rule("F:" + BS, "LOCAL_ABS_DRIVE_PATH")
        self.assert_rule("F:" + "/" + "Data", "LOCAL_ABS_DRIVE_PATH")
        self.assert_rule("E:" + BS + "项目" + BS + "数据", "LOCAL_ABS_DRIVE_PATH")
        self.assert_clean("https://example.com/foo")
        self.assert_clean("12:30")
        self.assert_clean("[A-Za-z]:[" + BS + BS + "/]")

    def test_test_fixture_paths_allowed_only_under_tests(self):
        allowed = [
            drive_text("D", "Game"),
            drive_text("D", "Game" + BS + "SilverPalaceLauncherCN" + BS + "1.2.8" + BS + "x.exe"),
            drive_text("D", "NoSuchDir" + BS + "Launcher.exe"),
            drive_text("D", "x" + BS + "Launcher.exe"),
            drive_text("D", "Other" + BS + "x.exe"),
            "d:" + BS + "game" + BS + "silverpalacelaunchercn",
        ]
        for content in allowed:
            self.assert_clean(content, "tests/test_launcher.py")
            self.assert_rule(content, "LOCAL_ABS_DRIVE_PATH", path="README.md")
        self.assert_rule(drive_text("D", "Game2"), "LOCAL_ABS_DRIVE_PATH", path="tests/test_launcher.py")
        self.assert_rule(drive_text("D", "xyz"), "LOCAL_ABS_DRIVE_PATH", path="tests/test_launcher.py")
        self.assert_rule(drive_text("E", "RealDir"), "LOCAL_ABS_DRIVE_PATH", path="tests/test_launcher.py")

    def test_windows_hostname_detected(self):
        self.assert_rule(host_text("DESK" + "TOP", "ABC1234"), "WINDOWS_HOSTNAME")
        self.assert_rule(host_text("LAP" + "TOP", "9Z8Y7X"), "WINDOWS_HOSTNAME")
        self.assert_rule(host_text("WI" + "N", "12345"), "WINDOWS_HOSTNAME")
        self.assert_rule(host_text("WI" + "N", "123"), "WINDOWS_HOSTNAME")
        self.assert_clean(host_text("DESK" + "TOP", "ABCDEF"))
        self.assert_clean(host_text("WI" + "N", "64"))
        self.assert_clean("desktop-friendly")

    def test_secret_shapes_detected(self):
        self.assert_rule(github_token_text(), "GITHUB_TOKEN")
        self.assert_rule(fine_grained_token_text(), "GITHUB_TOKEN")
        self.assert_rule(private_key_text(), "PRIVATE_KEY")
        self.assert_rule("-----BE" + "GIN PRIVATE KEY-----", "PRIVATE_KEY")
        self.assert_rule(aws_key_text(), "AWS_ACCESS_KEY_ID")
        self.assert_clean("gh" + "p_" + "short")
        self.assert_clean("gh" + "p_" + "A" * 7)
        self.assert_clean("github" + "_pat_" + "short")
        self.assert_clean("PRIVATE KEY")
        self.assert_clean("-----BE" + "GIN CERTIFICATE-----")

    def test_normal_chinese_copy_not_flagged(self):
        samples = [
            "入库前请把 UID、昵称和延迟涂黑，UID 已涂黑。",
            "主世界 HUD 特征必须同时命中，禁止用 UID 水印做判定。",
            "UID 标签后不写数字，UID：已脱敏。",
            "C:" + BS + "Users" + BS + "example 只是占位符，/Us" + "ers/example 也一样。",
            "盘符根目录示例请使用占位符，不要把本机路径写进文档。",
            "git 历史里不要出现密钥，例如 token 只写占位符。",
        ]
        for sample in samples:
            self.assert_clean(sample)


class WorkingTreeHygieneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, content):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        return path

    def write_sized(self, rel, size):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.truncate(size)
        return path

    def git(self, *args):
        proc = subprocess.run(
            ["git", *args],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            self.fail(f"git {args} failed: {proc.stderr.strip()}")
        return proc

    def init_git(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Hygiene Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.autocrlf", "false")

    def test_template_whitelist_and_image_thresholds(self):
        self.write_sized("ok_templates/combat_hud.png", 3 * 1024 * 1024)
        self.write_sized("ok_templates/guide.jpg", 3 * 1024 * 1024)
        self.write_sized("assets/templates/crop.png", 3 * 1024 * 1024)
        self.write_sized("assets/normal_at_limit.png", 2 * 1024 * 1024)
        self.write_sized("assets/normal_over_limit.png", 2 * 1024 * 1024 + 1)
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertFalse(any("ok_templates/combat_hud.png" in i for i in issues), issues)
        self.assertFalse(any("ok_templates/guide.jpg" in i for i in issues), issues)
        self.assertFalse(any("assets/templates/crop.png" in i for i in issues), issues)
        self.assertFalse(any("assets/normal_at_limit.png" in i for i in issues), issues)
        over = [i for i in issues if "assets/normal_over_limit.png" in i]
        self.assertTrue(over and all("[BINARY:IMAGE]" in i for i in over), issues)

        self.write_sized("ok_templates/over.png", 8 * 1024 * 1024 + 1)
        self.write_sized("assets/templates/over.png", 8 * 1024 * 1024 + 1)
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertTrue(any("[BINARY:IMAGE]" in i and "ok_templates/over.png" in i for i in issues), issues)
        self.assertTrue(any("[BINARY:IMAGE]" in i and "assets/templates/over.png" in i for i in issues), issues)

    def test_large_binary_threshold(self):
        self.write_sized("assets/at_limit.bin", 2 * 1024 * 1024)
        self.write_sized("assets/over_limit.bin", 2 * 1024 * 1024 + 1)
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertFalse(any("assets/at_limit.bin" in i for i in issues), issues)
        self.assertTrue(any("[BINARY:LARGE]" in i and "assets/over_limit.bin" in i for i in issues), issues)

    def test_template_whitelist_does_not_hide_text_leaks(self):
        self.write("ok_templates/notes.txt", uid_text("1234567890"))
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertTrue(any("GAME_UID_TAG" in i and "ok_templates/notes.txt" in i for i in issues), issues)

    def test_tests_fixture_paths_pass_working_tree(self):
        self.write("tests/test_launcher.py", drive_text("D", "Game") + "\n")
        self.assertEqual(hygiene.check_working_tree(Path(self.tmp)), [])
        self.write("README.md", drive_text("E", "RealDir"))
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertTrue(any("README.md" in i and "LOCAL_ABS_DRIVE_PATH" in i for i in issues), issues)

    def test_fallback_walk_skips_runtime_files(self):
        self.write("notes/leak.txt", uid_text("1234567890"))
        self.write("configs/Basic Options.json", drive_text("E", "RealDir"))
        skipped = [
            "logs/leak.txt",
            "screenshots/leak.txt",
            "cache/leak.txt",
            "output/leak.txt",
            ".venv/leak.txt",
            ".git/leak.txt",
            "tests/tmp_work/leak.txt",
            "tmp_view/leak.txt",
            "configs/devices.json",
            "configs/_ok.json",
            "configs/LauncherTask.json",
            "configs/Notification.json",
            "configs/daily-pending.json",
            "configs/custom_teams/A__B__C__D/team.py",
        ]
        for rel in skipped:
            self.write(rel, drive_text("E", "RealDir"))
        with mock.patch.object(hygiene, "_git_worktree_root", return_value=None):
            issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertTrue(any("notes/leak.txt" in i for i in issues), issues)
        self.assertTrue(any("configs/Basic Options.json" in i for i in issues), issues)
        for rel in skipped:
            self.assertFalse(any(rel in i for i in issues), (rel, issues))

    def test_git_mode_includes_untracked_and_excludes_ignored(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        self.init_git()
        self.write("tracked_clean.txt", "clean text\n")
        self.git("add", "tracked_clean.txt")
        self.write(".gitignore", "ignored_leak.txt\n")
        self.write("untracked_leak.txt", uid_text("1234567890"))
        self.write("ignored_leak.txt", uid_text("1234567890"))
        issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertTrue(any("untracked_leak.txt" in i and "GAME_UID_TAG" in i for i in issues), issues)
        self.assertFalse(any("ignored_leak.txt" in i for i in issues), issues)
        self.assertFalse(any("tracked_clean.txt" in i for i in issues), issues)

    def test_fallback_walk_skips_git_file(self):
        self.write(".git", drive_text("E", "RealDir"))
        with mock.patch.object(hygiene, "_git_worktree_root", return_value=None):
            issues = hygiene.check_working_tree(Path(self.tmp))
        self.assertEqual(issues, [])

    def test_history_scan_detects_committed_leak_and_allows_template(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        self.init_git()
        self.write("clean.txt", "clean\n")
        self.write_sized("ok_templates/template.png", 3 * 1024 * 1024)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "initial")

        self.write("leak.txt", uid_text("1234567890"))
        self.write("secret.txt", github_token_text())
        self.write_sized("assets/blob.bin", 2 * 1024 * 1024 + 1)
        self.write_sized("assets/photo.png", 2 * 1024 * 1024 + 2)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "leak")

        os.remove(os.path.join(self.tmp, "leak.txt"))
        os.remove(os.path.join(self.tmp, "secret.txt"))
        os.remove(os.path.join(self.tmp, "assets", "blob.bin"))
        os.remove(os.path.join(self.tmp, "assets", "photo.png"))

        issues = hygiene.check_git_history(Path(self.tmp))
        self.assertTrue(any("leak.txt" in i and "GAME_UID_TAG" in i for i in issues), issues)
        self.assertTrue(any("secret.txt" in i and "GITHUB_TOKEN" in i for i in issues), issues)
        self.assertTrue(any("assets/blob.bin" in i and "[HISTORY:LARGE]" in i for i in issues), issues)
        self.assertTrue(any("assets/photo.png" in i and "[HISTORY:IMAGE]" in i for i in issues), issues)
        self.assertFalse(any("ok_templates/template.png" in i for i in issues), issues)
        self.assertEqual(hygiene.check_working_tree(Path(self.tmp)), [])

    def test_cli_exit_codes(self):
        self.write("notes/leak.txt", uid_text("1234567890"))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hygiene.main(["--root", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("GAME_UID_TAG", buffer.getvalue())
        self.assertIn("FAILED", buffer.getvalue())
        os.remove(os.path.join(self.tmp, "notes", "leak.txt"))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hygiene.main(["--root", self.tmp])
        self.assertEqual(code, 0, buffer.getvalue())
        self.assertIn("PASSED", buffer.getvalue())


class CurrentRepositoryRegressionTest(unittest.TestCase):
    def test_working_tree_clean(self):
        issues = hygiene.check_working_tree(Path(ROOT))
        self.assertEqual(issues, [], "工作区体检 finding:\n" + "\n".join(issues))

    def test_untracked_files_are_included(self):
        proc = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            self.skipTest("git not available")
        untracked = [os.fsdecode(item) for item in proc.stdout.split(b"\0") if item]
        if not untracked:
            self.skipTest("no untracked files in current workspace")
        scanned = {
            Path(path).relative_to(Path(ROOT)).as_posix()
            for path in hygiene._iter_working_files(Path(ROOT))
        }
        for rel in untracked:
            self.assertIn(rel, scanned)

    def test_git_history_clean(self):
        if shutil.which("git") is None:
            self.skipTest("git not available")
        issues = hygiene.check_git_history(Path(ROOT))
        self.assertEqual(issues, [], "Git 历史体检 finding:\n" + "\n".join(issues))


if __name__ == "__main__":
    unittest.main()
