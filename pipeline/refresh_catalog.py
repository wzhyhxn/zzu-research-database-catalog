#!/usr/bin/env python3
"""Stage, verify and publish one complete ZZU detail snapshot."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PIPELINE_DATA, REPO_ROOT, SKILL_ASSETS, read_json, read_jsonl, write_batch, write_json
from fetch_zzu_catalog import DEFAULT_PORTAL_URL, ZZU_LIBRARY_CODE, collection_time, fetch_metaersp_live
from match_tools import match_catalog_tools
from normalize_catalog import DEFAULT_DETAIL_TEMPLATE, normalize_file
from sync_matches import sync_all
from verify_assets import FILES, readme_block, require, verify


@contextmanager
def staging_directory():
    """A Windows scanner can delay removal even after all file handles close."""
    temp = TemporaryDirectory(prefix='zzu-refresh-')
    try:
        yield Path(temp.name)
    finally:
        for attempt in range(4):
            try:
                temp.cleanup()
                break
            except OSError as exc:
                if getattr(exc, 'winerror', None) not in (32, 145) or attempt == 3:
                    raise
                time.sleep(0.05 * 2 ** attempt)


def refresh(assets: Path, readme: Path, *, raw: Path | None = None, apply=False,
            delay=0.8, retries=2, accept_drop=False):
    with staging_directory() as stage:
        if raw is None:
            filters = {}
            records = fetch_metaersp_live(delay=delay, retries=retries, report=filters)
            raw = stage / 'raw.json'
            write_json(raw, {'source_mode': f'metaersp:{ZZU_LIBRARY_CODE}:detail',
                             'portal_url': DEFAULT_PORTAL_URL, 'collected_at': collection_time(),
                             'count': len(records), 'records': records, 'metaersp': filters})
        source = read_json(raw)
        require(source.get('source_mode') == f'metaersp:{ZZU_LIBRARY_CODE}:detail'
                and source.get('portal_url') == DEFAULT_PORTAL_URL and source.get('collected_at')
                and source.get('metaersp'), '发布要求有时间戳的郑大 detail 采集结果。')

        for name in ('external_sources.jsonl', 'research_projects.json', 'public_checks.jsonl'):
            shutil.copyfile(assets / name, stage / name)
        normalize_file(raw, stage / 'catalog.jsonl', stage / 'snapshot.json', None,
                       DEFAULT_PORTAL_URL, DEFAULT_DETAIL_TEMPLATE, 'zzu-', 'live_portal_snapshot')
        before = read_json(assets / 'snapshot.json')
        after = read_json(stage / 'snapshot.json')
        instant = datetime.fromisoformat(after['collected_at'])
        require(instant.tzinfo and instant <= datetime.fromisoformat(collection_time()), '采集时间异常。')
        require(after['checked_on'] >= before['checked_on'], '拒绝回退到旧采集日期。')
        if before.get('collected_at'):
            require(instant >= datetime.fromisoformat(before['collected_at']), '拒绝回退到旧采集时间。')
        old = {r['id'] for r in read_jsonl(assets / 'catalog.jsonl')}
        new = {r['id'] for r in read_jsonl(stage / 'catalog.jsonl')}
        lost = sorted(old - new)
        previous = before.get('metaersp', {})
        drops = {k: [previous[k], after['metaersp'][k]]
                 for k in ('descriptions', 'with_subjects', 'with_record_types', 'carsi',
                           'subject_filters', 'record_type_filters')
                 if k in previous and after['metaersp'][k] < previous[k]}
        if (lost or drops) and not accept_drop:
            raise ValueError(f'请先审阅减少的 ID {lost} 和覆盖数 {drops}。')
        match_catalog_tools(stage, PIPELINE_DATA / 'tool_kb.json', '郑州大学', after['checked_on'])
        sync_all(stage)
        result = verify(stage)
        text = readme.read_text(encoding='utf-8')
        updated, n = re.subn(r'<!-- snapshot:start -->.*?<!-- snapshot:end -->',
                             lambda _: readme_block(result), text, flags=re.S)
        require(n == 1, 'README 需要唯一的快照统计区块。')
        changes = {assets / name: (stage / name).read_text('utf-8') for name in FILES}
        changes[readme] = updated
        changes = {path: value for path, value in changes.items()
                   if not path.exists() or path.read_text('utf-8') != value}
        if apply:
            write_batch(changes)
        return {**result, 'applied': apply, 'changed_files': [path.name for path in changes],
                'removed': lost, 'added': sorted(new - old), 'drops': drops}


def main():
    parser = argparse.ArgumentParser(description='在临时目录重建并校验，默认只预览。')
    parser.add_argument('--from-raw', type=Path, help='复用带时间戳的完整 detail 文件，离线运行。')
    parser.add_argument('--apply', action='store_true', help='校验成功才更新内置资产和 README。')
    parser.add_argument('--accept-drop', action='store_true', help='核对固定输入后允许 ID 或覆盖数减少。')
    parser.add_argument('--delay', type=float, default=0.8)
    parser.add_argument('--retries', type=int, default=2)
    args = parser.parse_args()
    if args.accept_drop and not args.from_raw:
        parser.error('--accept-drop 需要指定已审阅的 --from-raw 文件。')
    result = refresh(SKILL_ASSETS, REPO_ROOT / 'README.md', raw=args.from_raw, apply=args.apply,
                     delay=args.delay, retries=args.retries, accept_drop=args.accept_drop)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
