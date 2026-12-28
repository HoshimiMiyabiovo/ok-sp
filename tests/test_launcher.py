"""ok-sp 启动链路的纯逻辑测试（不需要游戏窗口，可在无管理员会话里跑）。

覆盖：配置约定（不含机器路径 / 任务注册 / 直启关闭）、启动器路径解析顺序、
进程名与 exe 路径前缀消歧、_safe_sleep 的可中断性。
"""

import os
import re
import sys
import unittest
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from ok.device.interaction import PynputInteraction

from tasks import game_env
from tasks.game_base import HEARTBEAT_INTERVAL
from tasks.launcher import (
    DEFAULT_MAIN_WORLD_FEATURES, GAME_DIALOG_HOLD_SEC, GAME_EXE, LAUNCHER_UI_EXE, LauncherTask,
    MAX_TITLE_CLICKS, MAX_TITLE_WAKES, MAX_UPDATE_CLICKS, MAX_UPDATE_RESTARTS,
    SHADER_COMPILE_MAX_SEC, SHADER_COMPILE_REGION, SHADER_COMPILE_TEXT, START_TIMEOUT,
    TITLE_WAKE_HOLD_SEC, TITLE_WAKE_REGION, UPDATE_CLICK_VERIFY_SEC, UPDATE_DIALOG_REGION,
    UPDATE_DIALOG_SETTLE_SEC, pynput_slow_click,
)


def fake_base_init(self, *args, **kwargs):
    """只建默认配置容器，不拉起运行时（同 test_one_dragon 的写法）。"""
    self.default_config = {}
    self.config_description = {}
    self.info = {}
    self._enabled = False
    self.name = ""
    self.description = ""
    self.logger = mock.Mock()


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeLauncher(LauncherTask):
    """绕过 BaseTask.__init__（它会拉起运行时），只保留被测方法要用的字段。

    `config` 是任务配置；`global_config` 是设置页「Game Install」的内容（安装根/启动器路径/
    进程名/TapTap 兜底/僵尸处理），按机器一份，任务里不再有这几栏。
    """

    def __init__(self, config=None, global_config=None):
        self.config = dict(config or {})
        self.global_config = dict(global_config or {})
        # BaseTask.executor 是只读 property（返回 _executor），只能塞私有字段
        self._executor = FakeExecutor()
        self.logs = []
        # 「正在编译着色器」加载页默认不出现；着色器等待用例把它设为 True 或按调用次数返回的序列
        self.shader_compiling = False

    def _shader_compiling(self):
        value = self.shader_compiling
        return value() if callable(value) else bool(value)

    def get_global_config(self, option):
        if option != game_env.GAME_INSTALL_NAME:
            raise RuntimeError(f"Can not find global config {option}")
        return self.global_config

    def log_info(self, message):
        self.logs.append(str(message))


class ConfigContractTest(unittest.TestCase):
    """config.py 是本工程与 GameAuto 的契约，改动必须过这几条。"""

    def setUp(self):
        from config import config

        self.config = config

    def test_game_process_is_ue_shipping(self):
        self.assertEqual(self.config["windows"]["exe"], [GAME_EXE])
        self.assertTrue(GAME_EXE.endswith("-Win64-Shipping.exe"))
        # 引导壳/启动器子进程绝不能当游戏进程
        self.assertNotEqual(GAME_EXE, "SilverPalaceClient.exe")
        self.assertNotEqual(GAME_EXE, LAUNCHER_UI_EXE)

    def test_start_exe_disabled(self):
        # 框架直启 exe 会绕过官方启动器的版本检查/更新/登录
        self.assertFalse(self.config["windows"]["start_exe"])

    def test_interaction_is_unified_pynput(self):
        # 2026-12-28 用户决策：后台 PostMessage 抓得了帧点不了，统一 Pynput（面板/实际动作一致）
        self.assertEqual(self.config["windows"]["interaction"], ["Pynput"])

    def test_launcher_task_registered(self):
        registered = {tuple(item) for item in self.config["onetime_tasks"]}
        self.assertIn(("tasks.launcher", "LauncherTask"), registered)
        self.assertIn(("tasks.launcher", "AutoStartGameTask"), registered)
        self.assertIn(("tasks.daily", "TodoDailyTask"), registered)

    def test_no_machine_absolute_path_in_config(self):
        # 入库的 config.py 不许带本机盘符路径（Launcher Path 留空，由 env/注册表/GUI 提供）；
        # 运行期按 __file__ 拼出来的 template_folder 是工程自身路径，不算机器路径
        source = (Path(ROOT) / "config.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", source))

    def test_template_folder_under_project(self):
        folder = self.config["template_matching"]["template_folder"]
        self.assertTrue(os.path.normcase(folder).startswith(os.path.normcase(ROOT)))
        self.assertTrue(folder.replace("\\", "/").endswith("assets/templates"))


