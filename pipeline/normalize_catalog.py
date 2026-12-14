#!/usr/bin/env python3
"""Normalize raw ZZU library portal records (MetaERSP or generic) into strict catalog.jsonl + snapshot.json."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import unescape
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    PIPELINE_DATA,
    SKILL_ASSETS,
    clean_html,
    compact_key,
    normalized,
    read_json,
    json_text,
    jsonl_text,
    write_batch,
)


DEFAULT_PORTAL_URL = 'https://resourcelib.zzu.edu.cn/databaseList'
DEFAULT_DETAIL_TEMPLATE = 'https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum={id}'

SENSITIVE_QUERY_KEYS = {
    'loginname', 'loginpwd', 'password', 'passwd', 'pwd', 'passcode',
    'accessid', 'token', 'secret', 'apikey', 'api_key', 'code', 'access_token',
    'refresh_token', 'id_token', 'authtoken', 'auth_token', 'authorization', 'auth',
    'username', 'session', 'sessionid', 'session_id', 'jsessionid', 'phpsessid', 'sid',
    'ticket', 'signature', 'sig', 'cookie', 'set-cookie', 'samlresponse', 'samlrequest',
    'x-amz-signature', 'x-amz-credential', 'x-amz-security-token', 'api-key', 'user',
    'accesstoken', 'accesskey', 'access_key', 'key', 'client_secret', 'x-api-key',
}
SECRET_PARAM = re.compile(r'(?<![a-zA-Z0-9_])(?:' + '|'.join(sorted(SENSITIVE_QUERY_KEYS))
                          + r""")["']?\s*[:：=]""", re.I)
LOGIN_TEXT = re.compile(r'(?:口令|密码|用户名|账号|帐号|激活码|授权码|访问码|账户|password|username)'
                        r'\s*(?:[:：=]|为|是)|\bbearer\s+\S+', re.I)
TEXT_URL = re.compile(r'https?://[^\s<>"“”，。；）]+', re.I)


def decoded(value: str) -> str:
    for _ in range(4):
        clean = unquote(unescape(value))
        if clean == value:
            break
        value = clean
    return value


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
    try:
        parts = urlsplit(cleaned)
        if (parts.scheme not in ('http', 'https') or not parts.hostname
                or re.search(r'[\s\\%]', parts.netloc.rsplit('@', 1)[-1])):
            return None, True
        _ = parts.port
    except ValueError:
        return None, True
    expanded = decoded(cleaned)
    if (parts.username is not None or SECRET_PARAM.search(expanded)
            or re.search(r'(?i)https?://[^/\s]+@|/(?:token|session|ticket)/[^/?#]+', expanded)
            or re.search(r'[\x00-\x1f]', expanded)):
        return urlunsplit((parts.scheme, parts.netloc.rsplit('@', 1)[-1], '/', '', '')), True
    return cleaned, False


