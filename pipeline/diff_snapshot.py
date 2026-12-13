#!/usr/bin/env python3
"""Compare two catalog.jsonl snapshots to report additions, removals, status changes, and expired trials."""

from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import read_jsonl


TRIAL_END_RE = re.compile(r'(?:至|到|~|—|–|-)\s*(\d{4})[./年-](\d{1,2})[./月-](\d{1,2})')


def parse_trial_end(record: dict) -> date | None:
    period = (record.get('access_assessment') or {}).get('trial_period') or (record.get('metadata') or {}).get('试用期限')
    if not period:
        return None
    m = TRIAL_END_RE.search(str(period))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def diff_catalogs(old_path: Path, new_path: Path, today: date | None = None) -> dict:
    old_map = {r['id']: r for r in read_jsonl(old_path)}
    new_map = {r['id']: r for r in read_jsonl(new_path)}
    ref_day = today or date.today()

    added = [
        {'id': rid, 'title': new_map[rid]['title'], 'status': new_map[rid].get('status')}
        for rid in sorted(new_map.keys() - old_map.keys())
    ]
    removed = [
        {'id': rid, 'title': old_map[rid]['title'], 'status': old_map[rid].get('status')}
        for rid in sorted(old_map.keys() - new_map.keys())
    ]
    status_changed = []
    url_changed = []
    for rid in sorted(old_map.keys() & new_map.keys()):
        o, n = old_map[rid], new_map[rid]
        if o.get('status') != n.get('status'):
            status_changed.append({
                'id': rid,
                'title': n['title'],
                'from': o.get('status'),
                'to': n.get('status'),
            })
        if o.get('url') != n.get('url'):
            url_changed.append({
                'id': rid,
                'title': n['title'],
                'from': o.get('url'),
                'to': n.get('url'),
            })

    expired_trials = []
    for rid, rec in sorted(new_map.items()):
        end_d = parse_trial_end(rec)
        if end_d is not None and end_d < ref_day:
            expired_trials.append({
                'id': rid,
                'title': rec['title'],
                'trial_end': end_d.isoformat(),
            })

    return {
        'old_count': len(old_map),
        'new_count': len(new_map),
        'added_count': len(added),
        'removed_count': len(removed),
        'status_changed_count': len(status_changed),
        'url_changed_count': len(url_changed),
        'expired_trials_count': len(expired_trials),
        'added': added,
        'removed': removed,
        'status_changed': status_changed,
        'url_changed': url_changed,
        'expired_trials': expired_trials,
    }


def render_markdown(report: dict) -> str:
    lines = [
        '# 郑州大学数据库目录快照变更报告',
        '',
        f"- 变更概览：{report['old_count']} → {report['new_count']} 条"
        f"（新增 {report['added_count']} / 下架 {report['removed_count']} / 状态变化 {report['status_changed_count']} / 过期试用 {report['expired_trials_count']}）",
        '',
    ]
    for section, key in (
        ('新增数据库', 'added'),
        ('下架/移除数据库', 'removed'),
        ('订购状态变化', 'status_changed'),
        ('已过试用截止日提醒', 'expired_trials'),
    ):
        items = report[key]
        lines.append(f'## {section} ({len(items)})')
        if not items:
            lines.append('- 无')
        else:
            for item in items:
                if key == 'status_changed':
                    lines.append(f"- `{item['id']}` {item['title']}：{item['from']} → {item['to']}")
                elif key == 'expired_trials':
                    lines.append(f"- `{item['id']}` {item['title']}（截止 {item['trial_end']}）")
                else:
                    lines.append(f"- `{item['id']}` {item['title']} [{item.get('status')}]")
        lines.append('')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description='对比新旧两版 catalog.jsonl 快照变更。')
    ap.add_argument('old_catalog', type=Path, help='旧版 catalog.jsonl 路径。')
    ap.add_argument('new_catalog', type=Path, help='新版 catalog.jsonl 路径。')
    ap.add_argument('--format', choices=['json', 'markdown'], default='json', help='输出格式。')
    args = ap.parse_args()
    report = diff_catalogs(args.old_catalog, args.new_catalog)
    if args.format == 'markdown':
        print(render_markdown(report))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