class GameInstallConfigTest(unittest.TestCase):
    """全局「Game Install」的读取与旧配置迁移。"""

    def test_reads_global_values(self):
        task = FakeLauncher(global_config={"Install Root": r"D:\Game",
                                           "Clean Zombie Processes": "true"})
        values = game_env.read_game_install(task)
        self.assertEqual(values["Install Root"], r"D:\Game")
        self.assertTrue(game_env.clean_zombie_processes(task))
        self.assertTrue(game_env.allow_taptap_shortcut(task))  # 缺项 → 默认开

    def test_defaults_when_task_has_no_global_config(self):
        class Bare:
            pass

        self.assertEqual(game_env.read_game_install(Bare()), game_env.DEFAULT_GAME_INSTALL)
        self.assertEqual(game_env.game_exe(Bare()), GAME_EXE)
        self.assertEqual(game_env.install_root(Bare()), "")

    def test_global_config_error_falls_back_to_defaults(self):
        class Broken:
            def get_global_config(self, option):
                raise RuntimeError("Can not find global config")

        self.assertEqual(game_env.game_exe(Broken()), GAME_EXE)

    @staticmethod
    def _workspace_temp_dir(testcase):
        """DSH 沙箱下 tempfile.mkdtemp 的 0700 目录不可写；按仓库约定用 os.makedirs 建临时目录并清理。"""
        import shutil
        import uuid

        folder = os.path.join(ROOT, ".temp", f"test_launcher_{uuid.uuid4().hex[:8]}")
        os.makedirs(folder, exist_ok=True)
        testcase.addCleanup(shutil.rmtree, folder, True)
        return folder

    def test_migrates_legacy_task_config_once(self):
        import json

        folder = self._workspace_temp_dir(self)
        legacy = Path(folder) / "LauncherTask.json"
        legacy.write_text(json.dumps({"Launcher Path": r"D:\Game\Launcher.exe",
                                      "Launcher UI Timeout": 180}), encoding="utf-8")
        self.assertTrue(game_env.migrate_legacy_task_config(folder))
        migrated = json.loads((Path(folder) / f"{game_env.GAME_INSTALL_NAME}.json").read_text(encoding="utf-8"))
        self.assertEqual(migrated["官方启动器路径"], r"D:\Game\Launcher.exe")
        self.assertEqual(migrated["游戏进程名"], GAME_EXE)
        # 已经在全局配置里存在 → 绝不再覆盖用户改过的值
        self.assertFalse(game_env.migrate_legacy_task_config(folder))

    def test_no_migration_when_legacy_only_holds_defaults(self):
        import json

        folder = self._workspace_temp_dir(self)
        (Path(folder) / "LauncherTask.json").write_text(
            json.dumps({"Launcher Path": "", "Game Exe": GAME_EXE}), encoding="utf-8")
        self.assertFalse(game_env.migrate_legacy_task_config(folder))
        self.assertFalse((Path(folder) / f"{game_env.GAME_INSTALL_NAME}.json").exists())


