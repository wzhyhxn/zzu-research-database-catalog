#!/usr/bin/env python3
"""Build a university-agnostic tool knowledge base from upstream MIT tool surveys + ZZU curated tools."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PIPELINE_DATA, compact_key, read_json, read_jsonl, write_json


XMU_REPLACEMENTS = (
    ('厦门大学图书馆', '{institution}图书馆'),
    ('厦门大学', '{institution}'),
    ('厦大网页试用', '{institution}网页访问或试用'),
    ('厦大校内', '{institution}校内'),
    ('厦大馆藏', '{institution}馆藏'),
    ('厦大目录', '{institution}目录'),
    ('厦大', '{institution}'),
    ('XMU', '{institution}'),
)

STATUS_PRIORITY = {
    'dedicated_tool': 4,
    'reusable_interface': 3,
    'adaptation_needed': 2,
    'unverified_lead': 1,
    'not_found': 0,
}

# Explicit mapping from flagship upstream source IDs to canonical alias keys so main platform entries
# take clear precedence over narrow sub-modules (e.g. main CNKI over CNKI AI, ScienceDirect Journals over Books).
FLAGSHIP_UPSTREAM_KEYS = {
    '13543612': 'cnki',
    '13542762': 'csmar',
    '13543062': 'sciencedirect',
    '13543332': 'wos',
    '13543632': 'wos',
    '13543622': 'springer',
    '13542712': 'wiley',
    '14688595': 'ieee',
    '13542812': 'ei',
    '13543072': 'scifinder',
    '13543162': 'pkulaw',
    '13543222': 'resset',
    '13542732': 'cell',
    '13542652': 'acs',
    '13542682': 'aps',
    '13542672': 'aip',
    '13543252': 'iop',
    '13543662': 'ams',
    '14647335': 'acm',
    '15591385': 'patyee',
    '13543772': 'wanqing_minguo',
    '13543802': 'emerald',
    '13543302': 'asce',
    '16001005': 'sinomed',
    '13543192': 'duxiu',
    '13543722': 'ebsco',
    '13542952': 'nature',
    '13543052': 'science',
    '13543042': 'sage',
}

PAREN_SUFFIX_RE = re.compile(r'[（(][^（）()]{0,120}[)）]')


def scrub_institution_data(value):
    if isinstance(value, str):
        cleaned = value
        for old, new in XMU_REPLACEMENTS:
            cleaned = cleaned.replace(old, new)
        return cleaned
    if isinstance(value, list):
        result = []
        for item in value:
            # Drop upstream university-specific catalog URLs from evidence_urls
            if isinstance(item, str) and 'library.xmu.edu.cn' in item:
                continue
            result.append(scrub_institution_data(item))
        return result
    if isinstance(value, dict):
        result = {k: scrub_institution_data(v) for k, v in value.items()}
        if result.get('url') == 'https://github.com/ElsevierDev/elsapy':
            result['candidate_status'] = '上游仓库已归档，仅作历史参考，未实测'
        return result
    return value


def derive_match_terms(source_id: str, title: str, metadata: dict, alias_map: dict) -> tuple[list[str], str | None]:
    terms: list[str] = []
    base_title = PAREN_SUFFIX_RE.sub('', title).strip()
    for candidate in (title, base_title):
        if candidate and len(compact_key(candidate)) >= 4 and candidate not in terms:
            terms.append(candidate)

    raw_aliases = metadata.get('别名')
    if isinstance(raw_aliases, str):
        for piece in re.split(r'[;；,，/、]+', raw_aliases):
            piece = piece.strip()
            if piece and len(compact_key(piece)) >= 4 and piece not in terms:
                terms.append(piece)
    elif isinstance(raw_aliases, list):
        for piece in raw_aliases:
            piece = str(piece).strip()
            if piece and len(compact_key(piece)) >= 4 and piece not in terms:
                terms.append(piece)

    canonical_key = FLAGSHIP_UPSTREAM_KEYS.get(source_id)
    if canonical_key and canonical_key in alias_map:
        for tok in alias_map[canonical_key].get('strict_tokens', []):
            if tok not in terms:
                terms.append(tok)
    return terms, canonical_key


def zzu_priority_tool_entries(checked_on: str) -> list[dict]:
    """Curated, evidence-backed tool entries prioritized for ZZU signature disciplines & public sources."""
    return [
        {
            'kb_id': 'kb-pubmed-ncbi',
            'canonical_key': 'pubmed',
            'canonical_name': 'PubMed / MEDLINE（NCBI E-utilities）',
            'match_terms': [
                'ext-pubmed-ncbi', 'PubMed', 'PubMed本地检索系统', 'MEDLINE', 'NCBI PubMed',
            ],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': 'NCBI 公开服务可检索 PubMed 题录和 PMC 元数据。二者的记录范围和标识符不同，机构本地系统及全文权限需另行核验。',
            'api_prerequisites': 'NCBI E-utilities 公开免认证可用（限 3 req/s），申请免费 NCBI API Key 后提升至 10 req/s；批量抓取须遵守 NCBI 使用政策。',
            'candidates': [
                {
                    'name': 'NCBI Entrez Programming Utilities (E-utilities)',
                    'kind': '官方 REST API',
                    'url': 'https://www.ncbi.nlm.nih.gov/books/NBK25501/',
                    'scope': 'PubMed、PMC、MeSH、Gene 等 NCBI 全系库检索与元数据获取',
                    'operations': 'esearch 检索 PMID、esummary/efetch 获取结构化 XML/JSON、elink 关联全文与引文',
                    'output': 'XML / JSON',
                    'batch': '支持 retmax/retstart 与 WebEnv 历史服务器分页批量导出',
                    'auth': '公开访问或免费 NCBI API Key',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': [
                        'https://www.ncbi.nlm.nih.gov/books/NBK25501/',
                        'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/',
                    ],
                },
                {
                    'name': 'Biopython Bio.Entrez',
                    'kind': '开源 Python SDK',
                    'url': 'https://biopython.org/docs/latest/Tutorial/chapter_entrez.html',
                    'github_url': 'https://github.com/biopython/biopython',
                    'license': 'Biopython License / BSD-3-Clause',
                    'scope': '封装 NCBI E-utilities，适合科研脚本批量检索与解析 PubMed',
                    'operations': 'Entrez.esearch / efetch / esummary 与 XML 解析',
                    'output': 'Python dict / XML',
                    'batch': '支持 WebEnv 分批下载',
                    'auth': '设置 Entrez.email 与可选 API Key',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': [
                        'https://biopython.org/docs/latest/Tutorial/chapter_entrez.html',
                        'https://github.com/biopython/biopython',
                    ],
                },
            ],
        },
        {
            'kb_id': 'kb-pubchem',
            'canonical_key': None,
            'canonical_name': 'PubChem（NCBI PUG-REST）',
            'match_terms': ['ext-pubchem', 'PubChem', 'PUG-REST'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '公开化合物结构、SMILES/InChI、理化性质、生物活性与文献交叉索引。',
            'api_prerequisites': 'NCBI 公开免 Key API，限频约 5 req/s，大批量下载建议优先使用官方 FTP 镜像。',
            'candidates': [
                {
                    'name': 'PubChem PUG-REST API',
                    'kind': '官方 REST API',
                    'url': 'https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest',
                    'scope': '按 CID、名称、SMILES、InChIKey 查询化合物结构、属性、相似结构与生物测定',
                    'operations': '单分子与批量属性查询、子结构/相似度检索',
                    'output': 'JSON / CSV / SDF / XML',
                    'batch': '支持单次多 CID 逗号列表及异步 ListKey 查询',
                    'auth': '免认证（公开服务，须遵守速率限制）',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest'],
                },
            ],
        },
        {
            'kb_id': 'kb-clinicaltrials',
            'canonical_key': None,
            'canonical_name': 'ClinicalTrials.gov API v2',
            'match_terms': ['ext-clinicaltrials', 'ClinicalTrials', 'ClinicalTrials.gov'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '全球注册临床试验方案、入排标准、干预措施、结局指标与结果摘要。',
            'api_prerequisites': '美国 NLM 官方公开 REST API v2，免登录即可检索与导出。',
            'candidates': [
                {
                    'name': 'ClinicalTrials.gov REST API v2',
                    'kind': '官方 REST API',
                    'url': 'https://clinicaltrials.gov/data-api/api',
                    'scope': '按疾病条件、药物干预、申办方、国家、招募状态与 NCT 编号检索临床试验',
                    'operations': 'GET /api/v2/studies 与 /api/v2/studies/{nctId}',
                    'output': 'JSON / CSV',
                    'batch': '支持 pageSize 与 pageToken 游标分页',
                    'auth': '免认证（公开数据）',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://clinicaltrials.gov/data-api/api'],
                },
            ],
        },
        {
            'kb_id': 'kb-scifinder-cas',
            'canonical_key': 'scifinder',
            'canonical_name': 'SciFinder / CAS（化学文摘）',
            'match_terms': ['SciFinder', 'SciFinder-n', 'Chemical Abstracts'],
            'status': 'reusable_interface',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': 'SciFinder 网页端覆盖化学物质、反应路线、文献与专利；开放的 CAS Common Chemistry API 仅覆盖公开常见物质，完整 API 需独立 CAS Partner 授权。',
            'api_prerequisites': '{institution}师生需用学校邮箱注册机构授权的 SciFinder 个人账号；严禁自动化爬取 SciFinder 网页；少量公开物质核对可使用 CAS Common Chemistry API。',
            'candidates': [
                {
                    'name': 'CAS Common Chemistry API',
                    'kind': '官方公开子集 API',
                    'url': 'https://commonchemistry.cas.org/api-overview',
                    'scope': '约 50 万种常见公开化学物质的 CAS RN、分子式、SMILES、InChI 与基本理化性质（非完整 SciFinder）',
                    'operations': '按 CAS 号、名称、SMILES 查询公开物质详情',
                    'output': 'JSON',
                    'batch': '仅支持单条/小批量查询，须遵循 CAS API 条款',
                    'auth': '公开接口或按 CAS 文档申请 API Key',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://commonchemistry.cas.org/api-overview'],
                },
            ],
        },
        {
            'kb_id': 'kb-openalex',
            'canonical_key': None,
            'canonical_name': 'OpenAlex 开放学术图谱',
            'match_terms': ['ext-openalex', 'OpenAlex'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '全球开放学术论文、作者、机构、期刊、概念主题与引文网络元数据（CC0）。',
            'api_prerequisites': '基础检索可匿名使用。游标翻页及较大规模获取请按官方认证文档配置 API Key，并核对当日额度。',
            'candidates': [
                {
                    'name': 'OpenAlex REST API',
                    'kind': '官方 REST API',
                    'url': 'https://help.openalex.org/api/authentication/',
                    'scope': 'Works、Authors、Sources、Institutions、Topics 全字段过滤与分组聚合',
                    'operations': '全文/标题/DOI/ORCID/ROR 检索、引文关系与 group_by 统计',
                    'output': 'JSON',
                    'batch': '支持 cursor 游标分页及官方快照，配额以最新文档为准',
                    'auth': '基础检索可匿名，游标翻页需 API Key',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://help.openalex.org/api/authentication/'],
                },
                {
                    'name': 'pyalex',
                    'kind': '开源 Python SDK',
                    'url': 'https://github.com/J535D165/pyalex',
                    'github_url': 'https://github.com/J535D165/pyalex',
                    'license': 'MIT',
                    'scope': 'OpenAlex 官方文档推荐的轻量 Python 客户端',
                    'operations': '链式过滤、分页迭代与摘要倒排索引还原',
                    'output': 'Python dict / JSON',
                    'batch': '内置 paginate 游标迭代器',
                    'auth': '按客户端版本配置 OpenAlex API Key，勿将密钥写入项目',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://github.com/J535D165/pyalex'],
                },
            ],
        },
        {
            'kb_id': 'kb-crossref',
            'canonical_key': None,
            'canonical_name': 'Crossref REST API',
            'match_terms': ['ext-crossref', 'Crossref'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '全球出版商 DOI 注册元数据、参考文献列表、资助信息与出版时间核验。',
            'api_prerequisites': '免费公开 API，User-Agent 中提供联系邮箱可进入 Polite 通道。',
            'candidates': [
                {
                    'name': 'Crossref REST API',
                    'kind': '官方 REST API',
                    'url': 'https://api.crossref.org/swagger-ui/index.html',
                    'scope': '按 DOI、题名、作者、ISSN、资助号检索出版元数据',
                    'operations': '/works/{doi}、/works?query=...、/journals/{issn}/works',
                    'output': 'JSON',
                    'batch': '支持 cursor 深度分页',
                    'auth': '免认证（Polite pool 需提供 mailto）',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': [
                        'https://api.crossref.org/swagger-ui/index.html',
                        'https://www.crossref.org/documentation/retrieve-metadata/rest-api/',
                    ],
                },
            ],
        },
        {
            'kb_id': 'kb-scopus',
            'canonical_key': 'scopus',
            'canonical_name': 'Scopus（Elsevier Scopus APIs）',
            'match_terms': ['Scopus'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '覆盖 Scopus 文献检索、摘要、引文统计、作者与机构画像元数据；实际返回字段取决于学校机构订阅及 Elsevier API 权限层级。',
            'api_prerequisites': '需在 Elsevier Developer Portal 申请免费 API Key，并在{institution}校园网 IP 或配合 InstToken 下调用机构订阅视图。',
            'candidates': [
                {
                    'name': 'Elsevier Scopus APIs',
                    'kind': '官方 REST API',
                    'url': 'https://dev.elsevier.com/sc_apis.html',
                    'scope': 'Scopus Search、Abstract Retrieval、Author/Affiliation Retrieval、Serial Title',
                    'operations': '布尔检索、按 EID/DOI/Scopus ID 提取题录与引文计数',
                    'output': 'JSON / XML',
                    'batch': '支持 start/count 与 cursor 分页，受周配额限制',
                    'auth': 'Elsevier API Key（校园网 IP 或 InstToken 扩展机构视图）',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://dev.elsevier.com/sc_apis.html'],
                },
                {
                    'name': 'pybliometrics',
                    'kind': '开源 Python SDK',
                    'url': 'https://github.com/pybliometrics-dev/pybliometrics',
                    'github_url': 'https://github.com/pybliometrics-dev/pybliometrics',
                    'license': 'MIT',
                    'scope': '学术界广泛使用的 Scopus / SciVal API Python 封装库（带本地缓存）',
                    'operations': 'ScopusSearch、AbstractRetrieval、AuthorRetrieval、AffiliationRetrieval',
                    'output': 'Python namedtuple / DataFrame',
                    'batch': '自动分页并本地缓存以节省配额',
                    'auth': 'Elsevier API Key + 可选 InstToken',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': [
                        'https://github.com/pybliometrics-dev/pybliometrics',
                        'https://pybliometrics.readthedocs.io/',
                    ],
                },
            ],
        },
        {
            'kb_id': 'kb-scival',
            'canonical_key': 'scival',
            'canonical_name': 'SciVal API（Elsevier）',
            'match_terms': ['SciVal'],
            'status': 'reusable_interface',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '支持机构、学者与学科主题的科研产出与影响力指标查询；具体可用端点取决于{institution}的 SciVal 模块订阅与 API 授权。',
            'api_prerequisites': '需申请 Elsevier API Key 及机构 SciVal API 访问授权。',
            'candidates': [
                {
                    'name': 'Elsevier SciVal APIs',
                    'kind': '官方 REST API',
                    'url': 'https://dev.elsevier.com/scival.html',
                    'scope': 'Institution / Author / Country / Topic Metrics 与基准对标',
                    'operations': '按机构或作者 ID 查询 FWCI、发文量、合作率等指标',
                    'output': 'JSON / XML',
                    'batch': '支持多实体 ID 批量查询，受机构配额限制',
                    'auth': 'Elsevier API Key + SciVal 机构授权',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://dev.elsevier.com/scival.html'],
                },
            ],
        },
        {
            'kb_id': 'kb-doaj',
            'canonical_key': 'doaj',
            'canonical_name': 'DOAJ Public REST API',
            'match_terms': ['DOAJ', 'Directory of Open Access Journals'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '开放获取期刊目录与文章级元数据检索（CC0/CC BY）。',
            'api_prerequisites': '只读检索端点免认证公开可用；写操作需 API Key。',
            'candidates': [
                {
                    'name': 'DOAJ Public REST API',
                    'kind': '官方 REST API',
                    'url': 'https://doaj.org/api/docs',
                    'scope': 'OA 期刊清单、ISSN 核验与 OA 文章题录检索',
                    'operations': 'GET /api/search/articles/{query} 与 /api/search/journals/{query}',
                    'output': 'JSON',
                    'batch': '支持 page/pageSize 分页及官方全量数据转储',
                    'auth': '只读免认证',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://doaj.org/api/docs'],
                },
            ],
        },
        {
            'kb_id': 'kb-plos',
            'canonical_key': 'plos',
            'canonical_name': 'PLOS Search API',
            'match_terms': ['PLoS', 'PLOS', '公共科学图书馆'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': 'PLOS 全系列开放获取期刊（含 PLOS ONE、PLOS Biology、PLOS Medicine 等）全文与元数据检索。',
            'api_prerequisites': 'PLOS 官方 Solr 检索接口免费公开开放，须遵守温和请求频率。',
            'candidates': [
                {
                    'name': 'PLOS Search API',
                    'kind': '官方 REST API',
                    'url': 'https://api.plos.org/',
                    'scope': 'PLOS 期刊文章题录、摘要、正文与章节字段检索',
                    'operations': 'Solr 查询语法过滤、字段投影（fl）与分页',
                    'output': 'JSON / XML / CSV',
                    'batch': '支持 start/rows 分页',
                    'auth': '免认证（公开服务）',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://api.plos.org/'],
                },
            ],
        },
        {
            'kb_id': 'kb-world-bank-wdi',
            'canonical_key': None,
            'canonical_name': 'World Bank Indicators API v2',
            'match_terms': ['ext-world-bank-wdi'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '覆盖世界发展指标（WDI）等跨国年度宏观、社会与环境序列。',
            'api_prerequisites': '世界银行官方公开 REST API，无需注册与 Key。',
            'candidates': [
                {
                    'name': 'World Bank Indicators API v2',
                    'kind': '官方 REST API',
                    'url': 'https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation',
                    'scope': '按国家/地区代码与指标代码读取跨国时间序列与元数据',
                    'operations': 'GET /v2/country/{iso}/indicator/{code}?format=json',
                    'output': 'JSON / XML / CSV',
                    'batch': '支持多国家分号拼接及 page/per_page 分页',
                    'auth': '免认证（公开数据）',
                    'candidate_status': '具公开依据，已做单条公开样本核验',
                    'evidence_urls': [
                        'https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation',
                    ],
                },
            ],
        },
        {
            'kb_id': 'kb-fred',
            'canonical_key': None,
            'canonical_name': 'FRED / ALFRED API',
            'match_terms': ['ext-fred'],
            'status': 'dedicated_tool',
            'checked_on': checked_on,
            'runtime_test': 'not_run',
            'coverage': '美国圣路易斯联储维护的宏观经济与金融时间序列，ALFRED 支持历史实时版本（vintage）。',
            'api_prerequisites': '需在 FRED 官网免费注册账号并申请 API Key。',
            'candidates': [
                {
                    'name': 'FRED Web Services API',
                    'kind': '官方 REST API',
                    'url': 'https://fred.stlouisfed.org/docs/api/fred/',
                    'scope': '序列检索、观测值提取、发布批次与 realtime_start/end 历史版本查询',
                    'operations': 'series/observations、series/search、releases',
                    'output': 'JSON / XML',
                    'batch': '支持按序列与发布批次循环拉取',
                    'auth': '免费 FRED API Key',
                    'candidate_status': '具公开依据，未实测',
                    'evidence_urls': ['https://fred.stlouisfed.org/docs/api/fred/'],
                },
            ],
        },
    ]


def build_kb(upstream_assets: Path | None, output: Path, checked_on: str) -> dict:
    alias_map = read_json(PIPELINE_DATA / 'alias_map.json')
    entries: list[dict] = []
    seen_keys: set[str] = set()
    claimed_canonical_keys: set[str] = set()

    curated = zzu_priority_tool_entries(checked_on)
    for item in curated:
        entries.append(item)
        seen_keys.add(compact_key(item['canonical_name']))
        if item.get('canonical_key'):
            claimed_canonical_keys.add(item['canonical_key'])

    imported_count = 0
    if upstream_assets is not None:
        up_cat = {row['id']: row for row in read_jsonl(upstream_assets / 'catalog.jsonl')}
        up_tools = read_jsonl(upstream_assets / 'tool_options.jsonl')
        # Prioritize flagship IDs first, then richer tool statuses and candidate counts.
        up_tools.sort(
            key=lambda row: (
                1 if row['source_id'] in FLAGSHIP_UPSTREAM_KEYS else 0,
                STATUS_PRIORITY.get(row.get('status', 'not_found'), 0),
                len(row.get('candidates', [])),
            ),
            reverse=True,
        )
        for row in up_tools:
            if not row.get('candidates') and row.get('status') == 'not_found':
                continue
            source = up_cat.get(row['source_id'])
            if not source:
                continue
            title = source.get('title', '').strip()
            if any(name in title for name, _ in XMU_REPLACEMENTS) or 'xmu.edu.cn' in str(row).lower().replace('library.xmu.edu.cn', ''):
                continue  # A local repository or other institution-specific service cannot be transferred.
            ck = compact_key(title)
            if not ck or ck in seen_keys:
                continue
            seen_keys.add(ck)
            match_terms, canonical_key = derive_match_terms(
                row['source_id'],
                title,
                source.get('metadata') or {},
                alias_map,
            )
            if canonical_key in claimed_canonical_keys:
                canonical_key = None
            elif canonical_key:
                claimed_canonical_keys.add(canonical_key)

            entries.append({
                'kb_id': f"kb-up-{row['source_id']}",
                'canonical_key': canonical_key,
                'canonical_name': title,
                'match_terms': match_terms,
                'status': row['status'],
                'checked_on': row.get('checked_on', checked_on),
                'runtime_test': row.get('runtime_test', 'not_run'),
                'coverage': scrub_institution_data(row.get('coverage', '')),
                'api_prerequisites': scrub_institution_data(row.get('api_prerequisites', '')),
                'candidates': scrub_institution_data(row.get('candidates', [])),
                'provenance': 'adapted_from_mit_upstream_tool_survey',
            })
            imported_count += 1

    payload = {
        'schema_version': '1.1',
        'generated_on': checked_on,
        'entry_count': len(entries),
        'curated_count': len(curated),
        'imported_from_upstream_count': imported_count,
        'entries': entries,
    }
    write_json(output, payload)
    return {
        'output': str(output),
        'entry_count': len(entries),
        'imported_from_upstream_count': imported_count,
    }


def main():
    ap = argparse.ArgumentParser(description='构建跨高校可复用的数据库工具知识库 tool_kb.json。')
    ap.add_argument(
        '--upstream-assets',
        type=Path,
        help='可选：上游 MIT 仓库的 assets/ 目录路径（含 catalog.jsonl 与 tool_options.jsonl）。',
    )
    ap.add_argument(
        '--output',
        type=Path,
        default=PIPELINE_DATA.parent / 'output' / 'tool_kb.json',
        help='输出的知识库 JSON 路径。',
    )
    ap.add_argument('--checked-on', default=date.today().isoformat(), help='核验日期 YYYY-MM-DD。')
    args = ap.parse_args()
    summary = build_kb(args.upstream_assets, args.output, args.checked_on)
    print(summary)


if __name__ == '__main__':
    main()
