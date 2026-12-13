#!/usr/bin/env python3
"""Normalize raw ZZU library portal records (MetaERSP or generic) into strict catalog.jsonl + snapshot.json."""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    PIPELINE_DATA,
    SKILL_ASSETS,
    clean_html,
    compact_key,
    normalized,
    read_json,
    write_json,
    write_jsonl,
)


DEFAULT_PORTAL_URL = 'https://resourcelib.zzu.edu.cn/databaseList'
DEFAULT_DETAIL_TEMPLATE = 'https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum={id}'

SENSITIVE_QUERY_KEYS = {
    'loginname', 'loginpwd', 'password', 'passwd', 'pwd', 'passcode',
    'accessid', 'token', 'secret', 'apikey', 'api_key', 'code',
}

FIELD_CANDIDATES = {
    'id': ('databaseNum', 'id', 'dbId', 'databaseId', 'resourceId', 'resId', 'bh'),
    'title': ('customName', 'title', 'name', 'databaseName', 'dbName', 'resourceName', 'cnName', 'mc', 'zjk_mc'),
    'en_title': ('enName', 'englishName', 'enTitle', 'ywmc'),
    'aliases': ('alias', 'aliases', 'otherName', 'shortName', 'bm', '别名'),
    'group': ('customTagName', 'group', 'language', 'lang', 'languageType', 'resourceGroup', 'yz', 'category'),
    'status': ('buildStatusName', 'status', 'buyStatus', 'orderStatus', 'purchaseStatus', 'accessStatus', 'zt', '订购状态'),
    'subjects': ('subject', 'subjects', 'discipline', 'disciplines', 'subjectName', 'xk', '学科'),
    'resource_type': ('type', 'resourceType', 'docType', 'dataType', 'typeName', 'lx', '类型'),
    'description': ('intro', 'description', 'introduction', 'summary', 'content', 'abstract', 'jj', 'detail'),
    'url': ('detailUrl', 'url', 'libraryUrl', 'infoUrl', 'pageUrl'),
    'access_url': ('databaseUrl', 'accessUrl', 'directUrl', 'link', 'href', 'visitUrl', 'fwlj'),
    'carsi_url': ('carsiUrl', 'carsiLink', 'shibbolethUrl'),
    'carsi_flag': ('carsi', 'isCarsi', 'supportCarsi', 'carsiSupported', 'carsiFlag'),
    'guide_url': ('guideUrl', 'helpUrl', 'manualUrl', 'syzn'),
    'trial_period': ('trialPeriod', 'trialDate', 'trialTime', 'syqx', '试用期限'),
    'trial_start': ('trialStart', 'startDate', 'beginTime'),
    'trial_end': ('trialEnd', 'endDate', 'expireDate', 'stopTime'),
    'notices': ('suspensionExplain', 'notice', 'notices', 'remark', 'tips', 'note', 'bz'),
}

# Keyword heuristics to assign clean disciplines/types when concise API omits them
SUBJECT_HINTS = (
    (('医学', '医药', '临床', 'pubmed', 'pmc', 'lancet', 'nejm', 'ovid', 'sinomed', 'cell', 'doctors'), '临床医学;生命科学'),
    (('化学', 'chem', 'acs', 'rsc', 'scifinder', 'x-mol'), '化学;材料科学'),
    (('物理', 'aip', 'aps', 'iop', 'cern', '光学'), '物理学;光学'),
    (('数学', 'math', 'siam', 'ams', 'ems', 'msp', 'statistical'), '数学;统计学'),
    (('专利', 'patent', 'espacenet', 'uspto', 'wipo', 'j-platpat', '知识产权'), '知识产权;工程技术'),
    (('法律', '法宝', 'heinonline', '法规'), '法学'),
    (('经济', '金融', '财经', 'csmar', 'resset', 'eps', '国研', 'world bank', 'ssrn', 'emerald'), '经济学;金融学;管理学'),
    (('古籍', '方志', '民国', '石刻', '汉籍', '地方历史', '瀚堂', '历史', 'history', 'oxford text', 'times digital'), '历史学;人文学科'),
    (('土木', '机械', 'ieee', 'acm', '工程', 'compendex', 'nasa', 'ntrs', 'asce', 'asme', 'iet'), '工程技术;计算机科学'),
    (('文学', '辞海', 'dictionary', 'gutenberg', 'bartleby', 'literature', '艺术', '音乐'), '文学;艺术与人文'),
    (('外语', '英语', '考试', '职业', '慕课', '思政', '爱课程', '新东方', '起点'), '教育学习;通识资源'),
)