class TaskConfigParsingTest(unittest.TestCase):
    def test_start_button_texts_default(self):
        self.assertEqual(FakeLauncher()._start_button_texts(), ["开始游戏"])

    def test_start_button_texts_splits_mixed_separators(self):
        task = FakeLauncher({"Start Button Texts": "开始游戏/进入游戏，点击开始、启动游戏"})
        self.assertEqual(
            task._start_button_texts(), ["开始游戏", "进入游戏", "点击开始", "启动游戏"])

    def test_main_world_features_empty_means_skip(self):
        self.assertEqual(FakeLauncher({"Main World Features": ""})._main_world_features(), [])

    def test_main_world_features_missing_uses_default(self):
        self.assertEqual(
            FakeLauncher()._main_world_features(),
            ["main_world_key_h", "main_world_key_alt", "main_world_key_tab"],
        )

    def test_main_world_features_parsed(self):
        task = FakeLauncher({"Main World Features": " main_world_bag , main_world_esc "})
        self.assertEqual(task._main_world_features(), ["main_world_bag", "main_world_esc"])

    def test_invalid_timeouts_fall_back(self):
        task = FakeLauncher({"Start Timeout": "abc", "Main World Threshold": ""})
        self.assertEqual(task._cfg_int("Start Timeout", START_TIMEOUT), START_TIMEOUT)
        self.assertEqual(task._cfg_float("Main World Threshold", 0.7), 0.7)

    def test_start_timeout_is_single_budget(self):
        # 2026-12-19：原来的「等界面 180s + 等客户端 900s」两栏合成 Start Timeout 一段总预算
        self.assertEqual(FakeLauncher()._start_timeout(), START_TIMEOUT)
        self.assertEqual(FakeLauncher({"Start Timeout": "60"})._start_timeout(), 60)
        self.assertEqual(FakeLauncher({"Start Timeout": "0"})._start_timeout(), 1)

    def test_install_fields_moved_out_of_task_config(self):
        # 安装根/启动器路径/进程名/TapTap 兜底/僵尸处理归全局「Game Install」，
        # 任务面板只留「怎么点、等多久、怎么算成功」（2026-12-19 分层）
        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = LauncherTask()
        for key in ("Launcher Path", "Game Exe", "Launcher UI Timeout", "Game Start Timeout",
                    "Allow TapTap Shortcut", "Clean Zombie Processes",
                    "Start Button Texts", "Title Screen Texts", "Main World Features"):
            self.assertNotIn(key, task.default_config, key)
        for key in ("启动超时（秒）", "标题页超时（秒）", "启用一键登录", "自动领取小月卡"):
            self.assertIn(key, task.default_config, key)
            self.assertIn(key, task.config_description, key)
        self.assertEqual(task.default_config["启动超时（秒）"], START_TIMEOUT)
        self.assertGreater(task.default_config["标题页超时（秒）"], 0)

    def test_game_install_global_option_registered(self):
        from config import config as app_config

        names = {option.name for option in app_config["global_configs"]}
        self.assertIn(game_env.GAME_INSTALL_NAME, names)
        option = next(o for o in app_config["global_configs"]
                      if o.name == game_env.GAME_INSTALL_NAME)
        for key in ("游戏安装目录", "官方启动器路径", "游戏进程名"):
            self.assertIn(key, option.default_config)
            self.assertIn(key, option.config_description)
        # 路径字段用选择器：手打路径打错一个字会表现为「启动器不存在」，很难自查
        self.assertEqual(option.config_type["游戏安装目录"]["type"], "file_selector")
        self.assertEqual(option.config_type["游戏安装目录"]["selector_type"], "folder")
        self.assertEqual(option.config_type["官方启动器路径"]["selector_type"], "file")
        # 入库默认不许带本机路径
        self.assertEqual(option.default_config["游戏安装目录"], "")
        self.assertEqual(option.default_config["官方启动器路径"], "")

    def test_game_exe_read_from_global_config(self):
        task = FakeLauncher(global_config={"Game Exe": "Custom-Win64-Shipping.exe"})
        self.assertEqual(task._game_exe(), "Custom-Win64-Shipping.exe")
        # 全局配置缺项/为空时回退正式发行版进程名
        self.assertEqual(FakeLauncher()._game_exe(), GAME_EXE)
        self.assertEqual(FakeLauncher(global_config={"Game Exe": "  "})._game_exe(), GAME_EXE)

    def test_start_button_patterns_tolerate_ocr_spacing(self):
        patterns = FakeLauncher()._start_button_patterns()
        self.assertTrue(any(p.search("开始游戏") for p in patterns))
        # OCR 偶尔会把按钮文字识别成带空格的形式
        self.assertTrue(any(p.search("开 始 游 戏") for p in patterns))
        self.assertFalse(any(p.search("开始游戏说明") for p in patterns))

    def test_title_screen_texts_default(self):
        self.assertEqual(FakeLauncher()._title_screen_texts(), ["CLICK TO START"])

    def test_title_screen_patterns_match_ocr_spacing(self):
        patterns = FakeLauncher()._title_screen_patterns()
        # 实机 OCR 把标题页宽字距识别成无空格的 CLICKTOSTART
        self.assertTrue(any(p.search("CLICKTOSTART") for p in patterns))
        self.assertTrue(any(p.search("CLICK TO START") for p in patterns))
        self.assertFalse(any(p.search("CLICKTOSTARTING") for p in patterns))

    def test_default_main_world_features(self):
        task = FakeLauncher({"Main World Features": DEFAULT_MAIN_WORLD_FEATURES})
        self.assertEqual(
            task._main_world_features(),
            ["main_world_key_h", "main_world_key_alt", "main_world_key_tab"])

    def test_find_start_box_picks_bottom_most(self):
        task = FakeLauncher()
        upper = SimpleNamespace(x=10, y=100, name="开始游戏")
        lower = SimpleNamespace(x=10, y=560, name="开始游戏")
        with mock.patch.object(task, "ocr", return_value=[upper, lower]) as ocr:
            self.assertIs(task._find_start_box(), lower)
        ocr.assert_called_once()
        with mock.patch.object(task, "ocr", return_value=[]):
            self.assertIsNone(task._find_start_box())


