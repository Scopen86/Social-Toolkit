"""Persistent log for failed group uploads."""

from __future__ import annotations

import datetime
import os

DEFAULT_FAILURE_LOG = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "tools",
        "facebook_group_repost",
        "data",
        "upload_failures.log",
    )
)


def _resolve_path(path: str | None) -> str:
    return os.path.abspath(os.path.expanduser(path or DEFAULT_FAILURE_LOG))


def log_upload_failure(
    link: str,
    error: object,
    name: str = "",
    path: str | None = None,
) -> str:
    """Append one failed upload to the log and return the log path."""
    log_path = _resolve_path(path)
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    error_text = " ".join(str(error).split())
    line = f"{timestamp} | {name or '(unknown)'} | {link} | {error_text}\n"
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as file:
        file.write(line)
    return log_path


def load_failed_uploads(path: str | None = None) -> list[dict]:
    """Return the latest failed upload per group link, in log order."""
    log_path = _resolve_path(path)
    if not os.path.isfile(log_path):
        return []
    failures: dict[str, dict] = {}
    with open(log_path, "r", encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split(" | ", 3)
            if len(parts) != 4:
                continue
            timestamp, name, link, error = parts
            link = link.strip()
            if not link:
                continue
            # Keep only the most recent failure for each group.
            failures.pop(link, None)
            failures[link] = {
                "timestamp": timestamp,
                "name": name,
                "link": link,
                "error": error,
            }
    return list(failures.values())


def clear_upload_failures(
    links: list[str],
    path: str | None = None,
) -> int:
    """Remove log entries matching any of the links; return how many were removed."""
    log_path = _resolve_path(path)
    if not links or not os.path.isfile(log_path):
        return 0
    targets = {link.strip().casefold() for link in links if link.strip()}
    if not targets:
        return 0
    kept: list[str] = []
    removed = 0
    with open(log_path, "r", encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split(" | ", 3)
            if len(parts) == 4 and parts[2].strip().casefold() in targets:
                removed += 1
            else:
                kept.append(line)
    if not removed:
        return 0
    if kept:
        temp_path = f"{log_path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as file:
            file.writelines(kept)
        os.replace(temp_path, log_path)
    else:
        os.remove(log_path)
    return removed
