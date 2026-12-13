#!/usr/bin/env python3
"""Fetch or import raw database catalog records from Zhengzhou University Library (MetaERSP).

Supports five workflows (Python 3.10+ stdlib only):
  1. --metaersp         : Directly query ZZU's MetaERSP portalLdbguideList API (supports concise/list modes).
  2. --probe            : Inspect resourcelib.zzu.edu.cn/databaseList HTML & JS bundles to discover XHR APIs.
  3. --api-url <URL>    : Paginate an arbitrary JSON API endpoint politely and save raw records.
  4. --from-har <FILE>  : Extract MetaERSP / generic database JSON payloads from a browser DevTools .har archive.
  5. --from-json <FILE> : Import a saved JSON payload copied from DevTools.
  6. --from-html <FILE> : Fallback parser for a saved databaseList HTML file.
"""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import REPO_ROOT, read_json, write_json


DEFAULT_PORTAL_URL = 'https://resourcelib.zzu.edu.cn/databaseList'
METAERSP_GUIDE_URL = 'https://api.metaersp.cn/metaapi/meta-bc-resource/edge/ldb/v1.5/portalLdbguideList'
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
        return json.loads(resp.read().decode(charset, errors='replace'))


def looks_like_db_record(obj: object) -> bool:
    if not isinstance(obj, dict) or len(obj) < 2:
        return False
    lower_keys = {str(k).lower() for k in obj.keys()}
    return bool(lower_keys & TITLE_FIELD_HINTS)


def extract_metaersp_guide(payload: object) -> list[dict]:
    """Unpack MetaERSP portalLdbguideList responses (concise tagSet blocks or list records)."""
    data = payload.get('data') if isinstance(payload, dict) else payload
    if not isinstance(data, list) or not data:
        return []

    # Format A: concise mode -> [{"layout": "left", "tagSet": [{"customTagName": "...", "portalGuideVoList": [...]}]}]
    if isinstance(data[0], dict) and 'tagSet' in data[0]:
        by_num: dict[str, dict] = {}
        order: list[str] = []
        for block in data:
            layout = block.get('layout')
            for tag_group in block.get('tagSet') or []:
                tag_name = tag_group.get('customTagName') or ''
                for raw_item in tag_group.get('portalGuideVoList') or []:
                    item = dict(raw_item)
                    item['customTagName'] = tag_name
                    item['layout'] = layout
                    db_num = str(item.get('databaseNum') or item.get('customName') or '')
                    if not db_num:
                        continue
                    if db_num in by_num:
                        existing = by_num[db_num]
                        old_tag = existing.get('customTagName', '')
                        extras = list(existing.get('extraTagNames') or [])
                        if GROUP_PRIORITY.get(tag_name, 0) > GROUP_PRIORITY.get(old_tag, 0):
                            if old_tag and old_tag not in extras:
                                extras.append(old_tag)
                            item['extraTagNames'] = extras
                            by_num[db_num] = item
                        else:
                            if tag_name and tag_name != old_tag and tag_name not in extras:
                                extras.append(tag_name)
                            existing['extraTagNames'] = extras
                    else:
                        by_num[db_num] = item
                        order.append(db_num)
        return [by_num[key] for key in order]

    # Format B: list mode -> flat list of database objects with databaseNum/customName
    if isinstance(data[0], dict) and ('databaseNum' in data[0] or 'customName' in data[0]):
        return [dict(item) for item in data if isinstance(item, dict)]

    return []


def extract_records_from_payload(payload: object) -> list[dict]:
    """Extract database records from MetaERSP envelopes or arbitrary API payloads."""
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
    show_mode: str = 'concise',
    build_status: str = '',
) -> list[dict]:
    headers = {
        'applycode': ZZU_APPLY_CODE,
        'librarycode': library_code,
        'origin': 'https://resourcelib.zzu.edu.cn',
        'referer': DEFAULT_PORTAL_URL,
    }
    body = {
        'letter': '',
        'level': '',
        'customRecTagIds': '',
        'customSubjectIds': '',
        'groupsId': None,
        'subjectCode': '',
        'recordType': '',
        'buildStatus': build_status,
        'otherVisitMode': '',
        'searchKey': '',
        'searchKeyWord': 'databaseName',
        'showMode': show_mode,
    }
    payload = http_request_json(METAERSP_GUIDE_URL, method='POST', body=body, headers=headers)
    return extract_records_from_payload(payload)


