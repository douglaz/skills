#!/usr/bin/env python3
"""Print the weekly quota from the most recently updated Codex session log."""

import json
import os
from pathlib import Path


def latest_limits(sessions):
    logs = sessions.glob('*/[0-9][0-9]/[0-9][0-9]/rollout-*.jsonl')
    newest = max(logs, key=lambda log: (log.stat().st_mtime_ns, log), default=None)
    if newest is None:
        return None
    limits = None
    with newest.open(encoding='utf-8', errors='replace') as log:
        for line in log:
            if '"rate_limits"' not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            payload = record.get('payload')
            if isinstance(payload, dict):
                record = payload
            if isinstance(record.get('rate_limits'), dict):
                limits = record['rate_limits']
    return limits


def weekly_quota(limits):
    if limits is not None:
        for name in ('primary', 'secondary'):
            window = limits.get(name)
            if not isinstance(window, dict) or window.get('window_minutes') != 10080:
                continue
            used, reset = window.get('used_percent'), window.get('resets_at')
            if type(used) in (int, float) and 0 <= used < float('inf') and type(reset) is int:
                return dict(used_percent=used, resets_at=reset)
    return None


if __name__ == '__main__':
    override = os.environ.get('FASTLANE_CODEX_SESSIONS')
    try:
        sessions = Path(override) if override else Path.home() / '.codex/sessions'
        quota = weekly_quota(latest_limits(sessions))
    except (OSError, RuntimeError):
        quota = None
    print(json.dumps(quota) if quota is not None else 'unknown')
