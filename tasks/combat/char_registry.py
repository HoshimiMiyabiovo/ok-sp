"""角色注册表与头像识别（对应 ok-ww 的 src/char/CharFactory.py）。

内置角色通过 ``register_character(角色类, 模板名)`` 注册：
 - 模板名是 ok-script 特征名（模板管线导出的头像切片，阈值 0.70），
  第一个模板名作为该角色的 canonical char_name；
- 支持同一角色多个模板名（如换装/改版头像）作为别名；
- 自定义队伍包在 4 个角色都识别成功后按 ``team.json`` 的类名覆盖为自定义类。

2026-12-17/12-20/12-26：已用 1080p 队伍轮盘实机帧（ok_templates/party_hud.png、party_hud_firtho.png、
party_hud_cinderella.png 等）标定侦探（女）/劳伦/阿芙/考狄莱/馨西亚二世/法索/灰姑娘/库拉蒂共 8 个头像模板；
小头像与菜单页装饰纹理的误匹配最高约 0.66，真实跨画面命中最低约 0.79，故阈值从 0.6 提高到 0.70（重标定时按这个分离度复核）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable

from tasks.combat.character import TEAM_SIZE, BaseChar, CharType, get_default_buff_time

logger = logging.getLogger(__name__)

CHAR_MATCH_THRESHOLD = 0.70


@dataclass(frozen=True)
class CharacterInfo:
    cls: type[BaseChar]
    canonical_name: str
    template_names: tuple[str, ...]
    char_type: CharType = CharType.MAIN_DPS
    buff_time: float | None = None

    @property
    def effective_buff_time(self) -> float:
        if self.buff_time is None:
            return get_default_buff_time(self.char_type)
        return float(self.buff_time)


# template_name -> CharacterInfo（同一角色多个模板名指向同一 info）
_character_entries: dict[str, CharacterInfo] = {}
_builtin_loaded = False


def load_builtin_characters() -> None:
    """首次使用时惰性导入 tasks.combat.characters 并调用 register_builtin_characters()。"""
    global _builtin_loaded
    if _builtin_loaded:
        return
    _builtin_loaded = True
    try:
        from tasks.combat import characters
        register_builtin = getattr(characters, "register_builtin_characters", None)
        if callable(register_builtin):
            register_builtin()
    except Exception as exc:
        logger.error(f"load builtin characters failed: {exc!r}")


def _task_log_info(task, message: str):
    log_info = getattr(task, "log_info", None)
    if callable(log_info):
        log_info(message)
    else:
        logger.info(message)


def register_character(
    char_cls: type[BaseChar],
    template_names: str | Iterable[str],
    char_type=CharType.MAIN_DPS,
    buff_time: float | None = None,
) -> CharacterInfo:
    """注册一个内置角色及其头像模板名（第一个模板名为 canonical char_name）。"""
    if not isinstance(char_cls, type) or not issubclass(char_cls, BaseChar):
        raise ValueError("char_cls must be a BaseChar subclass")
    if isinstance(template_names, str):
        names = (template_names,)
    else:
        names = tuple(template_names)
    if not names or any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("template_names must be non-empty strings")
    resolved_type = CharType(char_type or CharType.MAIN_DPS)
    info = CharacterInfo(
        cls=char_cls,
        canonical_name=names[0],
        template_names=names,
        char_type=resolved_type,
        buff_time=None if buff_time is None else float(buff_time),
    )
    for name in names:
        _character_entries[name] = info
    return info


def unregister_character(char_cls_or_name) -> None:
    if isinstance(char_cls_or_name, str):
        _character_entries.pop(char_cls_or_name, None)
        return
    for name in [name for name, info in _character_entries.items() if info.cls is char_cls_or_name]:
        _character_entries.pop(name, None)


def clear_characters() -> None:
    """清空注册表（测试隔离用）。"""
    _character_entries.clear()


def character_names() -> list[str]:
    """所有已注册模板名（find_best_match_in_box 的候选列表）。"""
    load_builtin_characters()
    return list(_character_entries.keys())


def available_character_names(task) -> list[str]:
    """已注册且当前运行时确实导出了模板切片的头像特征名。"""
    names = character_names()
    checker = getattr(task, "feature_exists", None)
    if not callable(checker):
        return names
    available = []
    for name in names:
        try:
            if checker(name):
                available.append(name)
        except Exception:
            available.append(name)
    return available


def get_character_info(name: str | None) -> CharacterInfo | None:
    if not name:
        return None
    load_builtin_characters()
    return _character_entries.get(name)


def registered_character_infos() -> list[CharacterInfo]:
    load_builtin_characters()
    infos: list[CharacterInfo] = []
    seen: set[int] = set()
    for info in _character_entries.values():
        if id(info) not in seen:
            seen.add(id(info))
            infos.append(info)
    return infos


def get_registered_class(class_name: str) -> type[BaseChar]:
    for info in registered_character_infos():
        if info.cls.__name__ == class_name:
            return info.cls
    raise KeyError(class_name)


def _find_registered_char(task, box, info: CharacterInfo):
    names = info.template_names
    if len(names) == 1:
        return task.find_one(names[0], box=box, threshold=CHAR_MATCH_THRESHOLD)
    return task.find_best_match_in_box(box, list(names), CHAR_MATCH_THRESHOLD)


def _build_char(task, info: CharacterInfo, index: int, confidence: float) -> BaseChar:
    return info.cls(
        task,
        index,
        char_name=info.canonical_name,
        confidence=confidence,
        char_type=info.char_type,
        buff_time=info.buff_time,
    )


def _apply_char_config(char: BaseChar, info: CharacterInfo) -> BaseChar:
    char.char_name = info.canonical_name
    char.set_char_type(info.char_type)
    char.set_buff_time(info.buff_time)
    return char


def get_char_by_pos(
    task,
    box,
    index: int,
    old_char: BaseChar | None = None,
    fallback_name: str | None = None,
) -> BaseChar:
    """识别第 index 个位置的角色；认不出返回旧对象、槽位记忆角色或 BaseChar 兜底。

    fallback_name：该槽位上次成功识别的模板名（BaseCombatTask._slot_char_memory）。
    战斗中头像会变暗（实测劳伦 0.48~0.59 不命中）或切人高亮变化，匹配失败时按记忆恢复
    角色类，避免槽位回落成没有专属输出轴的通用 BaseChar。
    """
    load_builtin_characters()
    if box is not None and _character_entries:
        if old_char is not None and old_char.confidence > 0.92 and old_char.char_name in _character_entries:
            info = _character_entries[old_char.char_name]
            found = _find_registered_char(task, box, info)
            if found:
                if not isinstance(old_char, info.cls):
                    return _build_char(task, info, index, float(getattr(found, "confidence", 0) or 0))
                return _apply_char_config(old_char, info)

        found = task.find_best_match_in_box(box, available_character_names(task), CHAR_MATCH_THRESHOLD)
        if found:
            info = _character_entries.get(found.name)
            if info is not None:
                return _build_char(task, info, index, float(getattr(found, "confidence", 0) or 0))

    if box is not None:
        _task_log_info(task, f"could not find char {index} box={box}")
    if old_char is not None and old_char.char_name in _character_entries:
        return old_char
    if fallback_name and fallback_name in _character_entries:
        info = _character_entries[fallback_name]
        _task_log_info(task, f"槽位 {index} 头像识别失败，沿用记忆角色 {fallback_name}")
        return _build_char(task, info, index, 0.0)
    if old_char is not None:
        return old_char
    return BaseChar(task, index, char_name=None)


def apply_team_char_classes(task, chars: list[BaseChar | None], root=None) -> list[BaseChar | None]:
    """4 名角色全部识别成功后，按自定义队伍包替换角色类（无自定义包时保持内置类）。"""
    if len(chars) != TEAM_SIZE or any(char is None for char in chars):
        return chars
    infos = [_character_entries.get(char.char_name) for char in chars]
    if any(info is None for info in infos):
        return chars
    builtin_classes = [info.cls for info in infos]

    from tasks.combat.custom_team import load_team_char_class, normalize_team

    try:
        team = normalize_team(builtin_classes)
    except ValueError:
        return chars
    for index, (char, builtin_cls) in enumerate(zip(chars, builtin_classes)):
        desired_cls = load_team_char_class(builtin_cls, team, root=root)
        if type(char) is desired_cls:
            continue
        replacement = desired_cls(
            task,
            char.index,
            char_name=char.char_name,
            confidence=char.confidence,
            char_type=char.char_type,
            buff_time=char.buff_time,
        )
        replacement.__dict__.update(char.__dict__)
        chars[index] = replacement
    return chars
