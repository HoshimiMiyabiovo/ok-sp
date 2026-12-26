"""导航进度存储：原子写、10 份滚动备份、损坏自动恢复、25 条可撤销历史、Gucia JSON 互通。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Iterable, Optional
import uuid


class ProgressValidationError(ValueError):
    """进度 JSON 格式校验失败。"""


@dataclass(frozen=True)
class UndoEntry:
    """单条可撤销自动标点记录。"""

    entry_id: str
    marker_ids: tuple[str, ...]
    action: str  # mark | unmark
    source: str
    timestamp: float
    previous_states: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "marker_ids": list(self.marker_ids),
            "action": self.action,
            "source": self.source,
            "timestamp": round(self.timestamp, 3),
        }


class ProgressStore:
    """线程安全的收集进度存储（兼容 Gucia 进度 JSON，保留 notes 等扩展字段）。"""

    SCHEMA_VERSION = 1
    MAX_HISTORY = 25

    def __init__(
        self,
        path: str | Path = "configs/nav-progress.json",
        backup_dir: str | Path = "configs/nav-backups",
        *,
        max_backups: int = 10,
        backup_interval_sec: float = 300.0,
    ) -> None:
        self._path = Path(path)
        self._backup_dir = Path(backup_dir)
        self._max_backups = max(1, int(max_backups))
        self._backup_interval_sec = max(0.0, float(backup_interval_sec))
        self._lock = threading.RLock()
        self._collected: set[str] = set()
        self._manual_touched: dict[str, float] = {}
        self._extras: dict[str, Any] = {}
        self._history: deque[UndoEntry] = deque(maxlen=self.MAX_HISTORY)
        self._last_backup_ts = 0.0
        self.recovered_from: Optional[str] = None
        self._load()

    @property
    def path(self) -> Path:
        return self._path

    def collected_ids(self) -> set[str]:
        with self._lock:
            return set(self._collected)

    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return [entry.to_dict() for entry in reversed(self._history)]

    def _serialize(self) -> dict[str, Any]:
        data = dict(self._extras)
        data["version"] = self.SCHEMA_VERSION
        data["collected"] = sorted(self._collected)
        data["updated_at"] = round(time.time(), 3)
        return data

    def _parse_payload(self, raw: Any) -> tuple[set[str], dict[str, Any]]:
        if isinstance(raw, list):
            return {str(item) for item in raw if str(item).strip()}, {}
        if not isinstance(raw, dict):
            raise ProgressValidationError("进度文件顶层必须是 JSON 对象或数组")
        collected_raw = raw.get("collected")
        if collected_raw is None:
            collected: set[str] = set()
        elif isinstance(collected_raw, list):
            collected = {str(item) for item in collected_raw if str(item).strip()}
        elif isinstance(collected_raw, dict):
            collected = {str(k) for k, v in collected_raw.items() if v}
        else:
            raise ProgressValidationError("collected 字段必须是数组或映射")
        extras = {
            k: v for k, v in raw.items() if k not in ("version", "collected", "updated_at")
        }
        return collected, extras

    def _list_backups(self) -> list[Path]:
        if not self._backup_dir.is_dir():
            return []
        files = sorted(self._backup_dir.glob("progress_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return files

    def _create_backup(self, *, force: bool = False) -> Optional[Path]:
        if not self._path.is_file():
            return None
        now = time.time()
        if not force and (now - self._last_backup_ts) < self._backup_interval_sec:
            return None
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        target = self._backup_dir / f"progress_{stamp}_{int((now % 1) * 1000):03d}.json"
        shutil.copy2(self._path, target)
        self._last_backup_ts = now
        for old in self._list_backups()[self._max_backups :]:
            try:
                old.unlink()
            except OSError:
                pass
        return target

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            self._collected, self._extras = self._parse_payload(raw)
            return
        except (OSError, ValueError, ProgressValidationError):
            corrupt_copy = self._path.with_suffix(self._path.suffix + ".corrupt")
            try:
                shutil.copy2(self._path, corrupt_copy)
            except OSError:
                pass
        # 损坏时从最新有效滚动备份恢复
        for candidate in self._list_backups():
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                self._collected, self._extras = self._parse_payload(raw)
                self.recovered_from = str(candidate)
                self._save(force_backup=False)
                return
            except (OSError, ValueError, ProgressValidationError):
                continue
        raise ProgressValidationError(f"进度文件 {self._path} 损坏且无可用备份")

    def _save(self, *, force_backup: bool = False) -> None:
        self._create_backup(force=force_backup)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(self._serialize(), handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self._path)

    def mark(self, marker_id: str, *, source: str = "manual") -> UndoEntry:
        mid = str(marker_id or "").strip()
        if not mid:
            raise ProgressValidationError("marker_id 不能为空")
        with self._lock:
            now = time.time()
            prev = mid in self._collected
            self._collected.add(mid)
            if source == "manual":
                self._manual_touched[mid] = now
            entry = UndoEntry(
                entry_id=uuid.uuid4().hex[:10],
                marker_ids=(mid,),
                action="mark",
                source=source,
                timestamp=now,
                previous_states={mid: prev},
            )
            self._history.append(entry)
            self._save()
            return entry

    def unmark(self, marker_id: str, *, source: str = "manual") -> UndoEntry:
        mid = str(marker_id or "").strip()
        if not mid:
            raise ProgressValidationError("marker_id 不能为空")
        with self._lock:
            now = time.time()
            prev = mid in self._collected
            self._collected.discard(mid)
            if source == "manual":
                self._manual_touched[mid] = now
            entry = UndoEntry(
                entry_id=uuid.uuid4().hex[:10],
                marker_ids=(mid,),
                action="unmark",
                source=source,
                timestamp=now,
                previous_states={mid: prev},
            )
            self._history.append(entry)
            self._save()
            return entry

    def batch_mark(self, marker_ids: Iterable[str], *, collected: bool = True, source: str = "batch") -> UndoEntry:
        ids = tuple(dict.fromkeys(str(m).strip() for m in (marker_ids or ()) if str(m).strip()))
        with self._lock:
            now = time.time()
            prev = {mid: (mid in self._collected) for mid in ids}
            for mid in ids:
                if collected:
                    self._collected.add(mid)
                else:
                    self._collected.discard(mid)
                if source == "manual":
                    self._manual_touched[mid] = now
            entry = UndoEntry(
                entry_id=uuid.uuid4().hex[:10],
                marker_ids=ids,
                action="mark" if collected else "unmark",
                source=source,
                timestamp=now,
                previous_states=prev,
            )
            if ids:
                self._history.append(entry)
                self._save()
            return entry

    def undo(self, entry_id: Optional[str] = None) -> dict[str, Any]:
        """撤销最近一条或指定记录；若该点在自动标点后已被手动修改，则跳过保护新进度。"""
        with self._lock:
            if not self._history:
                return {"ok": False, "reason": "无可撤销记录", "restored": [], "protected": []}
            target_idx = None
            if entry_id is None:
                target_idx = len(self._history) - 1
            else:
                for idx in range(len(self._history) - 1, -1, -1):
                    if self._history[idx].entry_id == entry_id:
                        target_idx = idx
                        break
            if target_idx is None:
                return {"ok": False, "reason": "未找到对应撤销记录", "restored": [], "protected": []}
            items = list(self._history)
            entry = items.pop(target_idx)
            self._history = deque(items, maxlen=self.MAX_HISTORY)
            restored = []
            protected = []
            for mid in entry.marker_ids:
                if entry.source == "auto" and self._manual_touched.get(mid, 0.0) > entry.timestamp:
                    protected.append(mid)
                    continue
                if entry.previous_states.get(mid, False):
                    self._collected.add(mid)
                else:
                    self._collected.discard(mid)
                restored.append(mid)
            self._save()
            return {
                "ok": True,
                "entry_id": entry.entry_id,
                "restored": restored,
                "protected": protected,
            }

    def export_gucia_json(self) -> dict[str, Any]:
        with self._lock:
            return self._serialize()

    def import_gucia_json(self, payload: Any) -> int:
        """导入 Gucia 兼容进度 JSON（导入前强制备份，保留 notes 等扩展字段）。"""
        collected, extras = self._parse_payload(payload)
        with self._lock:
            self._create_backup(force=True)
            self._collected = collected
            self._extras.update(extras)
            self._save(force_backup=False)
            return len(self._collected)
