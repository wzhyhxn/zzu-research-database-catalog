#!/usr/bin/env python3
"""Read-only release checks on the complete public ZZU snapshot."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import SKILL_ASSETS, SKILL_DIR, REPO_ROOT, read_json, read_jsonl
from normalize_catalog import DEFAULT_DETAIL_TEMPLATE, DEFAULT_PORTAL_URL, LOGIN_TEXT, SECRET_PARAM, decoded, sanitize_url
from sync_matches import count_assets, derive, unique

sys.path.insert(0, str(SKILL_DIR / 'scripts'))
from catalog import coverage

FILES = ('catalog.jsonl', 'external_sources.jsonl', 'research_projects.json', 'research_matches.jsonl',
         'public_checks.jsonl', 'tool_options.jsonl', 'snapshot.json')
LEGACY = re.compile(r'厦大|厦门大学|xmu\.edu\.cn|\bXMU\b', re.I)
CREDENTIAL = re.compile(r'https?://[^/\s]+@|-----BEGIN (?:\w+ )?PRIVATE KEY-----', re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def scan(value, filename):
    if isinstance(value, (list, dict)):
        if isinstance(value, dict):
            # "auth" in tool survey entries describes the required permission.
            for key in value:
                require(key.lower() not in {'password', 'passwd', 'loginpwd', 'loginname', 'cookie',
                                            'token', 'api_key', 'access_token', 'authorization'},
                        f'{filename} 含凭据字段。')
        for child in (value.values() if isinstance(value, dict) else value):
            scan(child, filename)
    elif isinstance(value, str):
        text = decoded(value)
        require(not LEGACY.search(text), f'{filename} 含上游学校信息。')
        require(not (SECRET_PARAM.search(text) or LOGIN_TEXT.search(text) or CREDENTIAL.search(text)),
                f'{filename} 含疑似凭据，请在本地检查。')


def verify(directory: Path) -> dict:
    for name in FILES:
        require((directory / name).is_file(), f'缺少 {name}')
    lib, ext, projects, matches, checks, tools, snap = objects = [
        (read_jsonl if name.endswith('jsonl') else read_json)(directory / name) for name in FILES
    ]
    for name, obj in zip(FILES, objects):
        scan(obj, name)
    require(lib and ext and projects and matches, '公开快照缺失数据。')
    require(snap['institution'] == 'zzu' and snap['library_code'] == '051002'
            and snap['catalog_source_url'] == DEFAULT_PORTAL_URL
            and snap['snapshot_mode'] == 'live_portal_snapshot', '快照来源错误。')
    day = date.fromisoformat(snap['checked_on'])
    if 'collected_at' in snap:
        instant = datetime.fromisoformat(snap['collected_at'])
        require(instant.tzinfo and instant.astimezone(timezone(timedelta(hours=8))).date() == day,
                '快照日期与采集时间不符。')
    ids = unique([*lib, *ext], 'id', '来源')
    require(all(r['id'].startswith('ext-') for r in ext), '外部 ID 格式错误。')
    expected, backlinks, _ = derive(projects, lib, ext)
    require(matches == expected, '研究索引与模板不同步。')
    by_id = {r['id']: r for r in [*lib, *ext]}
    for match in matches:
        if match['source_id'].startswith('zzu-'):
            require(by_id[match['source_id']]['url'] in match['evidence_urls'], '馆藏引用与证据 URL 冲突。')
    for row in [*lib, *ext]:
        require(row['research_matches'] == backlinks.get(row['id'], []), '来源反链错误。')
    require(all(c['source_id'] in ids for c in checks), '公开核验含孤儿 ID。')
    surveyed = unique(tools, 'source_id', '工具')
    require({r['id'] for r in lib} <= surveyed <= ids, '工具调查含孤儿 ID 或缺少馆藏。')
    for survey in tools:
        require(survey['runtime_test'] == 'not_run', '工具运行状态需要独立实测记录。')
        for c in survey['candidates']:
            require(c.get('url') and c.get('evidence_urls') and c.get('scope') and c.get('auth'),
                    '缺少工具出处、范围或权限信息。')
            for url in [c['url'], *c['evidence_urls']]:
                require(sanitize_url(url) == (url, False), '工具地址不安全。')
    for item in lib:
        sid = item['id']
        acc = item['access_assessment']
        require(re.fullmatch(r'zzu-DB_[A-Za-z0-9_-]+', sid) and item['title'].strip()
                and item['url'] == DEFAULT_DETAIL_TEMPLATE.format(id=sid[4:]), f'{sid} 主键或详情 URL 错误。')
        require(acc['catalog_checked_on'] == day.isoformat(), f'{sid} 日期错误。')
        require(type(acc['carsi_supported']) is bool and
                acc['carsi_supported'] == ('CARSI' in acc['off_campus_methods']), f'{sid} CARSI 冲突。')
        require(all(acc[k] == 'not_tested' for k in ('account_login', 'fields', 'export', 'api_permission')),
                f'{sid} 权限声明缺少实测依据。')
        require(all(item['provenance'][k] == 'official_filter' for k in ('subjects', 'record_types', 'carsi')),
                f'{sid} 缺少馆方筛选证据。')
        code = str(acc['metaersp_build_status'])
        require(code in ('0', '1', '2', '3') and acc['catalog_status'] == item['status'] and
                (code == '1') == (item['status'] == '自建') and (code == '3') == (item['status'] == '试用'),
                f'{sid} 建设状态冲突。')
        for link in item.get('listLinks', []):
            require(sanitize_url(link['url']) == (link['url'], False), f'{sid} 访问 URL 不安全。')
        require(not re.search(r'<(?:/?[a-zA-Z]+|!)', item.get('description', '')), f'{sid} 简介含标签。')

    counts = count_assets(lib, ext, projects, matches, checks, tools)
    require(snap['counts'] == counts, '快照计数错误。')
    observed = coverage(lib)
    meta = snap['metaersp']
    for key, value in observed.items():
        require(meta.get(key) == value, f'覆盖统计不符 {key}')
    for field, prefix in [('学科', 'subject'), ('类型', 'record_type')]:
        vocab = meta[prefix + '_counts']
        counts_per_label = Counter()
        require(vocab and len(vocab) == meta[prefix + '_filters'], f'{field} 词表错误。')
        for item in lib:
            labels = [v for v in item['metadata'][field].split(';') if v]
            require(labels == [v for v in vocab if v in labels], f'{field} 未知、重复或顺序错误。')
            counts_per_label.update(labels)
        require(counts_per_label == Counter(vocab), f'{field} 逐项计数不符。')
    return {'checked_on': snap['checked_on'], 'counts': counts, 'coverage': observed,
            'by_group': dict(Counter(r['group'] for r in lib)),
            'by_status': dict(Counter(r['status'] for r in lib)), 'orphan_ids': 0}


def readme_block(result):
    counts, stats = result['counts'], result['coverage']
    groups = '、'.join(f'{k} {v}' for k, v in sorted(result['by_group'].items()))
    return (
        '<!-- snapshot:start -->\n'
        f"采集于 **{result['checked_on']}**（北京时间）。按 databaseNum 去重后共 "
        f"**{counts['library']}** 个库，{groups}。另有 {counts['external']} 个外部公开来源。\n\n"
        '| 简介 | 馆方学科 | 馆方资源类型 | CARSI 筛选 | 试用 | 自建 |\n'
        '| ---: | ---: | ---: | ---: | ---: | ---: |\n'
        f"| {stats['descriptions']} | {stats['with_subjects']} | {stats['with_record_types']} | "
        f"{stats['carsi']} | {stats['trials']} | {stats['self_built']} |\n"
        '<!-- snapshot:end -->'
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='只读检查七份公开资产及 README。')
    parser.add_argument('--assets-dir', type=Path, default=SKILL_ASSETS)
    args = parser.parse_args()
    summary = verify(args.assets_dir)
    if args.assets_dir.resolve() == SKILL_ASSETS.resolve():
        require(readme_block(summary) in (REPO_ROOT / 'README.md').read_text('utf-8'), 'README 统计过期。')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
