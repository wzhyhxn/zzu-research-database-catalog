#!/usr/bin/env python3
"""Shared utilities for the Zhengzhou University database catalog build pipeline."""

from __future__ import annotations

from html import unescape
import os
from tempfile import NamedTemporaryFile
import json
from pathlib import Path
import re
import sys
import unicodedata


if __name__ == 'common' and hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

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


def json_text(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def jsonl_text(records: list[dict]) -> str:
    return ''.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n' for r in records)


def write_batch(files: dict[Path, str]) -> None:
    """Stage all bytes before replacement. Restore previous bytes if a later rename fails."""
    pending = {}
    backups = {}
    committed = []
    try:
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_symlink():
                raise ValueError(f'拒绝写入符号链接 {path}')
            with NamedTemporaryFile(dir=path.parent, delete=False, suffix='.tmp') as stream:
                pending[path] = Path(stream.name)
                stream.write(text.encode('utf-8'))
            if path.exists():
                with NamedTemporaryFile(dir=path.parent, delete=False, suffix='.bak') as stream:
                    backups[path] = Path(stream.name)
                    stream.write(path.read_bytes())
        for path, staged in pending.items():
            os.replace(staged, path)
            committed.append(path)
    except BaseException:
        for path in reversed(committed):
            if path in backups:
                os.replace(backups.pop(path), path)
            else:
                path.unlink(missing_ok=True)
        raise
    finally:
        for temp in [*pending.values(), *backups.values()]:
            temp.unlink(missing_ok=True)


def write_json(path: Path, data) -> None:
    write_batch({path: json_text(data)})


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path: Path, records: list[dict]) -> None:
    write_batch({path: jsonl_text(records)})


def normalized(value: object) -> str:
    return unicodedata.normalize('NFKC', str(value or '')).casefold().strip()


def compact_key(value: object) -> str:
    return NON_ALNUM_RE.sub('', normalized(value))


def clean_html(text: object) -> str:
    if text is None:
        return ''
    stripped = TAG_RE.sub(' ', str(text))
    return WS_RE.sub(' ', unescape(stripped)).strip()
