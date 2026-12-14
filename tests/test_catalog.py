"""Automated tests for zzu-research-database-catalog live 200-DB assets and catalog.py CLI."""

from __future__ import annotations

from datetime import date
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote


REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / '.agents' / 'skills' / 'zzu-research-database-catalog'
ASSETS_DIR = SKILL_DIR / 'assets'
CATALOG_PY = SKILL_DIR / 'scripts' / 'catalog.py'


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CATALOG_PY), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        check=False,
    )


def load_catalog_module():
    spec = importlib.util.spec_from_file_location('zzu_catalog', CATALOG_PY)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestAssetIntegrity(unittest.TestCase):
    def test_official_metaersp_snapshot(self):
        mod = load_catalog_module()
        records = mod.library_catalog()
        stats = mod.snapshot_meta()['metaersp']
        self.assertEqual(stats['subject_filters'], 20)
        self.assertEqual(stats['record_type_filters'], 25)
        self.assertEqual(stats['descriptions'], 199)
        self.assertEqual(stats['carsi'], 40)
        self.assertEqual(stats['descriptions'], sum(bool(r.get('description')) for r in records))
        self.assertEqual(stats['with_subjects'], sum(bool(r['metadata']['学科']) for r in records))
        self.assertEqual(stats['with_record_types'], sum(bool(r['metadata']['类型']) for r in records))
        self.assertEqual(stats['carsi'], sum(mod.supports_carsi(r) for r in records))
        self.assertEqual(stats['trials'], sum(r['status'] == '试用' for r in records))
        self.assertEqual(stats['self_built'], sum(r['status'] == '自建' for r in records))
        credential = re.compile(r'(?<!\w)(?:loginpwd|loginname|password|passcode|accessid|code)\s*=', re.I)
        for item in records:
            access = item['access_assessment']
            self.assertEqual(access['carsi_supported'], 'CARSI' in access['off_campus_methods'])
            self.assertNotIn('综合资源', item['metadata']['类型'])
            self.assertFalse(re.search(r'<(?:/?[a-zA-Z]+|!)', item.get('description', '')), item['id'])
            self.assertFalse(credential.search(unquote(json.dumps(item, ensure_ascii=False))), item['id'])
            for key in ('account_login', 'fields', 'export', 'api_permission'):
                self.assertEqual(access[key], 'not_tested')
        self.assertTrue(all(row['runtime_test'] == 'not_run' for row in mod.read_jsonl('tool_options.jsonl')))

    def test_no_xmu_leftovers_or_leaked_credentials_in_zzu_assets(self):
        forbidden = (
            'library.xmu.edu.cn',
            '厦门大学',
            '厦大',
            'loginPwd=',
            'loginName=',
            'passcode=',
            'accessId=',
            'password=',
            'download_sch.cgi?code=',
        )
        for path in ASSETS_DIR.iterdir():
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8')
            for token in forbidden:
                self.assertNotIn(token, text, f'Found forbidden token {token!r} in {path.name}')

    def test_live_snapshot_referential_integrity_and_counts(self):
        lib = [json.loads(l) for l in (ASSETS_DIR / 'catalog.jsonl').read_text('utf-8').splitlines() if l.strip()]
        ext = [json.loads(l) for l in (ASSETS_DIR / 'external_sources.jsonl').read_text('utf-8').splitlines() if l.strip()]
        tools = [json.loads(l) for l in (ASSETS_DIR / 'tool_options.jsonl').read_text('utf-8').splitlines() if l.strip()]
        matches = [json.loads(l) for l in (ASSETS_DIR / 'research_matches.jsonl').read_text('utf-8').splitlines() if l.strip()]
        projects = json.loads((ASSETS_DIR / 'research_projects.json').read_text('utf-8'))
        snapshot = json.loads((ASSETS_DIR / 'snapshot.json').read_text('utf-8'))

        self.assertEqual(snapshot['snapshot_mode'], 'live_portal_snapshot')
        self.assertEqual(snapshot['library_code'], '051002')
        self.assertEqual(len(lib), 200)
        self.assertEqual(len(ext), 14)

        all_ids = {r['id'] for r in (*lib, *ext)}
        self.assertEqual(len(all_ids), len(lib) + len(ext))
        self.assertEqual(snapshot['counts']['library'], len(lib))
        self.assertEqual(snapshot['counts']['external'], len(ext))
        self.assertEqual(snapshot['counts']['projects'], len(projects))
        self.assertEqual(snapshot['counts']['matches'], len(matches))

        for item in lib:
            self.assertTrue(
                item['url'].startswith('https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum=DB_'),
                f"Unexpected ZZU detail URL: {item['url']}",
            )
        for row in tools:
            self.assertIn(row['source_id'], all_ids)
        for row in matches:
            self.assertIn(row['source_id'], all_ids)


