"""诊断包与脱敏规则离线单测：验证导出内容、日志尾部上限、配置损坏与 CLI。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks.diagnostics import (
    LOG_ENTRY_NAME,
    LOG_TAIL_LIMIT,
    MANIFEST_NAME,
    collect_environment,
    export_diagnostics,
    is_sensitive_key,
    load_sanitized_config,
    read_log_tail,
    sanitize_config_file,
    scrub_sensitive_data,
    scrub_sensitive_text,
    select_log_file,
)


def make_secrets():
    sep = os.sep
    return {
        "path": "E:" + sep + "Users" + sep + "demo" + sep + "game_data" + sep + "config.json",
        "space_path": "C:" + sep + "Program Files" + sep + "Silver Palace" + sep + "config.ini",
        "token": "gh" + "p_" + "A" * 24,
        "jwt": "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "abcdefghijklmnop",
        "password": "P@ss" + "w0rd-123",
        "cdk": "ABCD-1234-EFGH",
        "phone": "138" + "0013" + "8000",
        "phone_fmt": "138" + "-0013-8000",
        "email": "player" + "@" + "example.com",
        "uid": "UI" + "D: " + "1234567890",
    }


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.gettempdir()) / ("oksp_diag_%d_%s" % (os.getpid(), uuid.uuid4().hex[:8]))
        self.root.mkdir(parents=True, exist_ok=False)
        self.addCleanup(shutil.rmtree, self.root, True)

    def build_repo(self):
        secrets = make_secrets()
        logs = self.root / "logs"
        configs = self.root / "configs"
        shots = self.root / "screenshots"
        logs.mkdir(parents=True, exist_ok=True)
        configs.mkdir(parents=True, exist_ok=True)
        shots.mkdir(parents=True, exist_ok=True)
        log_lines = [
            "2026-12-20 10:00:00 INFO 启动",
            "install_root=" + secrets["path"],
            "Authorization: Bearer " + secrets["jwt"],
            "password=" + secrets["password"],
            "token=" + secrets["token"],
            "cdk: " + secrets["cdk"],
            "cdk " + secrets["cdk"].replace("-", ""),
            "phone=" + secrets["phone_fmt"],
            "email=" + secrets["email"],
            "user " + secrets["uid"],
            "normal 待办事项 领取 1234 正常",
            "tail-marker-line",
        ]
        (logs / "ok-script.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        config = {
            "Run Todo Daily": True,
            "Retry Delay Seconds": 5,
            "Install Root": secrets["path"],
            "Combat Hotkey": {"Execute Key": "f", "Ultimate Key": "q", "Switch Keys": "1,2,3,4"},
            "Long Id": 123456789012,
            "Notification": {
                "Token": secrets["token"],
                "Password": secrets["password"],
                "CDK": secrets["cdk"],
                "Webhook": "https://user:pass@example.com/hook?token=" + secrets["token"],
                "Phone": secrets["phone"],
                "UID": secrets["uid"],
                "Nickname": "玩家昵称",
                "Server": "CN",
            },
            "Api-Key": "plain-secret-value",
        }
        (configs / "OneDragonTask.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        broken = "{\"Install Root\": \"" + secrets["path"] + "\", \"Password\": \"" + secrets["password"] + "\", broken"
        (configs / "BrokenConfig.json").write_text(broken, encoding="utf-8")
        pending = {"token": "pending-secret-value", "uncertain": secrets["uid"]}
        (configs / "daily-pending.json").write_text(
            json.dumps(pending, ensure_ascii=False), encoding="utf-8")
        self._write_png(shots / "shot1.png")
        return secrets

    @staticmethod
    def _write_png(path):
        import cv2
        import numpy as np
        image = np.zeros((120, 160, 3), dtype=np.uint8)
        image[:, :, 0] = 120
        image[:, :, 1] = 60
        image[:, :, 2] = 200
        ok, encoded = cv2.imencode(".png", image)
        assert ok
        path.write_bytes(encoded.tobytes())

    def read_zip_texts(self, zip_path):
        texts = {}
        with zipfile.ZipFile(zip_path) as archive:
            for name in archive.namelist():
                data = archive.read(name)
                if name.endswith(".png"):
                    texts[name] = data
                    continue
                texts[name] = data.decode("utf-8", errors="replace")
        return texts


class ScrubberTest(unittest.TestCase):
    def test_text_patterns_are_scrubbed(self):
        s = make_secrets()
        private_key = ("-----BE" + "GIN RSA PRIV" + "ATE KEY-----\nMIIEsecretbody\n"
                       + "-----EN" + "D RSA PRIVATE KEY-----")
        unc = "\\\\fileserver\\share\\secret.txt"
        posix_home = "/home/" + "alice" + "/.config/secret.ini"
        posix_users = "/Users/" + "bob" + "/Library/secret.plist"
        raw = "\n".join([
            "path=" + s["path"],
            "quoted=\"" + s["space_path"] + "\"",
            "unc=" + unc,
            "home=" + posix_home,
            "mac=" + posix_users,
            "uri=file:///" + s["path"].replace(os.sep, "/"),
            "url=https://user:pass123@example.com/path?x=1",
            "auth=Authorization: Bearer " + s["jwt"],
            "token=" + s["token"],
            "jwt=" + s["jwt"],
            "jsonpw={\"password\": \"" + s["password"] + "\"}",
            "cdk: " + s["cdk"],
            "cdk " + s["cdk"].replace("-", ""),
            "中文密码：" + s["password"],
            "phone=" + s["phone_fmt"] + " email=" + s["email"],
            "uid " + s["uid"],
            private_key,
            "normal 待办事项 领取 1234 帧率 60 保持原样",
        ])
        out = scrub_sensitive_text(raw)
        for key in ("password", "token", "jwt", "cdk", "phone_fmt", "email"):
            self.assertNotIn(s[key], out, key)
        self.assertNotIn(s["path"], out)
        self.assertNotIn(s["space_path"], out)
        self.assertNotIn(unc, out)
        self.assertNotIn(posix_home, out)
        self.assertNotIn(posix_users, out)
        self.assertNotIn("1234567890", out)
        self.assertNotIn("MIIEsecretbody", out)
        self.assertNotIn("pass123", out)
        self.assertIn("<local-path>", out)
        self.assertIn("<token>", out)
        self.assertIn("<redacted>", out)
        self.assertIn("<phone>", out)
        self.assertIn("<email>", out)
        self.assertIn("<private-key>", out)
        self.assertIn("保持原样", out)
        self.assertIn("1234", out)
        self.assertEqual(scrub_sensitive_text(None), "")

    def test_data_structure_redacts_sensitive_keys_and_numbers(self):
        s = make_secrets()
        data = {
            "Token": "abc",
            "Password": s["password"],
            "Combat Hotkey": {"Execute Key": "f"},
            "Install Root": s["path"],
            "Api-Key": "plain-secret",
            "密码": "中文口令",
            "Nickname": "玩家",
            "Nested": {"api_key": "k", "items": [s["token"], 5, 123456789012]},
            "Launch Timeout": 120,
            "Phone": s["phone"],
        }
        out = scrub_sensitive_data(data)
        self.assertEqual(out["Token"], "<redacted>")
        self.assertEqual(out["Password"], "<redacted>")
        self.assertEqual(out["Api-Key"], "<redacted>")
        self.assertEqual(out["密码"], "<redacted>")
        self.assertEqual(out["Nickname"], "<redacted>")
        self.assertEqual(out["Phone"], "<redacted>")
        self.assertEqual(out["Combat Hotkey"], {"Execute Key": "f"})
        self.assertEqual(out["Install Root"], "<local-path>")
        self.assertEqual(out["Nested"]["api_key"], "<redacted>")
        self.assertEqual(out["Nested"]["items"], ["<token>", 5, "<id>"])
        self.assertEqual(out["Launch Timeout"], 120)
        for bad_key, expected in (("Combat Hotkey", False), ("token", True), ("UID", True),
                                  ("Install Root", False), ("webhook_url", True), ("Api-Key", True)):
            self.assertEqual(is_sensitive_key(bad_key), expected, bad_key)


class ExportDiagnosticsTest(TempDirCase):
    def test_default_export_includes_scrubbed_files_and_no_screenshots(self):
        secrets = self.build_repo()
        out = self.root / "out" / "diag.zip"
        recent = ["op1 path=" + secrets["path"], "op2 token=" + secrets["token"]]
        result = export_diagnostics(out, repo_root=self.root, recent_operations=recent,
                                    now=datetime(2026, 12, 20, 12, 0, 0))
        self.assertTrue(out.is_file())
        self.assertEqual(result.entries[0], MANIFEST_NAME)
        self.assertIn(LOG_ENTRY_NAME, result.entries)
        self.assertIn("configs/OneDragonTask.json", result.entries)
        self.assertIn("configs/BrokenConfig.json", result.entries)
        self.assertIn("configs/daily-pending.json", result.entries)
        self.assertIn("recent_operations.txt", result.entries)
        self.assertFalse(any(name.startswith("screenshots/") for name in result.entries))
        self.assertFalse(result.manifest["screenshots"]["included"])
        self.assertTrue(result.manifest["configs"]["pending_operation_ledger"])
        self.assertTrue(any("BrokenConfig.json" in item for item in result.manifest["configs"]["errors"]))
        self.assertEqual(result.manifest["log"]["source"], "ok-script.log")
        self.assertFalse(result.manifest["log"]["truncated"])
        self.assertTrue(result.manifest["environment"]["python_version"])
        self.assertEqual(result.manifest["created_at"], "2026-12-20T12:00:00")
        texts = self.read_zip_texts(out)
        manifest = json.loads(texts[MANIFEST_NAME])
        self.assertEqual(manifest["schema"], "ok-sp-diagnostics/1")
        joined = "\n".join(text for name, text in texts.items() if isinstance(text, str))
        for key in ("path", "token", "jwt", "password", "cdk", "phone", "email", "uid"):
            self.assertNotIn(secrets[key], joined, key)
        self.assertNotIn(str(self.root), joined)
        self.assertNotIn("plain-secret-value", joined)
        self.assertNotIn("pending-secret-value", joined)
        self.assertIn("<local-path>", joined)
        self.assertIn("<redacted>", joined)
        self.assertIn("<token>", joined)
        self.assertIn("tail-marker-line", texts[LOG_ENTRY_NAME])
        cfg_text = texts["configs/OneDragonTask.json"]
        cfg = json.loads(cfg_text)
        self.assertEqual(cfg["Combat Hotkey"]["Execute Key"], "f")
        self.assertEqual(cfg["Notification"]["Token"], "<redacted>")
        self.assertEqual(cfg["Notification"]["Server"], "CN")
        self.assertEqual(cfg["Notification"]["Nickname"], "<redacted>")
        self.assertEqual(cfg["Install Root"], "<local-path>")
        self.assertEqual(cfg["Long Id"], "<id>")
        self.assertEqual(cfg["Retry Delay Seconds"], 5)
        broken = json.loads(texts["configs/BrokenConfig.json"])
        self.assertIn("_parse_error", broken)
        self.assertNotIn(secrets["password"], broken.get("_raw_preview", ""))
        self.assertNotIn(secrets["path"], broken.get("_raw_preview", ""))
        self.assertIn("op1", texts["recent_operations.txt"])
        self.assertNotIn(secrets["path"], texts["recent_operations.txt"])
        self.assertNotIn(secrets["token"], texts["recent_operations.txt"])

    def test_log_tail_is_capped_and_secrets_scrubbed(self):
        secrets = make_secrets()
        logs = self.root / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        head = "HEAD-MARKER token=" + secrets["token"] + "\n"
        filler = ("filler line for tail test\n" * 90000)
        tail = "TAIL-MARKER password=" + secrets["password"] + "\n"
        log_file = logs / "ok-script.log"
        log_file.write_text(head + filler + tail, encoding="utf-8")
        self.assertGreater(log_file.stat().st_size, LOG_TAIL_LIMIT)
        self.assertEqual(LOG_TAIL_LIMIT, 2 * 1024 * 1024)
        out = self.root / "tail.zip"
        result = export_diagnostics(out, repo_root=self.root, now="2026-12-20T12:30:00")
        self.assertTrue(result.manifest["log"]["truncated"])
        self.assertLessEqual(result.manifest["log"]["included_bytes"], LOG_TAIL_LIMIT)
        with zipfile.ZipFile(out) as archive:
            data = archive.read(LOG_ENTRY_NAME)
        self.assertLessEqual(len(data), LOG_TAIL_LIMIT)
        text = data.decode("utf-8", errors="replace")
        self.assertIn("TAIL-MARKER", text)
        self.assertNotIn("HEAD-MARKER", text)
        self.assertNotIn(secrets["password"], text)
        self.assertNotIn(secrets["token"], text)
        self.assertIn("日志已截断", text)

    def test_read_log_tail_limit_utf8_and_missing(self):
        path = self.root / "small.log"
        text = "HEAD-" + ("x" * 400) + " TAIL-秘密 password=" + make_secrets()["password"]
        path.write_text(text, encoding="utf-8")
        data, original, truncated = read_log_tail(path, limit=256)
        self.assertTrue(truncated)
        self.assertGreater(original, 256)
        self.assertLessEqual(len(data), 256)
        decoded = data.decode("utf-8")
        self.assertIn("TAIL-", decoded)
        self.assertNotIn("HEAD-", decoded)
        self.assertNotIn(make_secrets()["password"], decoded)
        with self.assertRaises(ValueError):
            read_log_tail(path, limit=0)

    def test_corrupt_config_and_missing_dirs_do_not_crash(self):
        configs = self.root / "configs"
        configs.mkdir(parents=True)
        (configs / "bad.json").write_text("{not-json", encoding="utf-8")
        data, error = load_sanitized_config(configs / "bad.json")
        self.assertIsNotNone(error)
        self.assertIn("_parse_error", data)
        self.assertIn("_parse_error", sanitize_config_file(configs / "bad.json"))
        out = self.root / "missing.zip"
        result = export_diagnostics(out, repo_root=self.root)
        self.assertTrue(out.is_file())
        self.assertTrue(result.warnings)
        self.assertTrue(any("日志" in item for item in result.warnings))
        self.assertTrue(any("bad.json" in item for item in result.manifest["configs"]["errors"]))

    def test_include_screenshots_is_optional_and_redacted(self):
        secrets = self.build_repo()
        out = self.root / "shots.zip"
        result = export_diagnostics(out, repo_root=self.root, include_screenshots=True,
                                    now="2026-12-20T13:00:00")
        shot_names = [name for name in result.entries if name.startswith("screenshots/")]
        self.assertEqual(len(shot_names), 1)
        self.assertTrue(result.manifest["screenshots"]["included"])
        self.assertEqual(result.manifest["screenshots"]["count"], 1)
        with zipfile.ZipFile(out) as archive:
            image_bytes = archive.read(shot_names[0])
        self.assertTrue(image_bytes.startswith(b"\x89PNG"))
        joined = "\n".join(str(item) for item in result.entries)
        self.assertNotIn(secrets["path"], joined)

    def test_select_log_file_order(self):
        logs = self.root / "logs"
        logs.mkdir(parents=True)
        self.assertIsNone(select_log_file(logs))
        dated = logs / "ok-script.2026-12-19.log"
        dated.write_text("old", encoding="utf-8")
        self.assertEqual(select_log_file(logs), dated)
        current = logs / "ok-script.log"
        current.write_text("cur", encoding="utf-8")
        self.assertEqual(select_log_file(logs), current)
        assistant = logs / "assistant.log"
        assistant.write_text("assistant", encoding="utf-8")
        self.assertEqual(select_log_file(logs), assistant)
        self.assertIsNone(select_log_file(logs, explicit=logs / "missing.log"))
        self.assertEqual(select_log_file(logs, explicit=current), current)

    def test_environment_has_no_local_path(self):
        env = collect_environment(ROOT)
        dumped = json.dumps(env, ensure_ascii=False)
        self.assertIn("python_version", env)
        self.assertIn("ok_script_version", env)
        self.assertNotIn(str(ROOT), dumped)

    def test_cli_exports_zip_and_prints_json(self):
        secrets = self.build_repo()
        out = self.root / "cli.zip"
        command = [
            sys.executable, str(ROOT / "tools" / "export_diagnostics.py"),
            "--repo-root", str(self.root),
            "--output", str(out),
            "--json",
        ]
        proc = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout.strip())
        self.assertEqual(summary["path"], str(out))
        self.assertTrue(out.is_file())
        texts = self.read_zip_texts(out)
        joined = "\n".join(text for name, text in texts.items() if isinstance(text, str))
        for key in ("path", "token", "password", "cdk", "phone_fmt", "email", "uid"):
            self.assertNotIn(secrets[key], joined, key)
        self.assertNotIn(str(self.root), joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