class IntroParser(HTMLParser):
    """Keep visible text and paragraph boundaries without copying HTML attributes."""

    BLOCKS = {'p', 'br', 'div', 'li', 'tr', 'td', 'th', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
    HIDDEN = {'script', 'style', 'template', 'noscript', 'iframe', 'svg', 'object', 'head'}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BLOCKS:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCKS:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_public_text(value: object) -> tuple[str, bool]:
    """Sanitize visible links too, including text pasted outside an anchor."""
    parser = IntroParser()
    source = str(value or '')
    if re.search(r'&(?:lt|#60|#x3c);/?[a-zA-Z]', source, re.I):
        source = unescape(source)
    parser.feed(source)
    parser.close()
    redacted = False

    def safe_link(match):
        nonlocal redacted
        url, sensitive = sanitize_url(match.group())
        redacted |= sensitive
        return url or ''

    parts = []
    visible = re.sub(r'[\u200b\u200c\ufeff]', '', ''.join(parser.parts)).replace('&amp;', '&')
    skip_next = False
    for line in visible.splitlines():
        if not line.strip():
            continue
        if skip_next:
            skip_next = False
            continue
        text = TEXT_URL.sub(safe_link, line)
        expanded = decoded(text)
        if (SECRET_PARAM.search(expanded) or LOGIN_TEXT.search(expanded)
                or re.search(r'(?i)https?://[^/\s]+@', expanded)):
            skip_next = expanded.rstrip().endswith((':', '：', '='))
            redacted = True
            continue
        parts.append(text)
    return ' '.join(' '.join(parts).split()), redacted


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
        return ';'.join(clean_public_text(p)[0] for p in parts if p.strip())
    return clean_public_text(value)[0]


def infer_group(raw_group: str, title: str, status: str) -> str:
    g = normalized(raw_group)
    if g in ('中文数据库', '外文数据库', '免费数据库', '自建数据库', '试用数据库'):
        return {'中文数据库': '中文资源', '外文数据库': '外文资源', '免费数据库': '免费OA资源',
                '自建数据库': '自建特色', '试用数据库': '试用资源'}[g]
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
    return '未知'


def infer_carsi(raw_flag, carsi_url: str | None, alias_hint: bool | None) -> bool:
    if isinstance(raw_flag, bool):
        return raw_flag
    if raw_flag is not None:
        token = normalized(raw_flag)
        if token in ('1', 'true', 'yes', 'y', '是', '支持', 'carsi'):
            return True
        if token in ('0', 'false', 'no', 'n', '否', '不支持'):
            return False
    return bool(carsi_url or alias_hint)


def infer_by_hints(title: str, hints: tuple[tuple[tuple[str, ...], str], ...], default: str) -> str:
    low = normalized(title)
    for keywords, label in hints:
        if any(kw in low for kw in keywords):
            return label
    return default


def match_alias_entry(title: str, en_title: str, access_url: str, alias_map: dict) -> dict | None:
    title_c = compact_key(title)
    hay = compact_key(f'{title} {en_title}')
    best = None
    weight = (False, 0)
    for entry in alias_map.values():
        for token in entry.get('strict_tokens') or entry.get('aliases', []):
            key = compact_key(token)
            if not key or not (key == title_c or (len(key) >= 4 and key in hay)):
                continue
            rank = (key == title_c, len(key))
            if rank > weight:
                best, weight = entry, rank
    return best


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
    title = clean_public_text(pick_first(raw, FIELD_CANDIDATES['title']))[0]
    if not title:
        return None
    en_title = clean_public_text(pick_first(raw, FIELD_CANDIDATES['en_title']))[0]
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
    code = str(raw.get('buildStatus', ''))
    if code and code != 'None':
        expected = {'0': '免费', '1': '自建', '2': '商业', '3': '试用'}.get(code)
        if not expected or (raw.get('buildStatusName') and raw_status != expected):
            raise ValueError(f'{record_id} 的建设状态未知或冲突。')
        raw_status = expected
    status = infer_status(raw_status, raw_group, trial_period)
    official = raw.get('officialFilters')
    if official is not None:
        if (not isinstance(official, dict) or not isinstance(official.get('carsi'), bool)
                or not isinstance(official.get('subjects'), list)
                or not isinstance(official.get('recordTypes'), list)):
            raise ValueError(f'{record_id} 的 MetaERSP 反查结果不完整。')
        for values in (official['subjects'], official['recordTypes']):
            if (any(not isinstance(label, str) or not label.strip() or ';' in label for label in values)
                    or len(set(values)) != len(values)):
                raise ValueError(f'{record_id} 的馆方标签异常。')
        filtered = str(official.get('buildStatus', ''))
        if (filtered and filtered not in ('1', '3')) or (code in ('1', '3') and filtered != code) \
                or (filtered and code and filtered != code):
            raise ValueError(f'{record_id} 的建设状态与筛选冲突。')
        status = {'3': '试用', '1': '自建'}.get(filtered, status)
    group = infer_group(raw_group, title, status)

    raw_access_url = clean_html(pick_first(raw, FIELD_CANDIDATES['access_url']))
    if not raw_access_url and isinstance(raw.get('pcWebsite'), dict):
        raw_access_url = clean_html(raw['pcWebsite'].get('url'))

    safe_access_url, had_credential = sanitize_url(raw_access_url)
    alias_entry = match_alias_entry(title, en_title, safe_access_url or '', alias_map)

    provenance = {}
    if official is not None:
        subjects = ';'.join(official['subjects'])
        resource_type = ';'.join(official['recordTypes'])
        intro = raw.get('intro')
        provenance.update(subjects='official_filter', record_types='official_filter', carsi='official_filter')
    else:
        subjects = stringify_list(pick_first(raw, FIELD_CANDIDATES['subjects']))
        resource_type = stringify_list(pick_first(raw, FIELD_CANDIDATES['resource_type']))
        provenance['subjects'] = 'source' if subjects else 'inferred'
        provenance['record_types'] = 'source' if resource_type else 'inferred'
        subjects = subjects or (alias_entry or {}).get('subjects') or infer_by_hints(title, SUBJECT_HINTS, '')
        resource_type = (resource_type or (alias_entry or {}).get('resource_type')
                         or infer_by_hints(title, TYPE_HINTS, ''))
        if not subjects:
            provenance['subjects'] = 'unknown'
        if not resource_type:
            provenance['record_types'] = 'unknown'
        intro = pick_first(raw, FIELD_CANDIDATES['description'])
    description, intro_redacted = clean_public_text(intro)
    had_credential |= intro_redacted

    aliases: list[str] = []
    raw_aliases = stringify_list(pick_first(raw, FIELD_CANDIDATES['aliases']))
    for part in re.split(r'[;；,，/、]+', raw_aliases):
        if part.strip() and part.strip() not in aliases:
            aliases.append(part.strip())
    if en_title and en_title not in aliases and normalized(en_title) != normalized(title):
        aliases.append(en_title)
    supplied = set(aliases)
    if alias_entry:
        for a in alias_entry.get('aliases', []):
            if a not in aliases and normalized(a) != normalized(title):
                aliases.append(a)

    if aliases:
        provenance['local_aliases'] = [a for a in aliases if a not in supplied]
    tags: list[str] = []
    if alias_entry:
        for t in alias_entry.get('tags', []):
            if t not in tags:
                tags.append(t)

    if tags:
        provenance['local_tags'] = tags.copy()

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
    detail_url = '' if official is not None else clean_html(pick_first(raw, FIELD_CANDIDATES['url']))
    if not detail_url and detail_url_template and raw_id is not None:
        detail_url = detail_url_template.format(id=str(raw_id).strip())
    detail_url, detail_had_cred = sanitize_url(detail_url or portal_url)
    had_credential |= detail_had_cred

    carsi_url_raw = clean_html(pick_first(raw, FIELD_CANDIDATES['carsi_url']))
    carsi_url, carsi_redacted = sanitize_url(carsi_url_raw)
    guide_url_raw = clean_html(pick_first(raw, FIELD_CANDIDATES['guide_url']))
    guide_url, guide_redacted = sanitize_url(guide_url_raw)
    had_credential |= carsi_redacted or guide_redacted

    if official is not None:
        carsi_supported = official['carsi']
    else:
        flag = pick_first(raw, FIELD_CANDIDATES['carsi_flag'])
        carsi_supported = infer_carsi(flag, carsi_url, None)
        provenance['carsi'] = 'source' if flag is not None or carsi_url else 'unknown'

    list_links = []
    if safe_access_url and safe_access_url != detail_url:
        label = '镜像/校内入口' if ('本地' in style_names or '202.197.' in safe_access_url) else '平台官方入口'
        list_links.append({'label': label, 'url': safe_access_url})
    if carsi_url and carsi_supported:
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
        metadata['订购状态'] = status  # Legacy display key, never proof of licensing.
    if aliases:
        metadata['别名'] = '; '.join(aliases)

    raw_notices = pick_first(raw, FIELD_CANDIDATES['notices'])
    notices: list[str] = []
    for notice in (raw_notices if isinstance(raw_notices, list) else [raw_notices]):
        cleaned_notice, notice_redacted = clean_public_text(notice)
        had_credential |= notice_redacted
        if cleaned_notice:
            notices.append(cleaned_notice)
    if had_credential:
        notices.append('原始资料含认证信息（已自动脱敏），请通过郑州大学图书馆数据库详情页点击进入。')
    if '本地' in style_names and '公网' not in style_names:
        notices.append('馆网标注为“本地”资源，校外访问通常需先连接郑州大学 VPN。')
    if raw.get('extraTagNames'):
        notices.append(f"馆网同时归类于：{', '.join(raw['extraTagNames'])}。")
    if official is not None and status == '免费OA' and str(raw.get('buildStatus')) == '2':
        notices.append('馆方导航列入免费数据库，建设状态标为商业。可访问范围请以馆方详情页为准。')

    local_only = '本地' in style_names and '公网' not in style_names
    if status == '免费OA' and code != '2' and not local_only:
        off_campus_methods = ['公网直连']
    elif status == '免费OA' and code == '2' and not local_only:
        off_campus_methods = []
    else:
        off_campus_methods = ['VPN'] if status != '未知' or local_only else []
    provenance['off_campus_methods'] = 'guidance'
    provenance['group'] = 'source' if raw_group else 'inferred'
    provenance['status'] = 'derived'
    if carsi_supported:
        off_campus_methods.append('CARSI')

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
    if isinstance(raw.get('whetherProxy'), bool):
        access_assessment['metaersp_proxy_enabled'] = raw['whetherProxy']
    if raw.get('customTagName'):
        access_assessment['metaersp_groups'] = [raw_group, *raw.get('extraTagNames', [])]
    if raw.get('buildStatus') is not None:
        access_assessment['metaersp_build_status'] = raw['buildStatus']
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
        'provenance': provenance,
        'access_assessment': access_assessment,
        'research_matches': [],
    }
    if description:
        item['description'] = description
    if list_links:
        item['listLinks'] = list_links
    serialized = decoded(json.dumps(item, ensure_ascii=False))
    if SECRET_PARAM.search(serialized) or LOGIN_TEXT.search(serialized):
        raise ValueError(f'{record_id} 含未清理的认证信息。')
    if not detail_url:
        raise ValueError(f'{record_id} 无有效详情入口。')
    return item