class TestCatalogCLI(unittest.TestCase):
    def test_stats_and_projects(self):
        proc = run_cli('stats')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['library_total'], 200)
        self.assertEqual(data['external_total'], 14)
        self.assertGreaterEqual(data['carsi_supported_count'], 20)
        self.assertEqual(data['carsi_supported_count'], data['snapshot']['metaersp']['carsi'])
        self.assertGreaterEqual(data['tool_survey_total'], 200)

        proc_p = run_cli('projects')
        self.assertEqual(proc_p.returncode, 0, proc_p.stderr)
        projects = json.loads(proc_p.stdout)
        self.assertEqual(len(projects), 5)

    def test_find_recall_and_filters(self):
        expectations = [
            ('化学', 'zzu-DB_5851bcd50daec69ec0a5a866f6423854'),
            ('XRD', 'zzu-DB_b06abbb24a5dcf2b5a93707905210e54'),
            ('WOS', 'zzu-DB_46ce3e670c6b44e74a5131eac84fd7f0'),
            ('SD', 'zzu-DB_fb68d16e7e554983bf60e186f9e92295'),
            ('Scopus', 'zzu-DB_36fc6da1b3f8452da1a92cfdc214f279'),
            ('CSMAR', 'zzu-DB_85371388b37747c3ac83422642a08d4f'),
            ('EPS', 'zzu-DB_18db64f0789f43b18db484c0a6b66254'),
            ('法宝', 'zzu-DB_03f03cb66a75416388faf5a8f721acd9'),
            ('PubMed', 'zzu-DB_ec8abe5df6c11de5dffdf297e3af9444'),
            ('柳叶刀', 'zzu-DB_f510b0bae01b2d172a8a5c77415c5935'),
            ('石刻', 'zzu-DB_b0275bb9367f4b968cb0f819403e6482'),
            ('方志', 'zzu-DB_7bfe4d2d2fad466e97c92074a7e37cf8'),
            ('壹专利', 'zzu-DB_c56ff73de8fd1bce81c98388582e0c53'),
            ('World Bank', 'ext-world-bank-wdi'),
        ]
        for query, expected_id in expectations:
            proc = run_cli('find', query)
            self.assertEqual(proc.returncode, 0, f'Query {query} failed: {proc.stderr}')
            payload = json.loads(proc.stdout)
            ids = [item['id'] for item in payload['results'][:6]]
            self.assertIn(expected_id, ids, f'Expected {expected_id} in top-6 for {query}, got {ids}')

        carsi_proc = run_cli('find', '知网', '--carsi')
        self.assertEqual(carsi_proc.returncode, 0, carsi_proc.stderr)
        carsi_results = json.loads(carsi_proc.stdout)['results']
        self.assertTrue(carsi_results)
        self.assertTrue(all(r['carsi_supported'] for r in carsi_results))

    def test_show_attaches_accurate_tools_without_xmu_hardcode(self):
        checks = {
            'zzu-DB_fb68d16e7e554983bf60e186f9e92295': 'ScienceDirect API',
            'zzu-DB_46ce3e670c6b44e74a5131eac84fd7f0': 'Web of Science API',
            'zzu-DB_36fc6da1b3f8452da1a92cfdc214f279': 'Elsevier Scopus APIs',
            'zzu-DB_1303f5c99f9aa56c86d39f85e8a1fdb5': 'Elsevier SciVal APIs',
            'zzu-DB_c87051b988764662b36096d494a49049': 'CNKI Skills（cookjohn）',
            'zzu-DB_85371388b37747c3ac83422642a08d4f': 'csmar-web-mcp',
            'zzu-DB_03f03cb66a75416388faf5a8f721acd9': '北大法宝 MCP',
            'zzu-DB_c169983f438d4a6a9193055a807599ad': 'DuXiu MCP Server',
            'zzu-DB_a8a192825a17422fb39041942205c23f': 'OpenAGS paper-search-mcp（IEEE Metadata）',
            'zzu-DB_5851bcd50daec69ec0a5a866f6423854': 'CAS Common Chemistry API',
            'zzu-DB_ec8abe5df6c11de5dffdf297e3af9444': 'NCBI Entrez Programming Utilities (E-utilities)',
            'zzu-DB_aebdc8db78a572401236f75e8c80c263': 'DOAJ Public REST API',
            'ext-world-bank-wdi': 'World Bank Indicators API v2',
        }
        for source_id, expected_candidate in checks.items():
            proc = run_cli('show', source_id)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            tools = payload['optional_tools']
            self.assertIsNotNone(tools, f'Missing optional_tools for {source_id}')
            names = [c['name'] for c in tools['candidates']]
            self.assertIn(expected_candidate, names, f'{source_id} candidates={names}')

    def test_plan_for_all_projects(self):
        projects = json.loads(run_cli('projects').stdout)
        for proj in projects:
            for req in proj['requirements']:
                proc = run_cli('plan', proj['id'], req['id'])
                self.assertEqual(proc.returncode, 0, f"{proj['id']}/{req['id']}: {proc.stderr}")
                plan_data = json.loads(proc.stdout)
                self.assertTrue(plan_data['requirement']['sources'])

    def test_build_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / 'zzu.sqlite3'
            proc = run_cli('build-sqlite', str(db_path))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            summary = json.loads(proc.stdout)
            self.assertEqual(summary['sources'], 214)
            self.assertGreaterEqual(summary['tool_surveys'], 200)

            conn = sqlite3.connect(db_path)
            try:
                src_cnt = conn.execute('SELECT COUNT(*) FROM source').fetchone()[0]
                tool_cnt = conn.execute('SELECT COUNT(*) FROM optional_tool_survey').fetchone()[0]
                self.assertEqual(src_cnt, summary['sources'])
                self.assertEqual(tool_cnt, summary['tool_surveys'])
            finally:
                conn.close()

    def test_audit_csv_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            good_csv = Path(tmp) / 'good.csv'
            good_csv.write_text(
                'stock_code,trade_date,close\n'
                '000001,2024-01-02,9.21\n'
                '000001,2024-12-31,11.50\n',
                encoding='utf-8-sig',
            )
            ok = run_cli(
                'audit-csv', str(good_csv),
                '--required', 'stock_code', 'trade_date', 'close',
                '--key', 'stock_code', 'trade_date',
                '--date-column', 'trade_date',
                '--start', '2024-01-02',
                '--end', '2024-12-31',
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertTrue(json.loads(ok.stdout)['passed'])

            bad_csv = Path(tmp) / 'bad.csv'
            bad_csv.write_text(
                'stock_code,trade_date,close\n'
                '000001,2024-01-02,9.21\n'
                '000001,2024-01-02,NA\n',
                encoding='utf-8-sig',
            )
            bad = run_cli(
                'audit-csv', str(bad_csv),
                '--required', 'stock_code', 'trade_date', 'close',
                '--key', 'stock_code', 'trade_date',
                '--date-column', 'trade_date',
            )
            self.assertEqual(bad.returncode, 1)
            report = json.loads(bad.stdout)
            self.assertFalse(report['passed'])
            self.assertEqual(report['key_check']['duplicate_key_rows'], 1)
            self.assertEqual(report['null_counts']['close'], 1)

    def test_trial_expiration_annotation(self):
        mod = load_catalog_module()
        rec = {
            'id': 'zzu-trial-1',
            'metadata': {'试用期限': '2026-01-01至2026-06-30'},
            'access_assessment': {'catalog_status': '试用', 'trial_period': '2026-01-01至2026-06-30'},
        }
        expired = mod.annotate_access_assessment(rec, today=date(2026, 12, 13))
        self.assertTrue(expired['trial_expired'])
        self.assertIn('trial_status_note', expired)

        active = mod.annotate_access_assessment(rec, today=date(2026, 5, 1))
        self.assertFalse(active['trial_expired'])
        self.assertEqual(active['trial_days_remaining'], 60)


if __name__ == '__main__':
    unittest.main()
