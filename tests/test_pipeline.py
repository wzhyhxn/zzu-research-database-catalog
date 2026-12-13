"""End-to-end tests for MetaERSP HAR ingestion, URL credential sanitization, tool matching, sync, and diff."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / 'pipeline'))

import diff_snapshot  # noqa: E402
import fetch_zzu_catalog  # noqa: E402
import match_tools  # noqa: E402
import normalize_catalog  # noqa: E402
import sync_matches  # noqa: E402


SKILL_ASSETS = REPO_ROOT / '.agents' / 'skills' / 'zzu-research-database-catalog' / 'assets'
TOOL_KB = REPO_ROOT / 'pipeline' / 'data' / 'tool_kb.json'


class TestZZUPipeline(unittest.TestCase):
    def test_metaersp_har_extraction_sanitization_and_rebind(self):
        mock_metaersp_response = {
            'flag': True,
            'code': 200,
            'data': [
                {
                    'layout': 'left',
                    'tagSet': [
                        {
                            'customTagName': '中文数据库',
                            'portalGuideVoList': [
                                {
                                    'databaseNum': 'DB_MOCK_CNKI',
                                    'customName': '中国知网(CNKI)资源总库',
                                    'databaseUrl': 'https://www.cnki.net',
                                    'buildStatus': 2,
                                    'buildStatusName': '商业',
                                    'whetherProxy': True,
                                    'styleVoList': [{'name': '公网'}],
                                },
                                {
                                    'databaseNum': 'DB_MOCK_CSMAR',
                                    'customName': '国泰安CSMAR系列研究数据库',
                                    'databaseUrl': 'http://data.csmar.com/',
                                    'buildStatus': 2,
                                    'buildStatusName': '商业',
                                    'whetherProxy': True,
                                    'styleVoList': [{'name': '公网'}],
                                },
                                {
                                    'databaseNum': 'DB_MOCK_RESSET',
                                    'customName': 'RESSET金融研究数据库',
                                    'databaseUrl': 'http://db.resset.com/UserLogin?loginName=demo&loginPwd=secret999',
                                    'buildStatus': 2,
                                    'buildStatusName': '商业',
                                    'whetherProxy': True,
                                    'styleVoList': [{'name': '公网'}],
                                },
                            ],
                        }
                    ],
                },
                {
                    'layout': 'right',
                    'tagSet': [
                        {
                            'customTagName': '外文数据库',
                            'portalGuideVoList': [
                                {
                                    'databaseNum': 'DB_MOCK_SD',
                                    'customName': 'Elsevier ScienceDirect',
                                    'databaseUrl': 'https://www.sciencedirect.com',
                                    'buildStatus': 2,
                                    'buildStatusName': '商业',
                                    'whetherProxy': True,
                                    'styleVoList': [{'name': '公网'}],
                                },
                                {
                                    'databaseNum': 'DB_MOCK_TRIAL',
                                    'customName': '某新开通试用AI文献平台',
                                    'databaseUrl': 'https://example.org',
                                    'buildStatus': 3,
                                    'buildStatusName': '试用',
                                    'trialStart': '2026-01-01',
                                    'trialEnd': '2026-06-30',
                                    'whetherProxy': True,
                                },
                            ],
                        },
                        {
                            'customTagName': '免费数据库',
                            'portalGuideVoList': [
                                # Cross-listed duplicate should deduplicate keeping commercial entry
                                {
                                    'databaseNum': 'DB_MOCK_SD',
                                    'customName': 'Elsevier ScienceDirect',
                                    'databaseUrl': 'https://www.sciencedirect.com',
                                    'buildStatus': 2,
                                    'buildStatusName': '商业',
                                }
                            ],
                        },
                    ],
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            har_file = tmp / 'zzu_mock.har'
            har_payload = {
                'log': {
                    'entries': [
                        {
                            'request': {
                                'method': 'POST',
                                'url': 'https://api.metaersp.cn/metaapi/meta-bc-resource/edge/ldb/v1.5/portalLdbguideList',
                            },
                            'response': {
                                'content': {
                                    'mimeType': 'application/json',
                                    'text': json.dumps(mock_metaersp_response, ensure_ascii=False),
                                }
                            },
                        }
                    ]
                }
            }
            har_file.write_text(json.dumps(har_payload, ensure_ascii=False), encoding='utf-8')

            extracted = fetch_zzu_catalog.import_from_har(har_file)
            self.assertEqual(len(extracted), 5)

            raw_json = tmp / 'raw.json'
            raw_json.write_text(json.dumps({'records': extracted}, ensure_ascii=False), encoding='utf-8')

            work_assets = tmp / 'assets'
            work_assets.mkdir()
            shutil.copy2(SKILL_ASSETS / 'external_sources.jsonl', work_assets / 'external_sources.jsonl')
            shutil.copy2(SKILL_ASSETS / 'public_checks.jsonl', work_assets / 'public_checks.jsonl')

            # Project referencing old IDs with match_hint to verify --auto-rebind
            csmar_proj = [{
                'id': 'listed-company-disclosure-trading',
                'title': '测试重绑',
                'scope': '测试',
                'requirements': [{
                    'id': 'stock-trading',
                    'label': '股票行情',
                    'needed': '代码与收盘价',
                    'sources': [
                        {
                            'id': 'zzu-old-csmar',
                            'match_hint': 'csmar',
                            'rank': 1,
                            'fit': 'listed_module',
                            'evidence': 'test',
                            'checks': [],
                            'urls': [],
                        },
                        {
                            'id': 'zzu-old-resset',
                            'match_hint': 'resset',
                            'rank': 2,
                            'fit': 'listed_module',
                            'evidence': 'test',
                            'checks': [],
                            'urls': [],
                        },
                    ],
                }],
            }]
            (work_assets / 'research_projects.json').write_text(
                json.dumps(csmar_proj, ensure_ascii=False, indent=2),
                encoding='utf-8',
            )

            norm_summary = normalize_catalog.normalize_file(
                raw_path=raw_json,
                output_catalog=work_assets / 'catalog.jsonl',
                output_snapshot=work_assets / 'snapshot.json',
                checked_on='2026-12-13',
                portal_url='https://resourcelib.zzu.edu.cn/databaseList',
                detail_url_template='https://resourcelib.zzu.edu.cn/databaseDetail?databaseNum={id}',
                id_prefix='zzu-',
                snapshot_mode='live_portal_snapshot',
            )
            self.assertEqual(norm_summary['written'], 5)

            # Verify credential query params were stripped
            cat_text = (work_assets / 'catalog.jsonl').read_text('utf-8')
            self.assertNotIn('secret999', cat_text)
            self.assertNotIn('loginPwd', cat_text)
            self.assertIn('已自动脱敏', cat_text)

            match_summary = match_tools.match_catalog_tools(
                assets_dir=work_assets,
                kb_path=TOOL_KB,
                institution='郑州大学',
                checked_on='2026-12-13',
            )
            self.assertGreaterEqual(match_summary['matched'], 4)

            tools_map = {
                json.loads(l)['source_id']: json.loads(l)
                for l in (work_assets / 'tool_options.jsonl').read_text('utf-8').splitlines()
                if l.strip()
            }
            sd_names = [c['name'] for c in tools_map['zzu-DB_MOCK_SD']['candidates']]
            self.assertIn('ScienceDirect API', sd_names)
            self.assertNotIn('Web of Science API', sd_names)

            sync_summary = sync_matches.sync_all(work_assets, auto_rebind=True)
            rebound_targets = {r['to'] for r in sync_summary['rebound']}
            self.assertEqual(rebound_targets, {'zzu-DB_MOCK_CSMAR', 'zzu-DB_MOCK_RESSET'})

            report = diff_snapshot.diff_catalogs(
                SKILL_ASSETS / 'catalog.jsonl',
                work_assets / 'catalog.jsonl',
                today=date(2026, 12, 13),
            )
            self.assertEqual(report['added_count'], 5)
            self.assertEqual(report['expired_trials_count'], 1)
            self.assertEqual(report['expired_trials'][0]['id'], 'zzu-DB_MOCK_TRIAL')
            md = diff_snapshot.render_markdown(report)
            self.assertIn('已过试用截止日提醒', md)

    def test_powershell_local_installer_idempotent(self):
        if sys.platform != 'win32':
            self.skipTest('PowerShell installer test runs on Windows')
        script = REPO_ROOT / 'scripts' / 'update-skill.ps1'
        with tempfile.TemporaryDirectory() as tmp_str:
            skills_dir = Path(tmp_str) / 'client' / 'skills'
            cmd = [
                'powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                '-File', str(script), '-Local', '-SkillsDir', str(skills_dir),
            ]
            first = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(first.returncode, 0, first.stderr)
            installed_skill = skills_dir / 'zzu-research-database-catalog'
            self.assertTrue((installed_skill / 'SKILL.md').is_file())
            self.assertTrue((installed_skill / 'scripts' / 'catalog.py').is_file())
            self.assertTrue((installed_skill / '.catalog-version.json').is_file())

            second = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn('False', second.stdout)


if __name__ == '__main__':
    unittest.main()