class ProcessMatchTest(unittest.TestCase):
    def test_exe_under_prefix(self):
        process = SimpleNamespace(
            info={"exe": r"D:\Game\SilverPalaceLauncherCN\1.2.8\SilverPalaceLauncherCN.exe"})
        self.assertTrue(LauncherTask._exe_under(process, r"D:\Game\SilverPalaceLauncherCN"))
        self.assertTrue(LauncherTask._exe_under(process, r"d:\game\silverpalacelaunchercn\\"))
        # 前缀按目录边界匹配：同级的另一个目录不能被当成本站
        self.assertFalse(LauncherTask._exe_under(process, r"D:\Game\SilverPalaceLauncherCN2"))

    def test_exe_under_missing_exe_is_false(self):
        self.assertFalse(LauncherTask._exe_under(SimpleNamespace(info={}), r"D:\Game"))

    def test_find_process_matches_name_case_insensitively(self):
        task = FakeLauncher()
        good = SimpleNamespace(pid=1, info={"name": GAME_EXE.upper(), "exe": r"D:\Game\x.exe"})
        with mock.patch("tasks.launcher.psutil.process_iter", return_value=[good]):
            self.assertIs(task._find_process(GAME_EXE), good)
            self.assertIsNone(task._find_process("Other.exe"))

    def test_find_process_filters_by_exe_prefix(self):
        task = FakeLauncher()
        other = SimpleNamespace(pid=3, info={"name": LAUNCHER_UI_EXE, "exe": r"D:\Other\x.exe"})
        good = SimpleNamespace(pid=4, info={"name": LAUNCHER_UI_EXE,
                                            "exe": r"D:\Game\SilverPalaceLauncherCN\1.2.8\x.exe"})
        with mock.patch("tasks.launcher.psutil.process_iter", return_value=[other, good]):
            found = task._find_process(LAUNCHER_UI_EXE, r"D:\Game\SilverPalaceLauncherCN")
        self.assertIs(found, good)

    def test_wait_process_true_when_appears(self):
        task = FakeLauncher()
        process = SimpleNamespace(pid=2, info={"name": GAME_EXE, "exe": ""})
        with mock.patch.object(task, "_find_process", side_effect=[None, process]) as find, \
                mock.patch.object(task, "_safe_sleep", return_value=None) as sleeper:
            self.assertTrue(task._wait_process(GAME_EXE, timeout=60, description="游戏进程"))
        # 第二次轮询就命中：不该再多轮询，也不能退化成忙等（心跳日志 30s 一次，这里不要求有）
        self.assertEqual(find.call_count, 2)
        sleeper.assert_called_once()

    def test_wait_process_false_on_timeout(self):
        task = FakeLauncher()
        clock = {"now": 0.0}

        def fake_time():
            return clock["now"]

        def advance(_seconds):
            clock["now"] += 5.0

        with mock.patch.object(task, "_find_process", return_value=None), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch("tasks.launcher.time.time", side_effect=fake_time):
            self.assertFalse(task._wait_process(GAME_EXE, timeout=12))


class LauncherPathTest(unittest.TestCase):
    def test_configured_missing_path_raises(self):
        task = FakeLauncher(global_config={"Launcher Path": r"D:\NoSuchDir\Launcher.exe"})
        with self.assertRaises(TaskDisabledException) as ctx:
            task._resolve_launcher_path()
        self.assertIn("不存在", str(ctx.exception))
        # 提示必须指到新位置（设置页「游戏安装」），不能再说「任务配置」
        self.assertIn("游戏安装", str(ctx.exception))

    def test_install_root_derives_launcher_path(self):
        # 只填安装根时，启动器路径由固定布局派生，少一份会不一致的真相
        task = FakeLauncher(global_config={"Install Root": r"D:\Game"})
        with mock.patch("tasks.launcher.os.path.isfile",
                        side_effect=lambda path: path == os.path.join(r"D:\Game", "Launcher.exe")):
            self.assertEqual(task._resolve_launcher_path(),
                             os.path.join(r"D:\Game", "Launcher.exe"))

    def test_explicit_launcher_path_wins_over_install_root(self):
        task = FakeLauncher(global_config={"Install Root": r"D:\Game",
                                           "Launcher Path": r"D:\Other\Launcher.exe"})
        with mock.patch("tasks.launcher.os.path.isfile", return_value=True):
            self.assertEqual(task._resolve_launcher_path(), r"D:\Other\Launcher.exe")

    def test_env_var_used_when_config_empty(self):
        task = FakeLauncher()
        with mock.patch("tasks.launcher.os.path.isfile", return_value=True), \
                mock.patch.dict(os.environ, {"GAMEAUTO_SILVER_PALACE_LAUNCHER": r"D:\x\Launcher.exe"}):
            self.assertEqual(task._resolve_launcher_path(), r"D:\x\Launcher.exe")

    def test_registry_discovery_used_last(self):
        task = FakeLauncher()
        with mock.patch("tasks.launcher.os.path.isfile", return_value=False), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(LauncherTask, "_discover_launcher_from_registry",
                                  return_value=r"D:\Game\Launcher.exe"):
            self.assertEqual(task._resolve_launcher_path(), r"D:\Game\Launcher.exe")

    def test_nothing_found_raises_with_hints(self):
        task = FakeLauncher()
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(LauncherTask, "_discover_launcher_from_registry", return_value=""):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._resolve_launcher_path()
        self.assertIn("官方启动器路径", str(ctx.exception))