def normalize_file(
    raw_path: Path,
    output_catalog: Path,
    output_snapshot: Path | None,
    checked_on: str | None,
    portal_url: str,
    detail_url_template: str | None,
    id_prefix: str,
    snapshot_mode: str,
) -> dict:
    payload = read_json(raw_path)
    info = payload if isinstance(payload, dict) else {}
    collected = info.get('collected_at')
    recorded_day = info.get('checked_on')
    if collected:
        timestamp = datetime.fromisoformat(collected)
        if timestamp.tzinfo is None:
            raise ValueError('采集时间必须带时区。')
        recorded_day = timestamp.astimezone(timezone(timedelta(hours=8))).date().isoformat()
    if recorded_day and checked_on and recorded_day != checked_on:
        raise ValueError('指定日期与原始采集日期不一致。')
    checked_on = recorded_day or checked_on
    if not checked_on or date.fromisoformat(checked_on).isoformat() != checked_on:
        raise ValueError('缺少可靠采集日期，请用 --checked-on YYYY-MM-DD 指定原始采集日。')
    if sanitize_url(portal_url) != (portal_url, False):
        raise ValueError('目录地址不安全。')
    source = info.get('source_mode', '')
    if source.startswith('metaersp:') and source.split(':')[1] != '051002':
        raise ValueError('馆代码不属于郑州大学。')
    if source.endswith(':detail') and not info.get('metaersp'):
        raise ValueError('缺少详情筛选报告。')
    raw_records = payload.get('records', payload) if isinstance(payload, dict) else payload
    if (not isinstance(raw_records, list) or not raw_records
            or info.get('count', len(raw_records)) != len(raw_records)):
        raise ValueError('原始文件必须是列表或包含 records 数组的对象。')
    report = payload.get('metaersp') if isinstance(payload, dict) else None
    if report is not None and (not raw_records or len(raw_records) != payload.get('count')
                               or any(not isinstance(r, dict) or not r.get('databaseNum')
                                      or not r.get('officialFilters') for r in raw_records)):
        raise ValueError('MetaERSP 原始目录不完整。')

    if report is not None:
        for row in raw_records:
            if (not isinstance(row.get('databaseNum'), str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]+', row['databaseNum'])
                    or not isinstance(row.get('customName'), str)
                    or not isinstance(row.get('customTagName'), str) or not row['customTagName'].strip()
                    or row.get('intro') is not None and not isinstance(row['intro'], str)):
                raise ValueError('MetaERSP 主键、分组、名称或简介异常。')
    if report is None and any(isinstance(r, dict) and 'officialFilters' in r for r in raw_records):
        raise ValueError('馆方筛选记录缺少对应的汇总报告。')
    if report is not None and (not isinstance(report, dict) or
                               not {'subject_counts', 'record_type_counts', 'carsi',
                                    'build_status_counts'} <= report.keys()):
        raise ValueError('MetaERSP 反查统计缺失。')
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

    if not normalized_records or skipped:
        raise ValueError('清洗结果为空、缺少名称或有重复 ID，已停止写入。')
    normalized_records.sort(key=lambda r: (r['group'], normalized(r['title']), r['id']))
    coverage = {}
    if report is not None:
        for field, key in (('学科', 'subject_counts'), ('类型', 'record_type_counts')):
            observed = Counter(label for r in normalized_records
                               for label in r['metadata'][field].split(';') if label)
            if (not isinstance(report[key], dict) or not observed
                    or any(type(v) is not int or v < 0 for v in report[key].values())
                    or observed != Counter(report[key])):
                raise ValueError(f'MetaERSP {field}统计与反查结果不一致。')
        carsi = sum(r['access_assessment']['carsi_supported'] for r in normalized_records)
        statuses = Counter(r['status'] for r in normalized_records)
        if (skipped or carsi != report['carsi']
                or {'3': statuses['试用'], '1': statuses['自建']} != report['build_status_counts']):
            raise ValueError('MetaERSP 归一化数量、CARSI 或试用/自建状态与反查结果不一致。')
        coverage = {
            'descriptions': sum(bool(r.get('description')) for r in normalized_records),
            'with_subjects': sum(bool(r['metadata']['学科']) for r in normalized_records),
            'with_record_types': sum(bool(r['metadata']['类型']) for r in normalized_records),
            'subject_counts': report['subject_counts'],
            'record_type_counts': report['record_type_counts'],
            'subject_filters': len(report['subject_counts']),
            'record_type_filters': len(report['record_type_counts']),
            'carsi': carsi,
            'trials': statuses['试用'],
            'self_built': statuses['自建'],
            'build_status_counts': dict(sorted(Counter(
                str(r['buildStatus']) for r in raw_records if r.get('buildStatus') is not None
            ).items())),
        }
        if not coverage['descriptions']:
            raise ValueError('详情简介全部为空，保留旧目录。')
    files = {output_catalog: jsonl_text(normalized_records)}

    if output_snapshot is not None:
        existing = read_json(output_snapshot) if output_snapshot.is_file() else {}
        if output_catalog.resolve() == output_snapshot.resolve():
            raise ValueError('两个输出文件必须使用不同路径。')
        if existing.get('metaersp') and not coverage:
            raise ValueError('不能用简表覆盖完整详情快照。')
        if existing.get('checked_on', '') > checked_on:
            raise ValueError('拒绝回退到更早的快照。')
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
            'off_campus_guide': '校外访问请核对学校 VPN 与馆方 CARSI 联邦认证入口（https://ds.carsi.edu.cn/）。',
            'allowed_url_prefixes': [
                'https://resourcelib.zzu.edu.cn/',
                'https://library.zzu.edu.cn/',
                'https://lib.zzu.edu.cn/',
            ],
            'catalog_status_means': '由分组及建设状态派生的兼容分类，不证明订购。校内/VPN/CARSI 用户的登录、字段与批量导出权限尚未实测。',
            'counts': counts,
        }
        if coverage:
            snapshot['metaersp'] = coverage
        if collected:
            snapshot['collected_at'] = collected
        if report and 'requests' in report:
            snapshot['request_count'] = report['requests']
        files[output_snapshot] = json_text(snapshot)
    write_batch(files)

    return {
        'input': str(raw_path),
        'output_catalog': str(output_catalog),
        'written': len(normalized_records),
        'skipped': skipped,
        'snapshot_mode': snapshot_mode,
        **coverage,
    }