TYPE_HINTS = (
    (('专利', 'patent', 'espacenet', 'uspto', 'wipo', 'j-platpat', '知识产权'), '专利数据库'),
    (('古籍', '汉籍', '石刻', '瀚堂'), '古籍文献'),
    (('方志',), '地方志'),
    (('图书', '书', 'book', 'gutenberg', '爱教材', '教参', '文泉学堂', '畅想之星', '阿帕比'), '电子图书'),
    (('学位论文', '博硕', 'pqdt', 'ndltd', 'etda', '论文库'), '学位论文'),
    (('会议', 'conf'), '会议论文'),
    (('视频', '讲坛', 'jove', 'iet.tv', '慕课', '多媒体', '报告厅', '爱课程', '音乐'), '音视频与多媒体'),
    (('数据', '统计', 'csmar', 'resset', 'eps', 'world bank', 'icdd', 'pubchem', 'chemspider', '财经'), '数值事实'),
    (('文摘', '索引', 'compendex', 'scopus', 'web of science', 'cssci', 'mathscinet', 'pubmed', 'sinomed'), '文摘索引'),
    (('软件', 'endnote', 'noteexpress', 'scival', '选题'), '科研工具'),
    (('预印本', 'chemrxiv', 'ssrn', 'cogprints'), '预印本与工作论文'),
    (('期刊', 'journal', 'nature', 'science', 'lancet', 'nejm', 'plos', 'doaj', 'wiley', 'springer', 'elsevier', 'oxford', 'sage', 'jstor'), '全文期刊'),
)


def sanitize_url(url: str | None) -> tuple[str | None, bool]:
    """Strip institutional login credentials or auth codes from external URLs."""
    if not url:
        return None, False
    cleaned = url.strip()
    if not cleaned:
        return None, False
    parts = urlsplit(cleaned)
    if not parts.scheme or not parts.netloc:
        return cleaned, False
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    has_secret = any(k.lower() in SENSITIVE_QUERY_KEYS for k, _ in query_pairs)
    if has_secret:
        # Reduce credentialed login/download URL to safe origin root
        safe_origin = urlunsplit((parts.scheme, parts.netloc, '/', '', ''))
        return safe_origin, True
    return cleaned, False


def pick_first(record: dict, keys: tuple[str, ...]):
    lower_map = {str(k).lower(): v for k, v in record.items()}
    for key in keys:
        if key in record and record[key] not in (None, '', []):
            return record[key]
        low = key.lower()
        if low in lower_map and lower_map[low] not in (None, '', []):
            return lower_map[low]
    return None


def stringify_list(value) -> str:
    if value is None:
        return ''
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get('name') or item.get('label') or item.get('title') or ''))
            else:
                parts.append(str(item))
        return ';'.join(p.strip() for p in parts if p.strip())
    return clean_html(value)


def infer_group(raw_group: str, title: str, status: str) -> str:
    g = normalized(raw_group)
    t = normalized(title)
    if any(tok in g or tok in t for tok in ('ai资源', 'ai检索', 'ai 4s', 'ai知识库', '人工智能导航')):
        return 'AI资源'
    if '免费' in g or '开放' in g:
        return '免费OA资源'
    if any(tok in g for tok in ('自建', '特色', '特藏')) or status in ('自建', '特色'):
        return '自建特色'
    if any(tok in g for tok in ('外文', '英文', 'english', 'foreign', 'en')):
        return '外文资源'
    if any(tok in g for tok in ('中文', '汉语', 'chinese', 'zh', 'cn')):
        return '中文资源'
    cjk_count = sum(1 for ch in title if '\u4e00' <= ch <= '\u9fff')
    ascii_letters = sum(1 for ch in title if 'a' <= ch.lower() <= 'z')
    return '外文资源' if ascii_letters > cjk_count * 2 else '中文资源'


def infer_status(raw_status: str, raw_group: str, trial_period: str | None) -> str:
    s = normalized(raw_status)
    g = normalized(raw_group)
    if trial_period or '试用' in s or 'trial' in s:
        return '试用'
    if '自建' in s:
        return '自建'
    if '特色' in s or '特藏' in s:
        return '特色'
    if any(tok in s for tok in ('免费', '开放', 'oa', 'open access', 'free')) or '免费' in g:
        return '免费OA'
    if '商业' in s or '正式' in s:
        return '正式'
    return '正式'


