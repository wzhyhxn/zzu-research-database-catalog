#!/usr/bin/env python3
"""Validate research_projects.json, optionally auto-rebind library IDs, and sync derived assets."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    PIPELINE_DATA,
    SKILL_ASSETS,
    compact_key,
    read_json,
    read_jsonl,
    write_batch,
    json_text,
    jsonl_text,
)


def resolve_hint_id(hint_key: str, lib_records: list[dict], alias_map: dict) -> dict | None:
    entry = alias_map.get(hint_key)
    if not entry:
        return None
    alias_compacts = [compact_key(a) for a in entry.get('aliases', []) if compact_key(a)]
    best = None
    best_score = 0
    for rec in lib_records:
        title_c = compact_key(rec.get('title', ''))
        meta_alias_c = compact_key((rec.get('metadata') or {}).get('别名', ''))
        score = 0
        for ac in alias_compacts:
            if ac == title_c:
                score = max(score, 100)
            elif len(ac) >= 4 and (ac in title_c or ac in meta_alias_c):
                score = max(score, 80)
        if score > best_score:
            best_score = score
            best = rec
        elif score and score == best_score:
            best = None  # Ambiguous transfers require an explicit correction.
    return best


def unique(rows, key, label):
    values = [row.get(key) for row in rows]
    if any(not isinstance(v, str) or not v.strip() for v in values) or len(set(values)) != len(values):
        raise ValueError(f'{label} ID 重复或缺失。')
    return set(values)


def derive(projects, lib_records, ext_records, auto_rebind=False):
    alias_map = read_json(PIPELINE_DATA / 'alias_map.json')
    unique([*lib_records, *ext_records], 'id', '来源')
    unique(projects, 'id', '研究项目')
    by_id = {r['id']: r for r in (*lib_records, *ext_records)}
    rebound = []
    missing_refs = []
    flattened_matches: list[dict] = []
    backrefs: dict[str, list[dict]] = defaultdict(list)

    for project in projects:
        unique(project['requirements'], 'id', '研究需求')
        for req in project['requirements']:
            unique(req['sources'], 'id', '需求来源')
            if not req['sources']:
                raise ValueError('研究需求没有来源。')
            for src in req['sources']:
                sid = src['id']
                if sid not in by_id and auto_rebind and src.get('match_hint'):
                    resolved = resolve_hint_id(src['match_hint'], lib_records, alias_map)
                    if resolved is not None:
                        old_id = sid
                        sid = resolved['id']
                        src['id'] = sid
                        src['urls'] = [resolved['url']]
                        rebound.append({'from': old_id, 'to': sid, 'hint': src['match_hint']})
                if sid not in by_id:
                    missing_refs.append({
                        'project_id': project['id'],
                        'requirement_id': req['id'],
                        'source_id': sid,
                    })
                    continue

                flattened_matches.append({
                    'project_id': project['id'],
                    'requirement_id': req['id'],
                    'requirement_label': req['label'],
                    'requirement_needed': req['needed'],
                    'source_id': sid,
                    'rank': src['rank'],
                    'fit': src['fit'],
                    'evidence': src['evidence'],
                    'evidence_urls': src.get('urls', [by_id[sid]['url']]),
                    'checks': src.get('checks', []),
                    'verification': src.get('verification', {
                        'account_login': 'not_tested',
                        'required_fields': 'not_tested',
                        'required_export': 'not_tested',
                    }),
                })
                backrefs[sid].append({
                    'project_id': project['id'],
                    'requirement_id': req['id'],
                    'rank': src['rank'],
                    'fit': src['fit'],
                })

            unique(req['sources'], 'id', '重绑后来源')

    if missing_refs:
        raise ValueError(f'存在无法解析的来源引用：{json.dumps(missing_refs, ensure_ascii=False)}')

    return flattened_matches, backrefs, rebound


def count_assets(lib, ext, projects, matches, checks, tools):
    return {
        'library': len(lib), 'external': len(ext), 'projects': len(projects),
        'requirements': sum(len(p['requirements']) for p in projects),
        'matches': len(matches), 'public_checks': len(checks), 'tool_options': len(tools),
    }


def sync_all(assets_dir: Path, auto_rebind: bool = False) -> dict:
    lib_path = assets_dir / 'catalog.jsonl'
    ext_path = assets_dir / 'external_sources.jsonl'
    proj_path = assets_dir / 'research_projects.json'
    matches_path = assets_dir / 'research_matches.jsonl'
    checks_path = assets_dir / 'public_checks.jsonl'
    snap_path = assets_dir / 'snapshot.json'

    lib_records = read_jsonl(lib_path)
    ext_records = read_jsonl(ext_path)
    projects = read_json(proj_path)
    checks = read_jsonl(checks_path)
    tools = read_jsonl(assets_dir / 'tool_options.jsonl')
    ids = {r['id'] for r in [*lib_records, *ext_records]}
    if not unique(tools, 'source_id', '工具') <= ids or any(c.get('source_id') not in ids for c in checks):
        raise ValueError('工具或核验记录存在孤儿来源。')
    flattened_matches, backrefs, rebound = derive(projects, lib_records, ext_records, auto_rebind)

    for rec in lib_records:
        rec['research_matches'] = backrefs.get(rec['id'], [])
    for rec in ext_records:
        rec['research_matches'] = backrefs.get(rec['id'], [])

    snapshot = read_json(snap_path) if snap_path.is_file() else {'schema_version': '1.1', 'institution': 'zzu'}
    snapshot['counts'] = count_assets(lib_records, ext_records, projects, flattened_matches, checks, tools)
    files = {lib_path: jsonl_text(lib_records), ext_path: jsonl_text(ext_records),
             matches_path: jsonl_text(flattened_matches), snap_path: json_text(snapshot)}
    if rebound:
        files[proj_path] = json_text(projects)
    write_batch(files)
    req_count = snapshot['counts']['requirements']

    return {
        'library': len(lib_records),
        'external': len(ext_records),
        'projects': len(projects),
        'requirements': req_count,
        'matches': len(flattened_matches),
        'rebound': rebound,
    }


def main():
    ap = argparse.ArgumentParser(description='校验并同步 research_matches.jsonl、反链与 snapshot.json 统计计数。')
    ap.add_argument('--assets-dir', type=Path, default=SKILL_ASSETS, help='Skill assets 目录。')
    ap.add_argument('--auto-rebind', action='store_true', help='切换实时快照后按 match_hint 自动重绑项目引用 ID。')
    args = ap.parse_args()
    summary = sync_all(args.assets_dir, auto_rebind=args.auto_rebind)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
