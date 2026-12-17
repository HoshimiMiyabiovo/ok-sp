#!/usr/bin/env python3
"""Repository privacy and size hygiene gate.

Scans tracked and untracked-but-not-ignored working-tree files, and optionally
reachable Git history objects. Intentional redacted template screenshots under
ok_templates/ and assets/templates/ are whitelisted up to 8 MiB; all other
images and files are capped at 2 MiB.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent

TEMPLATE_WHITELIST_DIRS = ("ok_templates/", "assets/templates/")
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_TEMPLATE_IMAGE_BYTES = 8 * 1024 * 1024
MAX_BLOB_BYTES = 2 * 1024 * 1024

IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff", ".ico", ".svg",
}
BINARY_IMAGE_EXTS = IMAGE_EXTS - {".svg"}
TEXT_SCAN_SKIP_EXTS = BINARY_IMAGE_EXTS | {
    ".npz", ".npy", ".pyc", ".pyo", ".zip", ".gz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".pyd", ".bin", ".pdf", ".woff", ".woff2",
    ".ttf", ".otf", ".mp3", ".mp4", ".mov", ".webm", ".wav", ".db", ".sqlite",
    ".parquet", ".xlsx", ".docx", ".pptx",
}

WALK_SKIP_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", "logs", "screenshots",
    "cache", "output", ".ruff_cache", ".mypy_cache", ".pytest_cache",
    ".idea", ".vscode", "Microsoft", "node_modules", ".dsh-tmp", "custom_teams",
}

# Fictional paths used by tests/test_launcher.py. Only files under tests/ may use them.
ALLOWED_TEST_PATH_ROOTS = tuple(
    f"{drive}:{chr(92)}{name}".lower()
    for drive in ("D",)
    for name in ("Game", "NoSuchDir", "x", "Other")
)

# Structural patterns: never embed real personal values or literal sample leaks here.
_UID_TAG_PATTERN = (
    r"(?<![A-Za-z0-9_])"
    + "UI"
    + r"D(?![A-Za-z0-9_])"
    + r"\s*[:：=]?\s*"
    + r"(?<!\d)\d{6,12}(?!\d)"
)
_WINDOWS_USER_HOME_PATTERN = (
    r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+Users[\\/]+"
    r"(?!<user>|example|username|your_user|user\b|public\b|default\b|shared\b|\.\.\.)"
    r"[A-Za-z0-9._-]+"
)
_MACOS_USER_HOME_PATTERN = (
    r"(?<![A-Za-z0-9_.-])/Users/"
    r"(?!<user>|example|username|your_user|user\b|shared\b|\.\.\.)"
    r"[A-Za-z0-9._-]+"
)
_LOCAL_ABS_DRIVE_PATH_PATTERN = (
    r"(?<![A-Za-z0-9_])[C-Zc-z]:[\\/]+"
    r"(?:[A-Za-z0-9_.\-\u4e00-\u9fff]+(?:[\\/]+[A-Za-z0-9_.\-\u4e00-\u9fff]+)*)?"
)
_WINDOWS_HOSTNAME_PATTERN = (
    r"\b(?:DESKTOP|LAPTOP|WIN)-(?=[A-Z0-9]*\d)[A-Z0-9]{3,}\b"
)
_GITHUB_TOKEN_PATTERN = (
    r"(?<![A-Za-z0-9_])(?:"
    + "gh"
    + r"[pousr]_[A-Za-z0-9]{8,}|github"
    + r"_pat_[A-Za-z0-9_]{8,})(?![A-Za-z0-9_])"
)
_PRIVATE_KEY_PATTERN = (
    "-----BE"
    + "GIN [A-Z0-9 ]*PRIV"
    + "ATE KEY"
    + r"(?: BLOCK)?-----"
)
_AWS_ACCESS_KEY_PATTERN = r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])"

PRIVACY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GAME_UID_TAG", re.compile(_UID_TAG_PATTERN, re.IGNORECASE)),
    ("WINDOWS_USER_HOME", re.compile(_WINDOWS_USER_HOME_PATTERN, re.IGNORECASE)),
    ("MACOS_USER_HOME", re.compile(_MACOS_USER_HOME_PATTERN, re.IGNORECASE)),
    ("LOCAL_ABS_DRIVE_PATH", re.compile(_LOCAL_ABS_DRIVE_PATH_PATTERN)),
    ("WINDOWS_HOSTNAME", re.compile(_WINDOWS_HOSTNAME_PATTERN, re.IGNORECASE)),
    ("GITHUB_TOKEN", re.compile(_GITHUB_TOKEN_PATTERN)),
    ("PRIVATE_KEY", re.compile(_PRIVATE_KEY_PATTERN)),
    ("AWS_ACCESS_KEY_ID", re.compile(_AWS_ACCESS_KEY_PATTERN)),
]


def _normalize_path_text(text: str) -> str:
    return re.sub(r"[\\/]+", r"\\", text.strip().lower())


def _normalize_rel_path(rel_path: str) -> str:
    rel = rel_path.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel.lower()


def _is_under_tests(rel_path: str) -> bool:
    return _normalize_rel_path(rel_path).startswith("tests/")


def is_allowed_test_path(rel_path: str, matched: str) -> bool:
    """Allow the fictional D-drive test paths only in files under tests/."""
    if not _is_under_tests(rel_path):
        return False
    normalized = _normalize_path_text(matched)
    return any(
        normalized == root or normalized.startswith(root + "\\")
        for root in ALLOWED_TEST_PATH_ROOTS
    )


def _is_windows_users_path(matched: str) -> bool:
    normalized = _normalize_path_text(matched)
    return bool(re.match(r"^[a-z]:\\users(?:\\|$)", normalized))


def _has_windows_drive_prefix(line: str, start: int) -> bool:
    """Return True when line[start:] is preceded by a Windows drive prefix."""
    idx = start
    while idx > 0 and line[idx - 1] == "/":
        idx -= 1
    if idx < 2 or line[idx - 1] != ":":
        return False
    letter = line[idx - 2]
    if not (letter.isascii() and letter.isalpha()):
        return False
    return idx == 2 or not (line[idx - 3].isalnum() or line[idx - 3] == "_")


def is_template_asset(rel_path: str) -> bool:
    rel = _normalize_rel_path(rel_path)
    return any(rel.startswith(prefix) for prefix in TEMPLATE_WHITELIST_DIRS)


def image_size_limit(rel_path: str) -> int:
    return MAX_TEMPLATE_IMAGE_BYTES if is_template_asset(rel_path) else MAX_IMAGE_BYTES


def scan_text_content(
    content: str,
    label: str,
    extra_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    *,
    path: str | None = None,
) -> list[str]:
    """Scan text content and return human-readable privacy findings."""
    issues: list[str] = []
    rel_path = path if path is not None else label
    patterns = PRIVACY_PATTERNS + list(extra_patterns or [])
    for lineno, line in enumerate(content.splitlines(), start=1):
        for rule_name, rx in patterns:
            for match in rx.finditer(line):
                snippet = match.group(0)
                if rule_name == "LOCAL_ABS_DRIVE_PATH":
                    if _is_windows_users_path(snippet):
                        continue
                    if is_allowed_test_path(rel_path, snippet):
                        continue
                if rule_name == "MACOS_USER_HOME" and _has_windows_drive_prefix(line, match.start()):
                    continue
                if len(snippet) > 60:
                    snippet = snippet[:57] + "..."
                issues.append(f"[PRIVACY:{rule_name}] {label}:{lineno} matched `{snippet}`")
                break
    return issues


def _run_git(args: list[str], cwd: Path, *, input_text: str | None = None):
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=str(cwd),
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None


def _run_git_bytes(args: list[str], cwd: Path):
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=str(cwd),
            capture_output=True,
            check=False,
        )
    except OSError:
        return None


def _git_worktree_root(repo_root: Path) -> Path | None:
    proc = _run_git(["rev-parse", "--show-toplevel"], repo_root)
    if proc is None or proc.returncode != 0:
        return None
    top = proc.stdout.strip()
    if not top:
        return None
    try:
        top_path = Path(top).resolve()
        root_path = repo_root.resolve()
    except OSError:
        return None
    return top_path if top_path == root_path else None


def _git_paths(repo_root: Path, args: list[str]) -> list[str] | None:
    proc = _run_git_bytes(["ls-files", *args, "-z"], repo_root)
    if proc is None or proc.returncode != 0:
        return None
    return [os.fsdecode(item) for item in proc.stdout.split(b"\0") if item]


def _skip_walk_dir(name: str) -> bool:
    return (
        name in WALK_SKIP_DIRS
        or name.startswith("tmp")
        or name.startswith("_combat_tmp_")
    )


def _skip_walk_file(rel_path: str) -> bool:
    """Skip runtime-only config files that .gitignore keeps out of the repo."""
    rel = _normalize_rel_path(rel_path)
    if rel == ".git":
        return True
    if rel.startswith("configs/custom_teams/"):
        return True
    if rel.startswith("configs/") and "/" not in rel[len("configs/"):]:
        name = rel[len("configs/"):]
        return name in {
            "_ok.json", "devices.json", "notification.json", "daily-pending.json",
        } or name.endswith("task.json")
    return False


def _iter_working_files(repo_root: Path, tracked_only: bool = True) -> Iterable[Path]:
    if tracked_only and _git_worktree_root(repo_root) is not None:
        tracked = _git_paths(repo_root, [])
        untracked = _git_paths(repo_root, ["--others", "--exclude-standard"])
        if tracked is not None and untracked is not None:
            seen: set[str] = set()
            for rel in [*tracked, *untracked]:
                if rel in seen:
                    continue
                seen.add(rel)
                path = repo_root / rel
                if path.is_file():
                    yield path
            return

    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(d for d in dirnames if not _skip_walk_dir(d))
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            try:
                rel = path.relative_to(repo_root).as_posix()
            except ValueError:
                rel = filename
            if _skip_walk_file(rel):
                continue
            yield path


def _looks_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def check_working_tree(
    repo_root: Path = REPO_ROOT,
    tracked_only: bool = True,
    extra_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
) -> list[str]:
    """Scan tracked + untracked non-ignored files; fall back to os.walk without Git."""
    repo_root = Path(repo_root)
    issues: list[str] = []
    extra = list(extra_patterns or [])
    for path in _iter_working_files(repo_root, tracked_only=tracked_only):
        try:
            rel = path.relative_to(repo_root).as_posix()
        except ValueError:
            continue
        ext = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError as exc:
            issues.append(f"[IO] Could not stat {rel}: {exc}")
            continue

        if ext in IMAGE_EXTS:
            limit = image_size_limit(rel)
            if size > limit:
                issues.append(
                    f"[BINARY:IMAGE] {rel} ({size / (1024 * 1024):.2f} MiB) exceeds "
                    f"{limit / (1024 * 1024):.0f} MiB image limit"
                )
                continue
            if ext in BINARY_IMAGE_EXTS:
                continue
        elif size > MAX_BLOB_BYTES:
            issues.append(
                f"[BINARY:LARGE] {rel} ({size / (1024 * 1024):.2f} MiB) exceeds "
                f"{MAX_BLOB_BYTES / (1024 * 1024):.0f} MiB limit"
            )
            continue

        if ext in TEXT_SCAN_SKIP_EXTS:
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            issues.append(f"[IO] Could not read {rel}: {exc}")
            continue
        if _looks_binary(data):
            continue
        text = data.decode("utf-8", errors="ignore")
        issues.extend(scan_text_content(text, rel, extra))
    return issues


def _read_git_blob(repo_root: Path, oid: str) -> bytes | None:
    proc = _run_git_bytes(["cat-file", "-p", oid], repo_root)
    if proc is None or proc.returncode != 0:
        return None
    return proc.stdout


def check_git_history(
    repo_root: Path = REPO_ROOT,
    extra_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
) -> list[str]:
    """Scan reachable Git history blobs for privacy leaks and oversized files."""
    repo_root = Path(repo_root)
    issues: list[str] = []
    extra = list(extra_patterns or [])
    if _git_worktree_root(repo_root) is None:
        return issues

    rev_proc = _run_git(["rev-list", "--objects", "--branches", "--tags", "HEAD"], repo_root)
    if rev_proc is None or rev_proc.returncode != 0:
        return issues
    oid_paths: dict[str, list[str]] = {}
    for line in rev_proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        oid = parts[0]
        path_str = parts[1] if len(parts) > 1 else ""
        oid_paths.setdefault(oid, []).append(path_str)
    if not oid_paths:
        return issues

    check_proc = _run_git(
        ["cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
        repo_root,
        input_text="\n".join(oid_paths) + "\n",
    )
    if check_proc is None or check_proc.returncode != 0:
        return issues

    text_cache: dict[str, str | None] = {}
    for line in check_proc.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        oid, otype, size_str = parts
        if otype != "blob":
            continue
        try:
            size = int(size_str)
        except ValueError:
            continue
        for path_str in oid_paths.get(oid, [oid]):
            ext = Path(path_str).suffix.lower() if path_str else ""
            if ext in IMAGE_EXTS:
                limit = image_size_limit(path_str)
                if size > limit:
                    issues.append(
                        f"[HISTORY:IMAGE] {path_str or oid} ({size / (1024 * 1024):.2f} MiB, "
                        f"blob {oid[:8]}) exceeds {limit / (1024 * 1024):.0f} MiB image limit"
                    )
                    continue
                if ext in BINARY_IMAGE_EXTS:
                    continue
            elif size > MAX_BLOB_BYTES:
                issues.append(
                    f"[HISTORY:LARGE] {path_str or oid} ({size / (1024 * 1024):.2f} MiB, "
                    f"blob {oid[:8]}) exceeds {MAX_BLOB_BYTES / (1024 * 1024):.0f} MiB limit"
                )
                continue

            if ext in TEXT_SCAN_SKIP_EXTS:
                continue
            if oid not in text_cache:
                data = _read_git_blob(repo_root, oid)
                if data is None or _looks_binary(data):
                    text_cache[oid] = None
                else:
                    text_cache[oid] = data.decode("utf-8", errors="ignore")
            text = text_cache[oid]
            if not text:
                continue
            label = f"git:{oid[:8]}:{path_str}"
            hits = scan_text_content(text, label, extra, path=path_str)
            if hits:
                issues.extend(hits[:3])
                if len(hits) > 3:
                    issues.append(
                        f"[HISTORY:MORE] git:{oid[:8]}:{path_str} had {len(hits) - 3} more privacy matches"
                    )
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check repository privacy patterns and oversized files."
    )
    parser.add_argument("--history", action="store_true", help="Also scan reachable Git history objects.")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root to scan (default: this checkout).")
    parser.add_argument("--max-print", type=int, default=60, help="Maximum findings to print.")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except (OSError, ValueError):
            pass

    root = Path(args.root)
    issues = check_working_tree(root)
    if args.history:
        issues.extend(check_git_history(root))

    if issues:
        print(f"HYGIENE CHECK FAILED: {len(issues)} issue(s) found.")
        limit = max(0, args.max_print)
        for issue in issues[:limit]:
            print("  -", issue)
        if len(issues) > limit:
            print(f"  ... and {len(issues) - limit} more.")
        return 1

    print("HYGIENE CHECK PASSED: zero privacy leaks, no oversized files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