class TitleScreenTest(unittest.TestCase):
    box = SimpleNamespace(name="CLICKTOSTART", x=744, y=742, width=433, height=39)

    def test_click_once_enters_loading(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", return_value=self.box), \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen())
        click.assert_called_once_with(self.box, after_sleep=2)

    def test_click_retries_until_title_gone(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", return_value=self.box), \
                mock.patch.object(task, "_wait_title_gone", side_effect=[False, True]), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen())
        self.assertEqual(click.call_count, 2)

    def test_title_disappears_on_next_refresh_counts_as_success(self):
        # 点击后验证窗口内标题还在，再刷新已消失（延迟生效），不能继续等超时或重复点
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", side_effect=[self.box, None]), \
                mock.patch.object(task, "_wait_title_gone", return_value=False), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen())
        self.assertEqual(click.call_count, 1)

    def test_title_still_visible_after_max_clicks_raises(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", return_value=self.box), \
                mock.patch.object(task, "_wait_title_gone", return_value=False), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("fail")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._handle_title_screen()
        self.assertEqual(click.call_count, MAX_TITLE_CLICKS)
        fail.assert_called_once()

    def test_wait_title_timeout_raises(self):
        task = FakeLauncher()
        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += seconds

        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("timeout")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._handle_title_screen()
        self.assertIn("等待标题页", fail.call_args[0][0])

    def test_optional_skips_when_already_running_past_title(self):
        task = FakeLauncher({"Main World Features": ""})
        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "click") as click:
            self.assertFalse(task._handle_title_screen(optional=True))
        click.assert_not_called()

    def test_optional_skips_fast_when_main_world_confirmed(self):
        # 已运行且确认在主世界：不等待标题页，快速跳过
        task = FakeLauncher({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_main_world_confirmed", return_value=True), \
                mock.patch.object(task, "_safe_sleep") as sleep:
            self.assertFalse(task._handle_title_screen(optional=True))
        sleep.assert_not_called()

    def test_optional_waits_loading_screen_until_title_appears(self):
        # 2026-12-17 实机：已运行但还在着色器编译/加载（没有 HUD 也没有标题页）时不能直接跳过
        box = SimpleNamespace(name="CLICKTOSTART", x=744, y=742, width=433, height=39)
        task = FakeLauncher({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_refresh_title_box", side_effect=[None, None, box]), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_main_world_confirmed", return_value=False), \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen(optional=True))
        click.assert_called_once_with(box, after_sleep=2)

    def test_optional_timeout_returns_false_without_raising(self):
        task = FakeLauncher({"Main World Features": "main_world_key_h"})
        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += 60

        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_main_world_confirmed", return_value=False), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance):
            self.assertFalse(task._handle_title_screen(optional=True))

    def test_enter_game_handles_title_then_skips_main_world(self):
        task = FakeLauncher({"Main World Features": ""})
        with mock.patch.object(task, "_handle_title_screen", return_value=True) as title:
            task._enter_game(already_running=False)
        title.assert_called_once_with(optional=False)
        self.assertTrue(any("跳过主世界确认" in log for log in task.logs))

    def test_enter_game_when_running_does_not_require_title(self):
        task = FakeLauncher({"Main World Features": ""})
        with mock.patch.object(task, "_handle_title_screen", return_value=False) as title:
            task._enter_game(already_running=True)
        title.assert_called_once_with(optional=True)


class ShaderCompileWaitTest(unittest.TestCase):
    """2026-12-20 实机 1.0.0.36：版本更新后的首次启动停在「正在编译着色器」加载页 5 分钟以上。

    编译期间既无标题页文案也无主世界 HUD；旧实现把 Title Screen Timeout（300s）整段耗尽后
    误报「等待标题页超时」，同批任务被连带禁用。现在编译中暂停标题页计时，另有编译总上限。
    """
    box = SimpleNamespace(name="CLICKTOSTART", x=744, y=742, width=433, height=39)

    def _run(self, compile_until, title_at, optional=False, step=1.0):
        """编译页持续到 compile_until 秒、标题页在 title_at 秒出现；返回 (结果, click, fail)。"""
        clock = {"now": 0.0}
        task = FakeLauncher({"Main World Features": "main_world_key_h"})
        task.shader_compiling = lambda: clock["now"] < compile_until
        result = None

        def advance(seconds):
            clock["now"] += step

        def refresh(_patterns):
            return self.box if clock["now"] >= title_at else None

        with mock.patch.object(task, "_refresh_title_box", side_effect=refresh), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_main_world_confirmed", return_value=False), \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("fail")) as fail, \
                suppress(TaskDisabledException):
            result = task._handle_title_screen(optional=optional)
        return result, click, fail, task.logs

    def test_compile_longer_than_title_timeout_does_not_fail(self):
        result, click, fail, _ = self._run(compile_until=400, title_at=400)
        self.assertTrue(result)
        click.assert_called_once()
        fail.assert_not_called()

    def test_optional_mode_also_pauses_during_compile(self):
        # 游戏已在运行但停在编译页（热更重启后）同样不能按 300s 判超时
        result, click, fail, _ = self._run(compile_until=400, title_at=400, optional=True)
        self.assertTrue(result)
        click.assert_called_once()
        fail.assert_not_called()

    def test_title_budget_restarts_after_compile(self):
        # 编译结束后标题页预算从 0 重新算：之后 299s 还没出现也不能判超时
        result, _click, fail, _ = self._run(compile_until=400, title_at=400 + 299)
        self.assertTrue(result)
        fail.assert_not_called()

    def test_compile_logs_are_throttled(self):
        _, _, _, logs = self._run(compile_until=400, title_at=400)
        compile_logs = [log for log in logs if SHADER_COMPILE_TEXT in log]
        # 每 HEARTBEAT_INTERVAL 秒一条心跳，不是每秒一条
        self.assertGreaterEqual(len(compile_logs), 400 // HEARTBEAT_INTERVAL)
        self.assertLess(len(compile_logs), 400 // HEARTBEAT_INTERVAL + 3)

    def test_stuck_compile_page_fails_after_cap(self):
        result, click, fail, _ = self._run(compile_until=10 ** 9, title_at=10 ** 9, step=60.0)
        self.assertIsNone(result)
        click.assert_not_called()
        fail.assert_called_once()
        self.assertIn(SHADER_COMPILE_TEXT, fail.call_args[0][0])
        self.assertIn(str(SHADER_COMPILE_MAX_SEC), fail.call_args[0][0])

    def test_shader_check_uses_lower_center_region_and_space_tolerant_match(self):
        task = FakeLauncher()
        region = SimpleNamespace(name="shader")
        # FakeLauncher 把 _shader_compiling 换成了桩，这里显式调真实实现
        with mock.patch.object(task, "box_of_screen", return_value=region) as box_of, \
                mock.patch.object(task, "ocr", return_value=[object()]) as ocr:
            self.assertTrue(LauncherTask._shader_compiling(task))
        box_of.assert_called_once_with(*SHADER_COMPILE_REGION)
        kwargs = ocr.call_args.kwargs
        self.assertIs(kwargs["box"], region)
        self.assertFalse(kwargs["log"])
        self.assertIsNotNone(kwargs["match"].search("正在编译着色 器,请耐心等待"))
        self.assertIsNone(kwargs["match"].search("CLICK TO START"))


class TitleIdleAndUpdateDialogTest(unittest.TestCase):
    """2026-12-16 实机 1.0.0.28：标题页待唤醒态与首次热更完成重启弹窗。"""

    box = SimpleNamespace(name="CLICKTOSTART", x=744, y=742, width=434, height=40)
    confirm = SimpleNamespace(name="确认", x=940, y=697, width=48, height=32)

    def test_idle_title_wakes_then_clicks_click_to_start(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", side_effect=[None, self.box]), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=True), \
                mock.patch.object(task, "_wake_title_screen") as wake, \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen())
        wake.assert_called_once()
        click.assert_called_once_with(self.box, after_sleep=2)
        self.assertTrue(any("待唤醒" in log for log in task.logs))

    def test_optional_wakes_idle_title_instead_of_skipping(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", side_effect=[None, self.box]), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=True), \
                mock.patch.object(task, "_wake_title_screen") as wake, \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen(optional=True))
        wake.assert_called_once()
        click.assert_called_once()

    def test_wake_clicks_bounded_then_times_out(self):
        task = FakeLauncher()
        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += seconds

        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=None), \
                mock.patch.object(task, "_title_menus_visible", return_value=True), \
                mock.patch.object(task, "_wake_title_screen") as wake, \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("timeout")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._handle_title_screen()
        self.assertEqual(wake.call_count, MAX_TITLE_WAKES)
        fail.assert_called_once()

    def test_wake_title_screen_clicks_mid_blank_region(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "box_of_screen", return_value="wake-region") as region, \
                mock.patch.object(task, "_slow_click_box") as slow:
            task._wake_title_screen()
        region.assert_called_once_with(*TITLE_WAKE_REGION)
        slow.assert_called_once_with("wake-region", hold=TITLE_WAKE_HOLD_SEC)

    def test_title_menus_visible_needs_two_menu_hits(self):
        task = FakeLauncher()
        hit = SimpleNamespace(name="公告")
        with mock.patch.object(task, "box_of_screen", return_value="menu-region") as region, \
                mock.patch.object(task, "ocr", return_value=[hit]):
            self.assertFalse(task._title_menus_visible())
        region.assert_called_once_with(0.9, 0.2, 1.0, 0.95)
        with mock.patch.object(task, "box_of_screen", return_value="menu-region"), \
                mock.patch.object(task, "ocr", return_value=[hit, SimpleNamespace(name="退出")]):
            self.assertTrue(task._title_menus_visible())

    def test_find_update_restart_dialog_needs_message_and_confirm(self):
        task = FakeLauncher()
        message = SimpleNamespace(name="更新已完成，请重新启动游戏", x=814, y=520, width=292, height=32)
        with mock.patch.object(task, "box_of_screen", return_value="dialog-region") as region:
            with mock.patch.object(task, "ocr", return_value=[self.confirm]):
                self.assertIsNone(task._find_update_restart_dialog())
            with mock.patch.object(task, "ocr", return_value=[message]):
                self.assertIsNone(task._find_update_restart_dialog())
            with mock.patch.object(task, "ocr", return_value=[message, self.confirm]):
                self.assertIs(task._find_update_restart_dialog(), self.confirm)
        region.assert_called_with(*UPDATE_DIALOG_REGION)

    def test_update_dialog_clicked_then_title_flow_continues(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", side_effect=[None, self.box]), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=self.confirm), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_handle_update_restart_dialog") as handle, \
                mock.patch.object(task, "_wait_title_gone", return_value=True), \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._handle_title_screen())
        handle.assert_called_once_with(self.confirm, 1)
        click.assert_called_once_with(self.box, after_sleep=2)

    def test_update_dialog_retries_capped(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_refresh_title_box", return_value=None), \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=self.confirm), \
                mock.patch.object(task, "_title_menus_visible", return_value=False), \
                mock.patch.object(task, "_handle_update_restart_dialog") as handle, \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("cap")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._handle_title_screen()
        self.assertEqual(handle.call_count, MAX_UPDATE_RESTARTS)
        fail.assert_called_once()

    def test_update_restart_dialog_clicks_waits_restart_and_reattaches(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_game_pids", return_value={111}), \
                mock.patch.object(task, "_slow_click_box") as slow, \
                mock.patch.object(task, "_wait_game_restarted", return_value=True) as wait, \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_safe_sleep") as settle, \
                mock.patch("tasks.launcher.time.time", return_value=0.0):
            task._handle_update_restart_dialog(self.confirm, 2)
        slow.assert_called_once_with(self.confirm)
        # 先等弹窗稳定再点，点完只等一轮验证窗口（不必等满 180s 才重试）
        wait.assert_called_once_with({111}, UPDATE_CLICK_VERIFY_SEC)
        attach.assert_called_once()
        self.assertEqual([c.args[0] for c in settle.call_args_list], [UPDATE_DIALOG_SETTLE_SEC, 1])
        self.assertTrue(any("第 2/3 次" in log for log in task.logs))
        self.assertTrue(any(f"第 1/{MAX_UPDATE_CLICKS} 次" in log for log in task.logs))

    def test_update_restart_dialog_retries_click_when_swallowed(self):
        """2026-12-19 实机 1.0.0.31：首次点击被弹窗动画吞掉 → 重新定位确认框再点。"""
        task = FakeLauncher()
        with mock.patch.object(task, "_game_pids", return_value={111}), \
                mock.patch.object(task, "_slow_click_box") as slow, \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=self.confirm) as find, \
                mock.patch.object(task, "_wait_game_restarted", side_effect=[False, True]) as wait, \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch("tasks.launcher.time.time", return_value=0.0):
            task._handle_update_restart_dialog(self.confirm, 1)
        self.assertEqual(slow.call_args_list, [mock.call(self.confirm), mock.call(self.confirm)])
        self.assertEqual(wait.call_args_list, [
            mock.call({111}, UPDATE_CLICK_VERIFY_SEC), mock.call({111}, UPDATE_CLICK_VERIFY_SEC)])
        find.assert_called_once()
        attach.assert_called_once()
        self.assertTrue(any(f"第 2/{MAX_UPDATE_CLICKS} 次" in log for log in task.logs))

    def test_update_restart_dialog_timeout_fails_without_reattach(self):
        task = FakeLauncher()
        state = {"now": 0.0}

        def fake_time():
            value = state["now"]
            state["now"] += 25.0
            return value

        with mock.patch.object(task, "_game_pids", return_value={111}), \
                mock.patch.object(task, "_slow_click_box") as slow, \
                mock.patch.object(task, "_find_update_restart_dialog", return_value=self.confirm), \
                mock.patch.object(task, "_wait_game_restarted", return_value=False), \
                mock.patch.object(task, "_attach_game") as attach, \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch("tasks.launcher.time.time", side_effect=fake_time), \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("timeout")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._handle_update_restart_dialog(self.confirm, 1)
        attach.assert_not_called()
        fail.assert_called_once()
        self.assertEqual(slow.call_count, MAX_UPDATE_CLICKS)

    def test_wait_game_restarted_requires_old_exit_then_new_pid(self):
        task = FakeLauncher()
        seq = [{111}, {111}, set(), {222}]
        state = {"i": 0, "now": 0.0}

        def fake_pids():
            value = seq[min(state["i"], len(seq) - 1)]
            state["i"] += 1
            return set(value)

        def fake_sleep(seconds):
            state["now"] += seconds

        with mock.patch.object(task, "_game_pids", side_effect=fake_pids), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: state["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=fake_sleep):
            self.assertTrue(task._wait_game_restarted({111}, 60))
        self.assertEqual(state["i"], 4)

    def test_wait_game_restarted_times_out_when_old_never_exits(self):
        task = FakeLauncher()
        state = {"now": 0.0}

        def fake_sleep(seconds):
            state["now"] += seconds

        with mock.patch.object(task, "_game_pids", return_value={111}), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: state["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=fake_sleep):
            self.assertFalse(task._wait_game_restarted({111}, 10))

    def test_wait_game_restarted_old_exits_but_no_new_pid_times_out(self):
        task = FakeLauncher()
        state = {"now": 0.0}

        def fake_sleep(seconds):
            state["now"] += seconds

        with mock.patch.object(task, "_game_pids", return_value=set()), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: state["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=fake_sleep):
            self.assertFalse(task._wait_game_restarted({111}, 10))

    def test_slow_click_box_uses_pynput_smooth_click_with_mapped_coords(self):
        task = FakeLauncher()
        interaction = mock.Mock(spec=PynputInteraction)
        interaction.capture = mock.Mock()
        interaction.capture.get_abs_cords = mock.Mock(return_value=(1100, 800))
        task._executor = SimpleNamespace(interaction=interaction)
        with mock.patch.object(task, "_ensure_foreground") as fg, \
                mock.patch.object(task, "_authorize_input") as auth, \
                mock.patch("tasks.launcher.pynput_slow_click") as slow:
            task._slow_click_box(self.confirm)
        fg.assert_called_once()
        auth.assert_called_once()
        interaction.capture.get_abs_cords.assert_called_once_with(964, 713)
        slow.assert_called_once_with(1100, 800, hold=GAME_DIALOG_HOLD_SEC)

    def test_slow_click_box_falls_back_to_framework_click(self):
        task = FakeLauncher()
        task._executor = SimpleNamespace(interaction=SimpleNamespace(capture=None))
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_authorize_input"), \
                mock.patch.object(task, "click") as click:
            task._slow_click_box(self.confirm)
        click.assert_called_once_with(964, 713, down_time=GAME_DIALOG_HOLD_SEC, after_sleep=1)

    def test_pynput_slow_click_moves_smoothly_then_holds(self):
        class _FakeMouse:
            def __init__(self):
                self._pos = (0, 100)
                self.positions = []
                self.events = []

            @property
            def position(self):
                return self._pos

            @position.setter
            def position(self, value):
                self._pos = value
                self.positions.append(value)

            def press(self, button):
                self.events.append(("press", button))

            def release(self, button):
                self.events.append(("release", button))

        fake = _FakeMouse()
        sleeps = []
        with mock.patch("pynput.mouse.Controller", return_value=fake), \
                mock.patch("tasks.launcher.time.sleep", side_effect=sleeps.append):
            pynput_slow_click(100, 50, hold=0.2)
        # 20 步平滑移动 + 落点复设，最后按住 hold 秒再松开
        self.assertEqual(fake.positions[-1], (100, 50))
        self.assertGreaterEqual(len(fake.positions), 20)
        self.assertEqual([event[0] for event in fake.events], ["press", "release"])
        self.assertIn(0.2, sleeps)


class MainWorldConfirmTest(unittest.TestCase):
    feature_cfg = {
        "Main World Features": "main_world_key_h,main_world_key_alt",
        "Main World Threshold": "0.70",
    }

    def test_enter_game_confirms_when_all_features_hit(self):
        task = FakeLauncher(self.feature_cfg)
        with mock.patch.object(task, "_handle_title_screen", return_value=False), \
                mock.patch.object(task, "next_frame"), \
                mock.patch.object(task, "find_one", return_value=object()) as find:
            task._enter_game(already_running=True)
        self.assertEqual(find.call_count, 2)
        self.assertTrue(any("已确认进入主世界" in log for log in task.logs))

    def test_enter_game_fails_when_any_feature_misses(self):
        task = FakeLauncher(self.feature_cfg)
        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += 30

        with mock.patch.object(task, "_handle_title_screen", return_value=False), \
                mock.patch.object(task, "next_frame"), \
                mock.patch.object(task, "find_one",
                                  side_effect=lambda name, threshold=0: name != "main_world_key_alt"), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("not in world")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._enter_game(already_running=True)
        fail.assert_called_once()
        self.assertIn("main_world_key_alt", fail.call_args[0][0])

    def test_enter_game_after_title_clicked_gives_full_loading_budget(self):
        # 已运行窗口走过标题页/弹窗流程 = 完整加载过程，主世界等待用 300s 预算而非 60s
        task = FakeLauncher(self.feature_cfg)
        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += 30

        with mock.patch.object(task, "_handle_title_screen", return_value=True), \
                mock.patch.object(task, "next_frame"), \
                mock.patch.object(task, "find_one", return_value=None), \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "_raise_enter_game_failed",
                                  side_effect=TaskDisabledException("not in world")) as fail:
            with self.assertRaises(TaskDisabledException):
                task._enter_game(already_running=True)
        self.assertGreaterEqual(clock["now"], 300)
        fail.assert_called_once()


class SafeSleepTest(unittest.TestCase):
    def test_safe_sleep_polls_check_enabled(self):
        task = FakeLauncher()
        with mock.patch("tasks.launcher.time.sleep", return_value=None):
            task._safe_sleep(0)
        self.assertGreaterEqual(task.executor.check_enabled_calls, 1)

    def test_safe_sleep_honours_elapsed_time(self):
        task = FakeLauncher()
        clock = {"now": 100.0}

        def fake_time():
            clock["now"] += 0.4
            return clock["now"]

        with mock.patch("tasks.launcher.time.time", side_effect=fake_time), \
                mock.patch("tasks.launcher.time.sleep", return_value=None):
            task._safe_sleep(1.0)
        self.assertGreaterEqual(task.executor.check_enabled_calls, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