def infer_carsi(raw_flag, carsi_url: str | None, alias_hint: bool | None) -> bool:
    if carsi_url:
        return True
    if isinstance(raw_flag, bool):
        return raw_flag
    if raw_flag is not None:
        token = normalized(raw_flag)
        if token in ('1', 'true', 'yes', 'y', '是', '支持', 'carsi'):
            return True
        if token in ('0', 'false', 'no', 'n', '否', '不支持'):
            return False
    return bool(alias_hint)


def infer_by_hints(title: str, hints: tuple[tuple[tuple[str, ...], str], ...], default: str) -> str:
    low = normalized(title)
    for keywords, label in hints:
        if any(kw in low for kw in keywords):
            return label
    return default


def match_alias_entry(title: str, en_title: str, access_url: str, alias_map: dict) -> dict | None:
    title_c = compact_key(title)
    hay = compact_key(f'{title} {en_title}')
    for entry in alias_map.values():
        tokens = entry.get('strict_tokens') or entry.get('aliases', [])
        for tok in tokens:
            tk = compact_key(tok)
            if not tk:
                continue
            if tk == title_c or (len(tk) >= 4 and tk in hay):
                return entry
    return None


def make_stable_id(raw_id, title: str, id_prefix: str) -> str:
    if raw_id is not None and str(raw_id).strip():
        cleaned = re.sub(r'[^0-9A-Za-z_-]+', '-', str(raw_id).strip()).strip('-')
        if cleaned:
            return cleaned if cleaned.startswith(id_prefix) else f'{id_prefix}{cleaned}'
    digest = hashlib.sha1(normalized(title).encode('utf-8')).hexdigest()[:10]
    return f'{id_prefix}h-{digest}'