def probe_portal(portal_url: str, max_scripts: int = 8) -> dict:
    html = http_get_text(portal_url)
    script_urls = [urljoin(portal_url, m.group(1)) for m in SCRIPT_SRC_RE.finditer(html)]
    discovered: set[str] = set()
    for match in API_HINT_RE.finditer(html):
        discovered.add(match.group(1))

    inspected_scripts = []
    for script_url in script_urls[:max_scripts]:
        try:
            js_text = http_get_text(script_url, timeout=15)
            inspected_scripts.append(script_url)
            for match in API_HINT_RE.finditer(js_text):
                discovered.add(match.group(1))
        except Exception as exc:  # noqa: BLE001
            inspected_scripts.append(f'{script_url} [ERROR: {exc}]')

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
    cookie: str | None = None,
) -> list[dict]:
    headers = {'Referer': DEFAULT_PORTAL_URL}
    if cookie:
        headers['Cookie'] = cookie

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
        merged: dict[str, dict] = {}
        order: list[str] = []
        for batch in metaersp_batches:
            for item in batch:
                key = str(item.get('databaseNum') or item.get('customName') or '')
                if not key:
                    continue
                if key not in merged:
                    merged[key] = item
                    order.append(key)
                else:
                    # Merge richer fields (e.g. intro from list mode onto concise record)
                    for field, val in item.items():
                        if val not in (None, '', []) and merged[key].get(field) in (None, '', []):
                            merged[key][field] = val
        return [merged[key] for key in order]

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


def main():
    ap = argparse.ArgumentParser(description='采集或导入郑州大学图书馆数据库导航原始目录（支持 MetaERSP 接口与 HAR）。')
    ap.add_argument('--portal-url', default=DEFAULT_PORTAL_URL, help='郑大数据库导航页 URL。')
    ap.add_argument('--metaersp', action='store_true', help='直接请求郑大 MetaERSP portalLdbguideList 接口拉取全量目录。')
    ap.add_argument('--library-code', default=ZZU_LIBRARY_CODE, help='MetaERSP 馆代码（郑大为 051002）。')
    ap.add_argument('--show-mode', default='concise', choices=['concise', 'list'], help='MetaERSP 展示模式。')
    ap.add_argument('--probe', action='store_true', help='仅探测前端脚本中暴露的候选 XHR API 路径。')
    ap.add_argument('--api-url', help='直接分页请求的通用 JSON API URL。')
    ap.add_argument('--method', default='GET', choices=['GET', 'POST'], help='API 请求方式。')
    ap.add_argument('--page-param', default='pageNum', help='页码参数名。')
    ap.add_argument('--size-param', default='pageSize', help='每页条数参数名。')
    ap.add_argument('--page-size', type=int, default=100, help='每页拉取条数。')
    ap.add_argument('--max-pages', type=int, default=20, help='最大翻页数。')
    ap.add_argument('--delay', type=float, default=0.8, help='翻页间隔秒数（礼貌限速）。')
    ap.add_argument('--body-json', help='POST 附加请求体 JSON 字符串。')
    ap.add_argument('--cookie', help='可选 Cookie 头（仅本地临时使用，绝不入库）。')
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

    if args.probe:
        report = probe_portal(args.portal_url)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    if args.metaersp:
        records = fetch_metaersp_live(library_code=args.library_code, show_mode=args.show_mode)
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
            cookie=args.cookie,
        )
        source_mode = f'api:{args.api_url}'
    else:
        ap.error('请指定 --metaersp、--probe、--api-url、--from-har、--from-json 或 --from-html 之一。')
        return

    payload = {
        'portal_url': args.portal_url,
        'source_mode': source_mode,
        'count': len(records),
        'records': records,
    }
    write_json(args.output, payload)
    print(json.dumps({'output': str(args.output), 'source_mode': source_mode, 'count': len(records)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