def main():
    ap = argparse.ArgumentParser(description='将郑大图书馆原始目录清洗归一化为标准 catalog.jsonl。')
    ap.add_argument('raw_path', type=Path, help='原始 JSON 文件路径（pipeline/raw/zzu_raw_catalog.json）。')
    ap.add_argument('--output', type=Path, default=PIPELINE_DATA.parent / 'output' / 'catalog.jsonl', help='输出 catalog.jsonl 路径。')
    ap.add_argument('--snapshot', type=Path, default=None, help='同步更新的 snapshot.json 路径。')
    ap.add_argument('--checked-on', default=None, help='旧原始文件需显式提供采集日期 YYYY-MM-DD。')
    ap.add_argument('--portal-url', default=DEFAULT_PORTAL_URL, help='馆方目录入口 URL。')
    ap.add_argument(
        '--detail-url-template',
        default=DEFAULT_DETAIL_TEMPLATE,
        help='详情页 URL 模板，默认 https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum={id}',
    )
    ap.add_argument('--id-prefix', default='zzu-', help='稳定主键前缀，默认 zzu-。')
    ap.add_argument('--snapshot-mode', default='imported_snapshot', help='快照模式标记。')
    args = ap.parse_args()
    if any(path and path.resolve().parent == SKILL_ASSETS.resolve() for path in (args.output, args.snapshot)):
        ap.error('发布到 Skill 请使用 refresh_catalog.py，确保七个文件同步。')
    summary = normalize_file(
        args.raw_path,
        output_catalog=args.output,
        output_snapshot=args.snapshot or args.output.with_name('snapshot.json'),
        checked_on=args.checked_on,
        portal_url=args.portal_url,
        detail_url_template=args.detail_url_template,
        id_prefix=args.id_prefix,
        snapshot_mode=args.snapshot_mode,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