def normalize_record(
    raw: dict,
    alias_map: dict,
    checked_on: str,
    portal_url: str,
    detail_url_template: str | None,
    id_prefix: str,
) -> dict | None:
    title = clean_html(pick_first(raw, FIELD_CANDIDATES['title']))
    if not title:
        return None
    en_title = clean_html(pick_first(raw, FIELD_CANDIDATES['en_title']))
    raw_id = pick_first(raw, FIELD_CANDIDATES['id'])
    record_id = make_stable_id(raw_id, title, id_prefix)

    trial_period = clean_html(pick_first(raw, FIELD_CANDIDATES['trial_period'])) or None
    if not trial_period:
        t_start = clean_html(pick_first(raw, FIELD_CANDIDATES['trial_start']))
        t_end = clean_html(pick_first(raw, FIELD_CANDIDATES['trial_end']))
        if t_start and t_end:
            trial_period = f'{t_start}至{t_end}'
        elif t_end:
            trial_period = f'至{t_end}'

    raw_group = stringify_list(pick_first(raw, FIELD_CANDIDATES['group']))
    raw_status = stringify_list(pick_first(raw, FIELD_CANDIDATES['status']))
    status = infer_status(raw_status, raw_group, trial_period)
    group = infer_group(raw_group, title, status)

    raw_access_url = clean_html(pick_first(raw, FIELD_CANDIDATES['access_url']))
    if not raw_access_url and isinstance(raw.get('pcWebsite'), dict):
        raw_access_url = clean_html(raw['pcWebsite'].get('url'))

    safe_access_url, had_credential = sanitize_url(raw_access_url)
    alias_entry = match_alias_entry(title, en_title, safe_access_url or '', alias_map)

    subjects = (
        stringify_list(pick_first(raw, FIELD_CANDIDATES['subjects']))
        or (alias_entry.get('subjects') if alias_entry else '')
        or infer_by_hints(title, SUBJECT_HINTS, '综合')
    )
    resource_type = (
        stringify_list(pick_first(raw, FIELD_CANDIDATES['resource_type']))
        or (alias_entry.get('resource_type') if alias_entry else '')
        or infer_by_hints(title, TYPE_HINTS, '综合资源')
    )
    description = clean_html(pick_first(raw, FIELD_CANDIDATES['description']))

    aliases: list[str] = []
    raw_aliases = stringify_list(pick_first(raw, FIELD_CANDIDATES['aliases']))
    for part in re.split(r'[;；,，/、]+', raw_aliases):
        if part.strip() and part.strip() not in aliases:
            aliases.append(part.strip())
    if en_title and en_title not in aliases and normalized(en_title) != normalized(title):
        aliases.append(en_title)
    if alias_entry:
        for a in alias_entry.get('aliases', []):
            if a not in aliases and normalized(a) != normalized(title):
                aliases.append(a)

    tags: list[str] = []
    if alias_entry:
        for t in alias_entry.get('tags', []):
            if t not in tags:
                tags.append(t)

    # MetaERSP style badges (公网 / 本地)
    style_names = [
        clean_html(s.get('name'))
        for s in (raw.get('styleVoList') or [])
        if isinstance(s, dict) and clean_html(s.get('name'))
    ]
    for badge in style_names:
        if badge not in tags:
            tags.append(badge)

    # Canonical detail URL on resourcelib.zzu.edu.cn
    detail_url = clean_html(pick_first(raw, FIELD_CANDIDATES['url']))
    if detail_url:
        detail_url, detail_had_cred = sanitize_url(detail_url)
        had_credential = had_credential or detail_had_cred
    if not detail_url and detail_url_template and raw_id is not None:
        detail_url = detail_url_template.format(id=str(raw_id).strip())
    if not detail_url:
        detail_url = portal_url

    carsi_url_raw = clean_html(pick_first(raw, FIELD_CANDIDATES['carsi_url']))
    carsi_url, _ = sanitize_url(carsi_url_raw)
    guide_url_raw = clean_html(pick_first(raw, FIELD_CANDIDATES['guide_url']))
    guide_url, _ = sanitize_url(guide_url_raw)

    carsi_supported = infer_carsi(
        pick_first(raw, FIELD_CANDIDATES['carsi_flag']),
        carsi_url,
        alias_entry.get('carsi_hint') if alias_entry else None,
    )

    list_links = []
    if safe_access_url and safe_access_url != detail_url:
        label = '镜像/校内入口' if ('本地' in style_names or '202.197.' in safe_access_url) else '平台官方入口'
        list_links.append({'label': label, 'url': safe_access_url})
    if carsi_url:
        list_links.append({'label': 'CARSI 校外入口', 'url': carsi_url})
    if guide_url:
        list_links.append({'label': '使用指南', 'url': guide_url})

    metadata: dict[str, str] = {
        '学科': subjects,
        '类型': resource_type,
    }
    if style_names:
        metadata['网络范围'] = ';'.join(style_names)
    if raw.get('letter'):
        metadata['首字母'] = str(raw['letter']).strip()
    if status == '试用':
        metadata['状态'] = '试用'
        if trial_period:
            metadata['试用期限'] = trial_period
    else:
        metadata['订购状态'] = status
    if aliases:
        metadata['别名'] = '; '.join(aliases)

    raw_notices = pick_first(raw, FIELD_CANDIDATES['notices'])
    notices: list[str] = []
    if isinstance(raw_notices, list):
        notices = [clean_html(n) for n in raw_notices if clean_html(n)]
    elif raw_notices:
        cleaned_notice = clean_html(raw_notices)
        if cleaned_notice:
            notices = [cleaned_notice]
    if had_credential:
        notices.append('原始访问链接含机构认证参数（已自动脱敏），请通过郑州大学图书馆数据库详情页点击进入。')
    if '本地' in style_names and '公网' not in style_names:
        notices.append('馆网标注为“本地”资源，校外访问通常需先连接郑州大学 VPN。')
    if raw.get('extraTagNames'):
        notices.append(f"馆网同时归类于：{', '.join(raw['extraTagNames'])}。")

    if status == '免费OA':
        off_campus_methods = ['公网直连']
        carsi_supported = False
    elif carsi_supported:
        off_campus_methods = ['VPN', 'CARSI']
    else:
        off_campus_methods = ['VPN']

    access_assessment: dict = {
        'catalog_checked_on': checked_on,
        'catalog_status': status,
        'network_scope': style_names,
        'off_campus_methods': off_campus_methods,
        'carsi_supported': carsi_supported,
        'account_login': 'not_tested',
        'fields': 'not_tested',
        'export': 'not_tested',
        'api_permission': 'not_tested',
        'notices': notices,
    }
    if raw.get('whetherProxy') is not None:
        access_assessment['metaersp_proxy_enabled'] = bool(raw['whetherProxy'])
    if trial_period:
        access_assessment['trial_period'] = trial_period

    item: dict = {
        'id': record_id,
        'title': title,
        'group': group,
        'url': detail_url,
        'status': status,
        'metadata': metadata,
        'tags': tags,
        'access_assessment': access_assessment,
        'research_matches': [],
    }
    if description:
        item['description'] = description
    if list_links:
        item['listLinks'] = list_links
    return item


