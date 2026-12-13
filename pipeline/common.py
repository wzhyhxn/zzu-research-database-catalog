#!/usr/bin/env python3
"""Shared utilities for the Zhengzhou University database catalog build pipeline."""

from __future__ import annotations

from html import unescape
import json
from pathlib import Path
import re
import unicodedata


REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / '.agents' / 'skills' / 'zzu-research-database-catalog'
SKILL_ASSETS = SKILL_DIR / 'assets'
PIPELINE_DATA = REPO_ROOT / 'pipeline' / 'data'

TAG_RE = re.compile(r'<[^>]+>')
WS_RE = re.compile(r'\s+')
NON_ALNUM_RE = re.compile(r'[^0-9a-z\u4e00-\u9fff]+')


def read_json(path: Path):
    with path.open(encoding='utf-8-sig') as stream:
        return json.load(stream)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')))
            stream.write('\n')


def normalized(value: object) -> str:
    return unicodedata.normalize('NFKC', str(value or '')).casefold().strip()


def compact_key(value: object) -> str:
    return NON_ALNUM_RE.sub('', normalized(value))


def clean_html(text: object) -> str:
    if text is None:
        return ''
    stripped = TAG_RE.sub(' ', str(text))
    return WS_RE.sub(' ', unescape(stripped)).strip()
