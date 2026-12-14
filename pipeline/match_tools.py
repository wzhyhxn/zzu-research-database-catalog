#!/usr/bin/env python3
"""Match catalog & external sources against tool_kb.json to emit assets/tool_options.jsonl."""

from __future__ import annotations

import argparse
from datetime import date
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
    write_jsonl,
)


STATUS_RANK = {
    'dedicated_tool': 4,
    'reusable_interface': 3,
    'adaptation_needed': 2,
    'unverified_lead': 1,
    'not_found': 0,
}


def render_institution(value, institution: str):
    if isinstance(value, str):
        return value.replace('{institution}', institution)
    if isinstance(value, list):
        return [render_institution(v, institution) for v in value]
    if isinstance(value, dict):
        return {k: render_institution(v, institution) for k, v in value.items()}
    return value


def extract_item_tokens(record: dict) -> tuple[str, set[str]]:
    title = record.get('title') or record.get('name') or record['id']
    tokens = {compact_key(title)}
    aliases = (record.get('metadata') or {}).get('别名', '')
    if isinstance(aliases, str) and aliases.strip():
        for part in re.split(r'[;；,，/、]+', aliases):
            ck = compact_key(part)
            if ck:
                tokens.add(ck)
    elif isinstance(aliases, list):
        for part in aliases:
            ck = compact_key(part)
            if ck:
                tokens.add(ck)
    return title, {t for t in tokens if t}


def detect_canonical_key(record: dict, alias_map: dict) -> str | None:
    title, token_set = extract_item_tokens(record)
    title_c = compact_key(title)
    for key, info in alias_map.items():
        for tok in info.get('strict_tokens', []):
            tc = compact_key(tok)
            if not tc:
                continue
            if tc in token_set or (len(tc) >= 4 and tc in title_c):
                return key
    return None


def score_match(record: dict, item_canon_key: str | None, kb_entry: dict) -> int:
    item_id = record['id']
    kb_terms = kb_entry.get('match_terms', [])

    # External sources ONLY attach curated KB entries that explicitly name their ext-* ID.
    if item_id.startswith('ext-'):
        return 250 if item_id in kb_terms else 0

    if item_id in kb_terms:
        return 250

    # Exact canonical platform alignment (e.g. flagship CNKI, WOS, ScienceDirect, Wiley, IEEE, EI, CSMAR, SciFinder)
    if item_canon_key and kb_entry.get('canonical_key') == item_canon_key:
        return 220

    title, item_tokens = extract_item_tokens(record)
    title_c = compact_key(title)
    kb_canon_c = compact_key(kb_entry.get('canonical_name', ''))

    if kb_canon_c and kb_canon_c == title_c:
        return 200
    if kb_canon_c and len(kb_canon_c) >= 6 and kb_canon_c in item_tokens:
        return 170

    best = 0
    for term in kb_terms:
        if term.startswith('ext-'):
            continue
        tk = compact_key(term)
        if len(tk) < 4:
            continue
        if tk == title_c:
            best = max(best, 180)
        elif tk in item_tokens:
            best = max(best, 140)
        elif len(tk) >= 6 and tk in title_c:
            best = max(best, 110)
    return best


def match_catalog_tools(
    assets_dir: Path,
    kb_path: Path,
    institution: str,
    checked_on: str,
    min_score: int = 110,
) -> dict:
    kb = read_json(kb_path)
    kb_entries = kb.get('entries', [])
    alias_map = read_json(PIPELINE_DATA / 'alias_map.json')
    lib_items = read_jsonl(assets_dir / 'catalog.jsonl')
    ext_items = read_jsonl(assets_dir / 'external_sources.jsonl')
    all_items = [*lib_items, *ext_items]

    rows: list[dict] = []
    matched_count = 0
    unmatched_titles: list[str] = []

    for item in all_items:
        item_canon_key = None if item['id'].startswith('ext-') else detect_canonical_key(item, alias_map)
        best_entry = None
        best_rank = (0, 0, 0)
        for entry in kb_entries:
            score = score_match(item, item_canon_key, entry)
            if score < min_score:
                continue
            rank_tuple = (
                score,
                STATUS_RANK.get(entry.get('status', 'not_found'), 0),
                1 if 'provenance' not in entry else 0,
            )
            if rank_tuple > best_rank:
                best_rank = rank_tuple
                best_entry = entry

        if best_entry is not None:
            matched_count += 1
            rows.append({
                'source_id': item['id'],
                'status': best_entry['status'],
                'checked_on': best_entry.get('checked_on', checked_on),
                'runtime_test': best_entry.get('runtime_test', 'not_run'),
                'coverage': render_institution(best_entry.get('coverage', ''), institution),
                'api_prerequisites': render_institution(best_entry.get('api_prerequisites', ''), institution),
                'candidates': render_institution(best_entry.get('candidates', []), institution),
            })
        elif not item['id'].startswith('ext-'):
            unmatched_titles.append(item.get('title') or item['id'])
            rows.append({
                'source_id': item['id'],
                'status': 'not_found',
                'checked_on': checked_on,
                'runtime_test': 'not_run',
                'coverage': f'本轮未自动匹配到公开可验证的第三方 API/MCP/CLI；请直接通过{institution}图书馆官方入口访问。',
                'api_prerequisites': f'{institution}校内 IP、VPN 或 CARSI 认证权限按馆方说明核验。',
                'candidates': [],
            })

    if not lib_items or len({r['id'] for r in all_items}) != len(all_items) or not kb_entries:
        raise ValueError('馆藏或知识库为空，或来源 ID 重复。')
    output_path = assets_dir / 'tool_options.jsonl'
    write_jsonl(output_path, rows)
    return {
        'output': str(output_path),
        'total_tool_rows': len(rows),
        'matched': matched_count,
        'unmatched_library_count': len(unmatched_titles),
        'unmatched_library_titles': unmatched_titles[:30],
    }


def main():
    ap = argparse.ArgumentParser(description='根据 tool_kb.json 为当前目录批量生成 tool_options.jsonl。')
    ap.add_argument('--assets-dir', type=Path, default=SKILL_ASSETS, help='Skill assets 目录。')
    ap.add_argument('--kb', type=Path, default=PIPELINE_DATA / 'tool_kb.json', help='工具知识库路径。')
    ap.add_argument('--institution', default='郑州大学', help='替换模板中 {institution} 的高校名称。')
    ap.add_argument('--checked-on', default=date.today().isoformat(), help='核验日期 YYYY-MM-DD。')
    ap.add_argument('--min-score', type=int, default=110, help='最小匹配分阈值，默认 110。')
    args = ap.parse_args()
    summary = match_catalog_tools(
        assets_dir=args.assets_dir,
        kb_path=args.kb,
        institution=args.institution,
        checked_on=args.checked_on,
        min_score=args.min_score,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