def normalize_file(
    raw_path: Path,
    output_catalog: Path,
    output_snapshot: Path | None,
    checked_on: str,
    portal_url: str,
    detail_url_template: str | None,
    id_prefix: str,
    snapshot_mode: str,
) -> dict:
    payload = read_json(raw_path)
    raw_records = payload.get('records', payload) if isinstance(payload, dict) else payload
    if not isinstance(raw_records, list):
        raise ValueError('原始文件必须是列表或包含 records 数组的对象。')

    alias_map = read_json(PIPELINE_DATA / 'alias_map.json')
    normalized_records: list[dict] = []
    seen_ids: set[str] = set()
    skipped = 0

    for raw in raw_records:
        if not isinstance(raw, dict):
            skipped += 1
            continue
        item = normalize_record(
            raw,
            alias_map=alias_map,
            checked_on=checked_on,
            portal_url=portal_url,
            detail_url_template=detail_url_template,
            id_prefix=id_prefix,
        )
        if item is None:
            skipped += 1
            continue
        if item['id'] in seen_ids:
            skipped += 1
            continue
        seen_ids.add(item['id'])
        normalized_records.append(item)

    normalized_records.sort(key=lambda r: (r['group'], normalized(r['title']), r['id']))
    write_jsonl(output_catalog, normalized_records)

    if output_snapshot is not None:
        existing = read_json(output_snapshot) if output_snapshot.is_file() else {}
        counts = dict(existing.get('counts') or {})
        counts['library'] = len(normalized_records)
        snapshot = {
            'schema_version': '1.1',
            'institution': 'zzu',
            'institution_name': '郑州大学图书馆',
            'library_code': '051002',
            'snapshot_mode': snapshot_mode,
            'checked_on': checked_on,
            'catalog_source_url': portal_url,
            'library_home_url': 'https://library.zzu.edu.cn/',
            'off_campus_guide': '校外访问支持学校 VPN（综合服务门户/EasyConnect）及 CARSI 联邦认证（https://ds.carsi.edu.cn/）。',
            'allowed_url_prefixes': [
                'https://resourcelib.zzu.edu.cn/',
                'https://library.zzu.edu.cn/',
                'https://lib.zzu.edu.cn/',
            ],
            'catalog_status_means': '官网 MetaERSP 数据库导航标注的资源状态。校内/VPN/CARSI 用户的登录、字段与批量导出权限尚未实测。',
            'counts': counts,
        }
        write_json(output_snapshot, snapshot)

    return {
        'input': str(raw_path),
        'output_catalog': str(output_catalog),
        'written': len(normalized_records),
        'skipped': skipped,
        'snapshot_mode': snapshot_mode,
    }


def main():
    ap = argparse.ArgumentParser(description='将郑大图书馆原始目录清洗归一化为标准 catalog.jsonl。')
    ap.add_argument('raw_path', type=Path, help='原始 JSON 文件路径（pipeline/raw/zzu_raw_catalog.json）。')
    ap.add_argument('--output', type=Path, default=SKILL_ASSETS / 'catalog.jsonl', help='输出 catalog.jsonl 路径。')
    ap.add_argument('--snapshot', type=Path, default=SKILL_ASSETS / 'snapshot.json', help='同步更新的 snapshot.json 路径。')
    ap.add_argument('--checked-on', default=date.today().isoformat(), help='快照日期 YYYY-MM-DD。')
    ap.add_argument('--portal-url', default=DEFAULT_PORTAL_URL, help='馆方目录入口 URL。')
    ap.add_argument(
        '--detail-url-template',
        default=DEFAULT_DETAIL_TEMPLATE,
        help='详情页 URL 模板，默认 https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum={id}',
    )
    ap.add_argument('--id-prefix', default='zzu-', help='稳定主键前缀，默认 zzu-。')
    ap.add_argument('--snapshot-mode', default='live_portal_snapshot', help='快照模式标记。')
    args = ap.parse_args()
    summary = normalize_file(
        args.raw_path,
        output_catalog=args.output,
        output_snapshot=args.snapshot,
        checked_on=args.checked_on,
        portal_url=args.portal_url,
        detail_url_template=args.detail_url_template,
        id_prefix=args.id_prefix,
        snapshot_mode=args.snapshot_mode,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
