"""自定义队伍代码包（对应 ok-ww 的 src/char/CustomCharLoader.py，精简版）。

目录布局（configs/custom_teams/ 已被 .gitignore 忽略，见 README 说明）：
    configs/custom_teams/<A__B__C__D>/
        team.json
        A.py   # class A(BaseChar): ...
        B.py
        C.py
        D.py

- 目录名 = 四个角色**类名**按字母序（不区分大小写）用 "__" 连接（公测 4 人队）；
- A.py 与内置类源码完全相同时视为「未自定义」，直接返回内置类；
- 文件按 mtime_ns + size 缓存，保存/外部修改后下一次战斗加载时热重载；
- 加载前校验：能编译、顶层定义同名类、继承 BaseChar；失败日志报错并退回内置类。
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import logging
import shutil
from pathlib import Path

from ok import Config

from tasks.combat.character import TEAM_SIZE, BaseChar

logger = logging.getLogger(__name__)

CUSTOM_TEAM_FOLDER = "custom_teams"
TEAM_MANIFEST_FILE = "team.json"
MAX_CHAR_CODE_BYTES = 2_000_000

_team_class_cache: dict[tuple[str, str], tuple[int, int, type[BaseChar]]] = {}
_builtin_code_cache: dict[type[BaseChar], str] = {}


def _get_class_name(char_cls_or_name) -> str:
    return char_cls_or_name if isinstance(char_cls_or_name, str) else char_cls_or_name.__name__


def normalize_team(team) -> tuple[str, ...]:
    if isinstance(team, str):
        names = [team]
    else:
        names = [_get_class_name(char) for char in team]
    unique = sorted({name.strip() for name in names if name and name.strip()}, key=str.casefold)
    if len(unique) != TEAM_SIZE:
        raise ValueError(f"A team must contain {TEAM_SIZE} different characters")
    return tuple(unique)


def get_team_key(team) -> str:
    return "__".join(normalize_team(team))


def get_custom_team_root(create: bool = False, root=None) -> Path:
    if root is None:
        folder = Path(Config.config_folder) / CUSTOM_TEAM_FOLDER
    else:
        folder = Path(root)
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def get_custom_team_folder(team, create: bool = False, root=None) -> Path:
    folder = get_custom_team_root(root=root) / get_team_key(team)
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def get_team_char_file(team, char_cls_or_name, root=None) -> Path:
    class_names = normalize_team(team)
    class_name = _get_class_name(char_cls_or_name)
    if class_name not in class_names:
        raise ValueError(f"{class_name} is not in this team")
    return get_custom_team_folder(class_names, root=root) / f"{class_name}.py"


def read_builtin_char_code(char_cls: type[BaseChar]) -> str:
    cached = _builtin_code_cache.get(char_cls)
    if cached is not None:
        return cached
    path = inspect.getsourcefile(char_cls)
    if not path:
        raise RuntimeError(f"Cannot find source file for {char_cls.__name__}")
    code = Path(path).read_text(encoding="utf-8")
    _builtin_code_cache[char_cls] = code
    return code


def _default_team_manifest(team) -> dict:
    class_names = normalize_team(team)
    return {
        "name": ", ".join(class_names),
        "description": "",
        "author": "",
        "version": "",
        "team": ", ".join(class_names),
    }


def read_team_manifest(team, root=None) -> dict:
    class_names = normalize_team(team)
    default = _default_team_manifest(class_names)
    path = get_custom_team_folder(class_names, root=root) / TEAM_MANIFEST_FILE
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.warning(f"read_team_manifest failed path={path}: {exc!r}")
            data = None
        if isinstance(data, dict):
            default.update(data)
    return default


def write_team_manifest(team, manifest: dict, root=None) -> Path:
    path = get_custom_team_folder(normalize_team(team), create=True, root=root) / TEAM_MANIFEST_FILE
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _registered_char_classes() -> dict[str, type[BaseChar]]:
    from tasks.combat.char_registry import registered_character_infos

    return {info.cls.__name__: info.cls for info in registered_character_infos()}


def create_custom_team(team, root=None) -> Path:
    """从内置角色源码复制出一套自定义队伍包（副本与内置源码一致 = 暂未自定义）。"""
    class_names = normalize_team(team)
    folder = get_custom_team_folder(class_names, root=root)
    if folder.exists():
        raise ValueError("This team already exists")
    registered = _registered_char_classes()
    missing = [name for name in class_names if name not in registered]
    if missing:
        raise ValueError(f"Unknown character: {missing[0]}")
    folder.mkdir(parents=True)
    try:
        for class_name in class_names:
            (folder / f"{class_name}.py").write_text(
                read_builtin_char_code(registered[class_name]), encoding="utf-8"
            )
        (folder / TEAM_MANIFEST_FILE).write_text(
            json.dumps(_default_team_manifest(class_names), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    clear_team_char_cache(class_names)
    return folder


def list_custom_teams(root=None) -> list[tuple[str, ...]]:
    base = get_custom_team_root(root=root)
    try:
        if not base.exists():
            return []
        folders = list(base.iterdir())
    except OSError as exc:
        logger.warning(f"list custom teams failed for {base}: {exc!r}")
        return []
    teams: list[tuple[str, ...]] = []
    for folder in folders:
        try:
            if not folder.is_dir():
                continue
            class_names = normalize_team(folder.name.split("__"))
            if all((folder / f"{name}.py").is_file() for name in class_names):
                teams.append(class_names)
        except ValueError:
            continue
        except OSError as exc:
            logger.warning(f"skip unreadable custom team folder {folder}: {exc!r}")
    return sorted(teams, key=lambda team: tuple(name.casefold() for name in team))


def read_team_char_code(team, char_cls, root=None) -> str:
    path = get_team_char_file(team, char_cls, root=root)
    if path.exists():
        return path.read_text(encoding="utf-8")
    return read_builtin_char_code(char_cls)


def _validate_character_code(code: str, class_name: str, path) -> None:
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Character code must be non-empty text")
    if len(code.encode("utf-8")) > MAX_CHAR_CODE_BYTES:
        raise ValueError("Character code is too large")
    try:
        tree = ast.parse(code, filename=str(path))
    except SyntaxError as exc:
        raise ValueError(f"Character code syntax error: {exc}") from exc
    if not any(isinstance(node, ast.ClassDef) and node.name == class_name for node in tree.body):
        raise ValueError(f"Custom code must define class {class_name}")
    compile(tree, str(path), "exec")


def _load_class_from_file(base_cls: type[BaseChar], path: Path, module_name: str) -> type[BaseChar]:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load custom char module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    custom_cls = getattr(module, base_cls.__name__, None)
    if custom_cls is None:
        raise RuntimeError(f"Custom code must define class {base_cls.__name__}")
    if not isinstance(custom_cls, type) or not issubclass(custom_cls, BaseChar) or custom_cls is BaseChar:
        raise RuntimeError(f"{base_cls.__name__} must inherit BaseChar")
    return custom_cls


def _load_team_char_class_from_file(base_cls: type[BaseChar], team, path: Path) -> type[BaseChar]:
    team_key = get_team_key(team)
    cache_key = (team_key, base_cls.__name__)
    stat = path.stat()
    cached = _team_class_cache.get(cache_key)
    if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        return cached[2]
    module_name = f"ok_sp_team_{team_key}_{base_cls.__name__}_{stat.st_mtime_ns}"
    custom_cls = _load_class_from_file(base_cls, path, module_name)
    _team_class_cache[cache_key] = (stat.st_mtime_ns, stat.st_size, custom_cls)
    return custom_cls


def load_team_char_class(char_cls: type[BaseChar], team, root=None) -> type[BaseChar]:
    class_names = normalize_team(team)
    if char_cls.__name__ not in class_names:
        return char_cls
    path = get_custom_team_folder(class_names, root=root) / f"{char_cls.__name__}.py"
    if not path.is_file():
        return char_cls
    try:
        if path.read_text(encoding="utf-8") == read_builtin_char_code(char_cls):
            return char_cls
        return _load_team_char_class_from_file(char_cls, class_names, path)
    except Exception as exc:
        logger.error(f"load team character class failed for {char_cls.__name__}: {exc!r}")
        clear_team_char_cache(class_names, char_cls)
        return char_cls


def save_team_char_code(team, char_cls: type[BaseChar], code: str, root=None) -> Path:
    """校验并保存单个角色代码；失败回滚旧文件并恢复内置类。"""
    class_names = normalize_team(team)
    class_name = _get_class_name(char_cls)
    if class_name not in class_names:
        raise ValueError(f"{class_name} is not in this team")
    path = get_team_char_file(class_names, class_name, root=root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _validate_character_code(code, class_name, path)
    old_code = path.read_text(encoding="utf-8") if path.exists() else None
    try:
        path.write_text(code, encoding="utf-8")
        clear_team_char_cache(class_names, char_cls)
        _load_team_char_class_from_file(char_cls, class_names, path)
    except Exception as exc:
        if old_code is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(old_code, encoding="utf-8")
        clear_team_char_cache(class_names, char_cls)
        if isinstance(exc, (ValueError, RuntimeError)):
            raise
        raise RuntimeError(f"failed to load custom character code: {exc}") from exc
    return path


def clear_team_char_cache(team=None, char_cls_or_name=None) -> None:
    _builtin_code_cache.clear()
    if team is None:
        _team_class_cache.clear()
        return
    team_key = get_team_key(team)
    if char_cls_or_name is None:
        for key in [key for key in _team_class_cache if key[0] == team_key]:
            _team_class_cache.pop(key, None)
    else:
        _team_class_cache.pop((team_key, _get_class_name(char_cls_or_name)), None)
