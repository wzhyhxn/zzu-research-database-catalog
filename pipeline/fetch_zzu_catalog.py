#!/usr/bin/env python3
"""Fetch or import raw database catalog records from Zhengzhou University Library (MetaERSP).

Supports six workflows (Python 3.10+ stdlib only):
  1. --metaersp         : Fetch detail + official filters, or a single concise navigation list.
  2. --probe            : Inspect resourcelib.zzu.edu.cn/databaseList HTML & JS bundles to discover XHR APIs.
  3. --api-url <URL>    : Paginate an arbitrary JSON API endpoint politely and save raw records.
  4. --from-har <FILE>  : Extract MetaERSP / generic database JSON payloads from a browser DevTools .har archive.
  5. --from-json <FILE> : Import a saved JSON payload copied from DevTools.
  6. --from-html <FILE> : Fallback parser for a saved databaseList HTML file.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.client import HTTPException
import math
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import ssl

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO_ROOT, read_json, write_json


DEFAULT_PORTAL_URL = 'https://resourcelib.zzu.edu.cn/databaseList'
METAERSP_ROOT = 'https://api.metaersp.cn/metaapi'
METAERSP_LDB = METAERSP_ROOT + '/meta-bc-resource/edge/ldb/v1.5'
METAERSP_GUIDE_URL = METAERSP_LDB + '/portalLdbguideList'
METAERSP_SUBJECT_URL = METAERSP_LDB + '/getCustomSubjectList'
METAERSP_TYPE_URL = METAERSP_ROOT + '/meta-core-resource/edge/database/v1.5/getRecordTypeList'
ZZU_LIBRARY_CODE = '051002'
ZZU_APPLY_CODE = 'meta_bc'

USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

API_HINT_RE = re.compile(
    r"""['"]((?:/|https?://(?:resourcelib\.zzu\.edu\.cn|api\.metaersp\.cn)/)[^'"\s<>]{3,140}(?:database|resource|ldb|list|detail|catalog|query|page)[^'"\s<>]{0,80})['"]""",
    re.IGNORECASE,
)
SCRIPT_SRC_RE = re.compile(r'<script[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)

LIST_CANDIDATE_KEYS = (
    'portalGuideVoList', 'rows', 'list', 'records', 'items', 'data', 'result', 'content', 'databases', 'dbList',
)
TITLE_FIELD_HINTS = {
    'name', 'title', 'customname', 'databasename', 'dbname', 'resourcename', 'mc', 'zjk_mc', 'db_name', 'cnname',
}
GROUP_PRIORITY = {'中文数据库': 3, '外文数据库': 3, '自建数据库': 3, '试用数据库': 2, '免费数据库': 1}


def http_get_text(url: str, timeout: int = 20, headers: dict[str, str] | None = None) -> str:
    req_headers = {'User-Agent': USER_AGENT, 'Accept': '*/*'}
    if headers:
        req_headers.update(headers)
    req = Request(url, headers=req_headers)
    with urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or 'utf-8'
        return resp.read().decode(charset, errors='replace')


def http_request_json(
    url: str,
    method: str = 'GET',
    body: dict | None = None,
    timeout: int = 25,
    headers: dict[str, str] | None = None,
):
    req_headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json, text/plain, */*'}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        req_headers['Content-Type'] = 'application/json;charset=UTF-8'
    if headers:
        req_headers.update(headers)
    req = Request(url, data=data, headers=req_headers, method=method.upper())
    with urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or 'utf-8'
        return json.loads(resp.read().decode(charset))


def looks_like_db_record(obj: object) -> bool:
    if not isinstance(obj, dict) or len(obj) < 2:
        return False
    lower_keys = {str(k).lower() for k in obj.keys()}
    return bool(lower_keys & TITLE_FIELD_HINTS)


def merge_guide(rows: list[dict]) -> list[dict]:
    """Merge duplicates without throwing away detail fields from secondary groups."""
    index = {}
    for raw in rows:
        key = raw.get('databaseNum')
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', key.strip()):
            raise ValueError('MetaERSP 缺少或无效的 databaseNum。')
        key = key.strip()
        row = dict(raw, databaseNum=key)
        previous = index.get(key, {})
        for field in ('buildStatus', 'customName'):
            old, new = previous.get(field), row.get(field)
            if old not in (None, '') and new not in (None, '') and str(old).strip() != str(new).strip():
                raise ValueError(f'MetaERSP {key} 重复记录的 {field} 冲突。')
        groups = []
        for item in (previous, row):
            extra = item.get('extraTagNames') or []
            if not isinstance(extra, list):
                raise ValueError('MetaERSP 分组格式异常。')
            for name in [item.get('customTagName'), *extra]:
                if name and not isinstance(name, str):
                    raise ValueError('MetaERSP 分组名称异常。')
                if name and name.strip() and name.strip() not in groups:
                    groups.append(name.strip())
        merged = dict(previous)
        for field, value in row.items():
            if merged.get(field) in (None, '', [], {}):
                merged[field] = value
        if groups:
            primary = max(groups, key=lambda name: GROUP_PRIORITY.get(name, 0))
            merged['customTagName'] = primary
            if primary == row.get('customTagName') and 'layout' in row:
                merged['layout'] = row['layout']
            if len(groups) > 1:
                merged['extraTagNames'] = [name for name in groups if name != primary]
        index[key] = merged
    return list(index.values())


def extract_metaersp_guide(payload: object, *, strict: bool = False) -> list[dict]:
    """Read grouped and flat responses, validating every level on the live path."""
    data = payload.get('data') if isinstance(payload, dict) else payload
    if not isinstance(data, list) or not data:
        return []
    if not strict and not any(isinstance(r, dict) and ('tagSet' in r or 'databaseNum' in r)
                              for r in data):
        return []
    rows = []
    for block in data:
        if not isinstance(block, dict):
            raise ValueError('MetaERSP 明细格式异常。')
        if 'tagSet' not in block:
            rows.append(block)
            continue
        if not isinstance(block['tagSet'], list):
            raise ValueError('MetaERSP 分组格式异常。')
        for group in block['tagSet']:
            if not isinstance(group, dict) or not isinstance(group.get('portalGuideVoList'), list):
                raise ValueError('MetaERSP 分组明细异常。')
            name = group.get('customTagName')
            for item in group['portalGuideVoList']:
                if not isinstance(item, dict) or not isinstance(name, str) or not name.strip():
                    raise ValueError('MetaERSP 分组名或记录异常。')
                rows.append(dict(item, customTagName=name, layout=block.get('layout')))
    return merge_guide(rows)


def extract_records_from_payload(payload: object) -> list[dict]:
    """Extract database records from MetaERSP envelopes or arbitrary API payloads."""
    if isinstance(payload, dict) and ('flag' in payload and payload['flag'] is False):
        raise ValueError('拒绝导入失败的接口响应。')
    meta_records = extract_metaersp_guide(payload)
    if meta_records:
        return meta_records

    if isinstance(payload, list):
        dicts = [item for item in payload if isinstance(item, dict)]
        if dicts and any(looks_like_db_record(item) for item in dicts[:5]):
            return dicts
        return []
    if isinstance(payload, dict):
        for key in LIST_CANDIDATE_KEYS:
            if key in payload:
                found = extract_records_from_payload(payload[key])
                if found:
                    return found
        best: list[dict] = []
        for value in payload.values():
            found = extract_records_from_payload(value)
            if len(found) > len(best):
                best = found
        return best
    return []


def fetch_metaersp_live(
    library_code: str = ZZU_LIBRARY_CODE,
    show_mode: str = 'detail',
    *,
    delay: float = 0.8,
    report: dict | None = None,
    retries: int = 0,
    timeout: int = 25,
) -> list[dict]:
    """Join the official filters to the complete guide, never to a partial result."""
    if show_mode not in ('detail', 'concise') or not math.isfinite(delay) or delay < 0:
        raise ValueError('MetaERSP 仅支持 detail / concise，delay 不能为负数。')
    if not 0 <= retries <= 3 or timeout <= 0:
        raise ValueError('重试次数应在 0 至 3 之间，超时必须为正数。')
    headers = {
        'applycode': ZZU_APPLY_CODE,
        'librarycode': library_code,
        'origin': 'https://resourcelib.zzu.edu.cn',
        'referer': DEFAULT_PORTAL_URL,
        'content-type': 'application/json;charset=UTF-8',
    }
    base = {
        'letter': '',
        'level': '',
        'customRecTagIds': '',
        'customSubjectIds': '',
        'groupsId': None,
        'subjectCode': '',
        'recordType': '',
        'buildStatus': '',
        'otherVisitMode': '',
        'searchKey': '',
        'searchKeyWord': 'databaseName',
    }
    calls = 0

    def request(label: str, url: str, method: str, body: dict | None = None) -> list:
        nonlocal calls
        options = {} if timeout == 25 else {'timeout': timeout}
        for attempt in range(retries + 1):
            if attempt:
                time.sleep(max(delay, 2 ** attempt))
            elif calls and delay:
                time.sleep(delay)
            calls += 1
            try:
                payload = http_request_json(url, method=method, body=body, headers=headers, **options)
                break
            except (OSError, ValueError, HTTPException, LookupError) as exc:
                reason = getattr(exc, 'reason', exc)
                retryable = isinstance(reason, (TimeoutError, ConnectionError, ssl.SSLEOFError,
                                                 HTTPException))
                if isinstance(exc, HTTPError):
                    retryable = exc.code in (502, 503, 504)
                    exc.close()
                if not retryable or attempt == retries:
                    raise RuntimeError(f'MetaERSP {label} 请求失败：{exc}') from exc
        if (not isinstance(payload, dict) or payload.get('flag') is not True
                or str(payload.get('code')) != '200' or not isinstance(payload.get('data'), list)):
            raise ValueError(f'MetaERSP {label} 返回失败或响应结构异常。')
        return payload['data']

    def guide(mode: str, **filters) -> dict[str, dict]:
        label = f'{mode} {filters}' if filters else mode
        data = request(label, METAERSP_GUIDE_URL, 'POST', {**base, 'showMode': mode, **filters})
        rows = extract_metaersp_guide(data, strict=True)
        if not filters and not rows:
            raise ValueError(f'MetaERSP {label} 全量目录为空。')
        if not filters and any(not isinstance(r.get('customName'), str)
                               or not r['customName'].strip() for r in rows):
            raise ValueError(f'MetaERSP {label} 缺少数据库名称。')
        if any(r.get('libraryCode', library_code) != library_code for r in rows):
            raise ValueError(f'MetaERSP {label} 馆代码异常。')
        return {r['databaseNum']: r for r in rows}

    catalog = guide(show_mode)
    if show_mode == 'concise':
        return list(catalog.values())
    if not any(isinstance(r.get('intro'), str) and r['intro'].strip() for r in catalog.values()):
        raise ValueError('MetaERSP detail 全部缺少简介，请检查响应字段。')
    if any(r.get('intro') is not None and not isinstance(r['intro'], str) for r in catalog.values()):
        raise ValueError('MetaERSP intro 格式异常。')

    for key, row in catalog.items():
        code = str(row.get('buildStatus'))
        expected = {'0': '免费', '1': '自建', '2': '商业', '3': '试用'}.get(code)
        if not expected or (row.get('buildStatusName') and row['buildStatusName'] != expected):
            raise ValueError(f'MetaERSP {key} 建设状态缺失、未知或冲突。')

    # ZZU detail already includes the navigation groups. Only supplement flat responses.
    groups = catalog
    if not all(row.get('customTagName') for row in catalog.values()):
        groups = guide('concise')
        if catalog.keys() != groups.keys():
            raise ValueError('MetaERSP detail 与 concise 的 databaseNum 集合不一致。')
    for key, row in catalog.items():
        nav = groups[key]
        if not nav.get('customTagName') or not row.get('customName'):
            raise ValueError(f'MetaERSP {key} 缺少分组或名称。')
        for field in ('customTagName', 'extraTagNames', 'layout'):
            if field in nav:
                row[field] = nav[field]
        row['officialFilters'] = {'subjects': [], 'recordTypes': [], 'carsi': False}

    subjects = request('getCustomSubjectList', METAERSP_SUBJECT_URL, 'POST')
    types = request('getRecordTypeList', METAERSP_TYPE_URL, 'GET')
    types = [v.strip() if isinstance(v, str) else v for v in types]
    subject_names = {}
    for subject in subjects:
        if (not isinstance(subject, dict) or not str(subject.get('id')).isdigit()
                or not isinstance(subject.get('customSubjectName'), str)
                or not subject['customSubjectName'].strip()
                or subject.get('libraryCode', library_code) != library_code):
            raise ValueError('MetaERSP 学科词表格式或馆代码异常。')
        subject_names[int(subject['id'])] = subject['customSubjectName'].strip()
    if (not subjects or len(subject_names) != len(subjects)
            or len(set(subject_names.values())) != len(subjects)
            or not types or not all(isinstance(t, str) and t.strip() for t in types)
            or len(set(types)) != len(types)
            or any(';' in name for name in [*types, *subject_names.values()])):
        raise ValueError('MetaERSP 学科或资源类型词表为空、重复或格式异常。')

    def members(field: str, value: int | str) -> set[str]:
        # The portal expects JSON-encoded arrays inside a JSON request body.
        selected = set(guide('detail', **{field: json.dumps([value], ensure_ascii=False)}))
        if not selected <= catalog.keys():
            raise ValueError(f'MetaERSP {field}={value} 出现全量目录之外的 databaseNum。')
        return selected

    subject_counts = {}
    for subject_id, name in subject_names.items():
        ids = members('customSubjectIds', subject_id)
        subject_counts[name] = len(ids)
        for key in ids:
            catalog[key]['officialFilters']['subjects'].append(name)
    type_counts = {}
    for name in types:
        ids = members('recordType', name)
        type_counts[name] = len(ids)
        for key in ids:
            catalog[key]['officialFilters']['recordTypes'].append(name)
    carsi = members('otherVisitMode', 'CARSI访问入口')
    for key in carsi:
        catalog[key]['officialFilters']['carsi'] = True
    status_counts = {}
    for code in ('3', '1'):
        ids = members('buildStatus', code)
        status_counts[code] = len(ids)
        for key in ids:
            row = catalog[key]
            if str(row.get('buildStatus', code)) != code or 'buildStatus' in row['officialFilters']:
                raise ValueError(f'MetaERSP {key} 的 buildStatus 与筛选结果冲突。')
            row['officialFilters']['buildStatus'] = code

        for key, row in catalog.items():
            if str(row.get('buildStatus')) == code and key not in ids:
                raise ValueError(f'MetaERSP {key} 建设状态未命中对应筛选。')
    for field, counts in [('学科', subject_counts), ('资源类型', type_counts)]:
        if not any(counts.values()) or (len(counts) > 1 and min(counts.values()) == len(catalog)):
            raise ValueError(f'MetaERSP {field}筛选疑似失效。')

    if report is not None:
        report.update(requests=calls, subject_counts=subject_counts, record_type_counts=type_counts,
                      carsi=len(carsi), build_status_counts=status_counts)
    return list(catalog.values())


def probe_portal(portal_url: str, max_scripts: int = 8) -> dict:
    html = http_get_text(portal_url)
    script_urls = [urljoin(portal_url, m.group(1)) for m in SCRIPT_SRC_RE.finditer(html)]
    discovered: set[str] = set()
    for match in API_HINT_RE.finditer(html):
        discovered.add(match.group(1))

    inspected_scripts = []
    for script_url in script_urls[:max_scripts]:
        js_text = http_get_text(script_url, timeout=15)
        inspected_scripts.append(script_url)
        for match in API_HINT_RE.finditer(js_text):
            discovered.add(match.group(1))

    return {
        'portal_url': portal_url,
        'html_length': len(html),
        'script_count': len(script_urls),
        'inspected_scripts': inspected_scripts,
        'candidate_api_paths': sorted(discovered),
    }


def fetch_paginated_api(
    api_url: str,
    method: str = 'GET',
    page_param: str = 'pageNum',
    size_param: str = 'pageSize',
    page_size: int = 100,
    max_pages: int = 20,
    delay: float = 0.8,
    extra_body: dict | None = None,
) -> list[dict]:
    headers = {'Referer': DEFAULT_PORTAL_URL}

    all_records: list[dict] = []
    seen_signatures: set[str] = set()

    for page in range(1, max_pages + 1):
        if method.upper() == 'GET':
            parts = urlsplit(api_url)
            params = dict(parse_qsl(parts.query, keep_blank_values=True))
            params[page_param] = str(page)
            params[size_param] = str(page_size)
            page_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))
            payload = http_request_json(page_url, method='GET', headers=headers)
        else:
            body = dict(extra_body or {})
            body[page_param] = page
            body[size_param] = page_size
            payload = http_request_json(api_url, method='POST', body=body, headers=headers)

        batch = extract_records_from_payload(payload)
        if not batch:
            break
        added = 0
        for item in batch:
            sig = json.dumps(item, ensure_ascii=False, sort_keys=True)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                all_records.append(item)
                added += 1
        if added == 0 or len(batch) < page_size:
            break
        if delay > 0:
            time.sleep(delay)

    return all_records


def import_from_har(har_path: Path) -> list[dict]:
    """Extract database records from a browser HAR archive, preferring MetaERSP portalLdbguideList."""
    har = read_json(har_path)
    entries = har.get('log', {}).get('entries', [])

    # Pass 1: Look specifically for MetaERSP portalLdbguideList full catalog payloads
    metaersp_batches: list[list[dict]] = []
    for entry in entries:
        url = entry.get('request', {}).get('url', '')
        text = entry.get('response', {}).get('content', {}).get('text', '')
        if not text:
            continue
        if 'portalldbguidelist' in url.lower():
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            batch = extract_metaersp_guide(payload)
            if batch:
                metaersp_batches.append(batch)

    if metaersp_batches:
        return merge_guide([row for batch in metaersp_batches for row in batch])

    # Pass 2: Generic JSON API fallback (skip auxiliary metadata endpoints like subject/version/recommend)
    skip_url_tokens = ('subject/', 'version/', 'notice/', 'getbydomaincode', 'customproxy', 'customrectag', 'recommend')
    collected: list[dict] = []
    seen_signatures: set[str] = set()
    for entry in entries:
        url = entry.get('request', {}).get('url', '').lower()
        if any(tok in url for tok in skip_url_tokens):
            continue
        content = entry.get('response', {}).get('content', {})
        text = content.get('text')
        if not text:
            continue
        mime = str(content.get('mimeType', '')).lower()
        if 'json' not in mime and not text.lstrip().startswith(('{', '[')):
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            continue
        for item in extract_records_from_payload(payload):
            sig = json.dumps(item, ensure_ascii=False, sort_keys=True)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                collected.append(item)
    return collected


class AnchorListParser(HTMLParser):
    """Minimal fallback parser for saved static HTML database lists."""

    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self._href: str | None = None
        self._buf: list[str] = []
        self.items: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag.lower() == 'a':
            attr_map = dict(attrs)
            href = (attr_map.get('href') or '').strip()
            if href and not href.startswith(('#', 'javascript:', 'mailto:')):
                self._href = urljoin(self.base_url, href)
                self._buf = []

    def handle_data(self, data: str):
        if self._href is not None:
            self._buf.append(data)

    def handle_endtag(self, tag: str):
        if tag.lower() == 'a' and self._href is not None:
            title = ' '.join(''.join(self._buf).split())
            if len(title) >= 2 and ('database' in self._href.lower() or 'detail' in self._href.lower() or 'info/' in self._href.lower()):
                self.items.append({'title': title, 'url': self._href})
            self._href = None
            self._buf = []


def import_from_html(html_path: Path, base_url: str) -> list[dict]:
    parser = AnchorListParser(base_url)
    parser.feed(html_path.read_text(encoding='utf-8-sig', errors='replace'))
    deduped = []
    seen = set()
    for item in parser.items:
        key = (item['title'], item['url'])
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def collection_time():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='采集或导入郑州大学图书馆数据库导航原始目录（支持 MetaERSP 接口与 HAR）。')
    ap.add_argument('--portal-url', default=DEFAULT_PORTAL_URL, help='郑大数据库导航页 URL。')
    ap.add_argument('--metaersp', action='store_true', help='直接请求郑大 MetaERSP portalLdbguideList 接口拉取全量目录。')
    ap.add_argument('--library-code', default=ZZU_LIBRARY_CODE, help='MetaERSP 馆代码（郑大为 051002）。')
    ap.add_argument('--show-mode', default='detail', choices=['detail', 'concise'],
                    help='默认 detail 全量反查馆方元数据；concise 仅取导航列表。')
    ap.add_argument('--probe', action='store_true', help='仅探测前端脚本中暴露的候选 XHR API 路径。')
    ap.add_argument('--api-url', help='直接分页请求的通用 JSON API URL。')
    ap.add_argument('--method', default='GET', choices=['GET', 'POST'], help='API 请求方式。')
    ap.add_argument('--page-param', default='pageNum', help='页码参数名。')
    ap.add_argument('--size-param', default='pageSize', help='每页条数参数名。')
    ap.add_argument('--page-size', type=int, default=100, help='每页拉取条数。')
    ap.add_argument('--max-pages', type=int, default=20, help='最大翻页数。')
    ap.add_argument('--retries', type=int, default=0, help='瞬时网络故障重试次数，0 至 3。')
    ap.add_argument('--timeout', type=int, default=25, help='MetaERSP 单次请求超时秒数。')
    ap.add_argument('--delay', type=float, default=0.8, help='MetaERSP 或分页请求间隔秒数。')
    ap.add_argument('--body-json', help='POST 附加请求体 JSON 字符串。')
    ap.add_argument('--checked-on', help='本地导入时填写原始采集日 YYYY-MM-DD。')
    ap.add_argument('--from-har', type=Path, help='从浏览器 DevTools 导出的 .har 文件提取数据库记录。')
    ap.add_argument('--from-json', type=Path, help='从本地保存的 API JSON 响应提取数据库记录。')
    ap.add_argument('--from-html', type=Path, help='从本地保存的导航页 HTML 兜底解析记录。')
    ap.add_argument(
        '--output',
        type=Path,
        default=REPO_ROOT / 'pipeline' / 'raw' / 'zzu_raw_catalog.json',
        help='原始记录输出路径。',
    )
    args = ap.parse_args()

    if sum(bool(v) for v in (args.probe, args.metaersp, args.api_url, args.from_json,
                             args.from_har, args.from_html)) != 1:
        ap.error('必须选择且只能选择一种数据来源。')
    if args.api_url or args.probe:
        from normalize_catalog import sanitize_url
        url = args.api_url or args.portal_url
        if sanitize_url(url) != (url, False):
            ap.error('请仅使用不含认证参数的公开 URL。')
    if args.probe:
        report = probe_portal(args.portal_url)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    filters = {}
    if args.metaersp:
        records = fetch_metaersp_live(library_code=args.library_code, show_mode=args.show_mode,
                                      delay=args.delay, report=filters, retries=args.retries, timeout=args.timeout)
        source_mode = f'metaersp:{args.library_code}:{args.show_mode}'
    elif args.from_har:
        records = import_from_har(args.from_har)
        source_mode = f'har:{args.from_har.name}'
    elif args.from_json:
        records = extract_records_from_payload(read_json(args.from_json))
        source_mode = f'json:{args.from_json.name}'
    elif args.from_html:
        records = import_from_html(args.from_html, args.portal_url)
        source_mode = f'html:{args.from_html.name}'
    elif args.api_url:
        extra_body = json.loads(args.body_json) if args.body_json else None
        records = fetch_paginated_api(
            args.api_url,
            method=args.method,
            page_param=args.page_param,
            size_param=args.size_param,
            page_size=args.page_size,
            max_pages=args.max_pages,
            delay=args.delay,
            extra_body=extra_body,
        )
        source_mode = 'api:' + urlsplit(args.api_url).hostname
    else:
        ap.error('请指定 --metaersp、--probe、--api-url、--from-har、--from-json 或 --from-html 之一。')
        return

    if not records:
        raise ValueError('未取得任何数据库记录，保留旧文件。')
    if any(not isinstance(r, dict) or not any(str(v).strip() for k, v in r.items()
               if str(k).lower() in TITLE_FIELD_HINTS and isinstance(v, str)) for r in records):
        raise ValueError('存在缺少名称的数据库记录。')
    if args.output.exists():
        previous = read_json(args.output)
        if isinstance(previous, dict) and previous.get('metaersp') and not filters:
            raise ValueError('请为简表或导入数据指定独立输出，避免覆盖完整详情。')
        if isinstance(previous, dict) and previous.get('metaersp') and filters:
            known_ids = {row['databaseNum'] for row in previous.get('records', [])}
            remaining = {row['databaseNum'] for row in records}
            if not known_ids <= remaining:
                raise ValueError('原有数据库 ID 减少，请输出至新路径后核对差异。')
        if isinstance(previous, dict) and len(previous.get('records', [])) > len(records):
            raise ValueError('记录减少，请输出至新路径后核对差异。')
    payload = {
        'portal_url': args.portal_url,
        'source_mode': source_mode,
        'count': len(records),
        'records': records,
    }
    if args.metaersp or args.api_url:
        payload['collected_at'] = collection_time()
    elif args.checked_on:
        payload['checked_on'] = datetime.strptime(args.checked_on, '%Y-%m-%d').date().isoformat()
    if filters:
        payload['metaersp'] = filters
    write_json(args.output, payload)
    print(json.dumps({'output': str(args.output), 'source_mode': source_mode, 'count': len(records),
                      **filters}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
