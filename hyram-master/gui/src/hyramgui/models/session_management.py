"""Safe inventory and retention planning for HyRAM-created GUI sessions.

This module deliberately does not delete files.  A retention policy produces a
plan only, and is disabled by default.  Only direct ``session_*`` children of
the supplied application data directory with a valid HyRAM marker are managed.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import stat
from uuid import uuid4


MARKER_FILENAME = ".hyram-session.json"
MARKER_APPLICATION = "HyRAM+"
MARKER_SCHEMA_VERSION = 1
_SESSION_NAME = re.compile(
    r"session_(\d{8})_(\d{6})(?:_(\d{6})_([0-9a-f]{32}))?\Z")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@dataclass(frozen=True)
class SessionInfo:
    path: Path
    created_at: datetime
    size_bytes: int
    pinned: bool = False
    current: bool = False
    running: bool = False
    user_selected: bool = False

    @property
    def protected(self):
        return self.pinned or self.current or self.running or self.user_selected


@dataclass(frozen=True)
class RetentionPolicy:
    """Limits for managed sessions.  Disabled is the safe default."""

    enabled: bool = False
    max_count: int | None = None
    max_total_bytes: int | None = None
    max_age_days: float | None = None

    def __post_init__(self):
        if not isinstance(self.enabled, bool):
            raise ValueError("enabled must be boolean")
        for name in ("max_count", "max_total_bytes"):
            value = getattr(self, name)
            if (value is not None and
                    (isinstance(value, bool) or not isinstance(value, int) or value < 0)):
                raise ValueError(f"{name} must be a nonnegative integer or None")
        if (self.max_age_days is not None and
                (isinstance(self.max_age_days, bool)
                 or not isinstance(self.max_age_days, (int, float))
                 or not math.isfinite(self.max_age_days)
                 or self.max_age_days < 0)):
            raise ValueError("max_age_days must be a finite nonnegative number or None")


@dataclass(frozen=True)
class RetentionPlan:
    enabled: bool
    candidates: tuple[SessionInfo, ...]
    count_before: int
    count_after: int
    bytes_before: int
    bytes_after: int
    unmet_limits: tuple[str, ...] = ()


def _utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_link_or_reparse(path):
    info = path.stat(follow_symlinks=False)
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def _managed_path(data_dir, session_dir):
    root = Path(data_dir).resolve()
    raw_path = Path(session_dir)
    if not raw_path.is_absolute():
        raw_path = root / raw_path
    if (_SESSION_NAME.fullmatch(raw_path.name) is None
            or raw_path.parent.resolve() != root):
        raise ValueError("managed session must be a direct session_* child of DATA_DIR")
    if not raw_path.is_dir() or _is_link_or_reparse(raw_path):
        raise ValueError("managed session must be a real directory")
    path = raw_path.resolve()
    if path.parent != root:
        raise ValueError("managed session resolved outside DATA_DIR")
    return root, path


def _write_marker(path, payload):
    marker = path / MARKER_FILENAME
    temporary = path / f"{MARKER_FILENAME}.{uuid4().hex}.tmp"
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(marker)


def _read_marker(path):
    marker = path / MARKER_FILENAME
    if not marker.is_file() or _is_link_or_reparse(marker):
        raise ValueError("managed-session marker must be a regular file")
    payload = json.loads(marker.read_text(encoding="utf-8"))
    if (payload.get("schema_version") != MARKER_SCHEMA_VERSION
            or payload.get("application") != MARKER_APPLICATION
            or payload.get("managed") is not True
            or payload.get("session_id") != path.name
            or not isinstance(payload.get("pinned"), bool)):
        raise ValueError("invalid managed-session marker")
    created_at = _utc(datetime.fromisoformat(payload["created_at"]))
    return payload, created_at


def register_managed_session(data_dir, session_dir, *, created_at=None):
    """Mark one newly-created default session as app-managed."""
    _, path = _managed_path(data_dir, session_dir)
    marker = path / MARKER_FILENAME
    if marker.exists():
        _read_marker(path)
        return path
    created = _utc(created_at or datetime.now(timezone.utc))
    _write_marker(path, {
        "application": MARKER_APPLICATION,
        "created_at": created.isoformat(),
        "managed": True,
        "pinned": False,
        "schema_version": MARKER_SCHEMA_VERSION,
        "session_id": path.name,
    })
    return path


def create_managed_session(data_dir, *, created_at=None):
    """Atomically create a unique managed session below ``data_dir``.

    Microseconds make names useful to people while a UUID prevents collisions
    across processes.  ``exist_ok=False`` remains the final filesystem guard.
    """
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    if _is_link_or_reparse(root):
        raise ValueError("DATA_DIR cannot be a link or reparse point")
    root = root.resolve()
    display_created = created_at or datetime.now().astimezone()
    if not isinstance(display_created, datetime):
        raise ValueError("created_at must be a datetime or None")
    marker_created = _utc(display_created)
    for _ in range(16):
        name = display_created.strftime("session_%Y%m%d_%H%M%S_%f_") + uuid4().hex
        path = root / name
        try:
            path.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        try:
            register_managed_session(root, path, created_at=marker_created)
        except Exception:
            # Only the directory created by this call is considered here.  If
            # marker creation left anything behind, keep it unowned and safe.
            try:
                path.rmdir()
            except OSError:
                pass
            raise
        return path
    raise FileExistsError("could not allocate a unique managed session")


def set_session_pinned(data_dir, session_dir, pinned):
    """Update the marker only after validating ownership and location."""
    if not isinstance(pinned, bool):
        raise ValueError("pinned must be boolean")
    _, path = _managed_path(data_dir, session_dir)
    payload, _ = _read_marker(path)
    payload["pinned"] = pinned
    _write_marker(path, payload)


def session_size_bytes(session_dir):
    """Return allocated file lengths without following links or junctions."""
    root = Path(session_dir)
    if _is_link_or_reparse(root):
        raise ValueError("session directory cannot be a link or reparse point")
    total = 0
    seen = set()
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                identity = ((info.st_dev, info.st_ino)
                            if info.st_ino and info.st_nlink > 1 else None)
                if identity is not None:
                    if identity in seen:
                        continue
                    seen.add(identity)
                if stat.S_ISLNK(info.st_mode) or bool(
                        getattr(info, "st_file_attributes", 0) & _REPARSE_POINT):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(info.st_mode):
                    total += info.st_size
    return total


def list_managed_sessions(data_dir, *, current_session=None,
                          running_sessions=(), user_selected_session=None):
    """Inventory valid managed sessions; malformed or foreign folders are ignored."""
    raw_root = Path(data_dir)
    if not raw_root.is_dir() or _is_link_or_reparse(raw_root):
        return tuple()
    root = raw_root.resolve()
    current = Path(current_session).resolve() if current_session is not None else None
    selected = (Path(user_selected_session).resolve()
                if user_selected_session is not None else None)
    running = {Path(item).resolve() for item in running_sessions}
    result = []
    for candidate in root.iterdir():
        try:
            _, path = _managed_path(root, candidate)
            payload, created = _read_marker(path)
            size = session_size_bytes(path)
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            continue
        result.append(SessionInfo(
            path=path, created_at=created, size_bytes=size,
            pinned=payload["pinned"], current=path == current,
            running=path in running, user_selected=path == selected))
    return tuple(sorted(result, key=lambda item: (item.created_at, str(item.path))))


def plan_retention(sessions, policy=RetentionPolicy(), *, now=None):
    """Select cleanup candidates without deleting or moving any session."""
    sessions = tuple(sessions)
    before_bytes = sum(item.size_bytes for item in sessions)
    if not policy.enabled:
        return RetentionPlan(False, (), len(sessions), len(sessions),
                             before_bytes, before_bytes)

    now_utc = _utc(now or datetime.now(timezone.utc))
    eligible = sorted((item for item in sessions if not item.protected),
                      key=lambda item: (item.created_at, str(item.path)))
    chosen = []
    chosen_paths = set()

    def choose(item):
        if item.path not in chosen_paths:
            chosen.append(item)
            chosen_paths.add(item.path)

    if policy.max_age_days is not None:
        cutoff = now_utc - timedelta(days=float(policy.max_age_days))
        for item in eligible:
            if _utc(item.created_at) < cutoff:
                choose(item)

    remaining_count = len(sessions) - len(chosen)
    for item in eligible:
        if policy.max_count is None or remaining_count <= policy.max_count:
            break
        if item.path not in chosen_paths:
            choose(item)
            remaining_count -= 1

    remaining_bytes = before_bytes - sum(item.size_bytes for item in chosen)
    for item in eligible:
        if (policy.max_total_bytes is None
                or remaining_bytes <= policy.max_total_bytes):
            break
        if item.path not in chosen_paths:
            choose(item)
            remaining_bytes -= item.size_bytes

    count_after = len(sessions) - len(chosen)
    bytes_after = before_bytes - sum(item.size_bytes for item in chosen)
    unmet = []
    if policy.max_count is not None and count_after > policy.max_count:
        unmet.append("max_count")
    if policy.max_total_bytes is not None and bytes_after > policy.max_total_bytes:
        unmet.append("max_total_bytes")
    return RetentionPlan(True, tuple(chosen), len(sessions), count_after,
                         before_bytes, bytes_after, tuple(unmet))
