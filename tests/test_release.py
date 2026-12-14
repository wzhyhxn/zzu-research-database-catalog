"""Release checks use only temporary directories, fixtures and bundled public data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import common
import fetch_zzu_catalog as fetch
import normalize_catalog as norm
import refresh_catalog
import sync_matches
from verify_assets import FILES, readme_block, scan, verify
import catalog
from common import SKILL_ASSETS, read_json, read_jsonl, write_json, write_jsonl


class TestAcquisition(unittest.TestCase):
    def test_mixed_guide_merges_rich_fields_and_primary_group(self):
        first = dict(databaseNum='DB_A', customName='A', intro='detail', customTagName='免费数据库')
        second = dict(databaseNum='DB_A', customName='A', intro='', customTagName='中文数据库')
        rows = fetch.extract_metaersp_guide({'data': [
            first, {'tagSet': [{'customTagName': '中文数据库', 'portalGuideVoList': [second]}]},
            second, dict(second, databaseNum='DB_B')]})
        self.assertEqual([i['databaseNum'] for i in rows], ['DB_A', 'DB_B'])
        self.assertEqual(rows[0]['intro'], 'detail')
        self.assertEqual(rows[0]['customTagName'], '中文数据库')
        self.assertEqual(rows[0]['extraTagNames'], ['免费数据库'])

    def test_flat_duplicates_and_status_conflicts(self):
        row = dict(databaseNum='DB_A', customName='A', buildStatus=0)
        self.assertEqual(fetch.extract_metaersp_guide([row, row]), [row])
        with self.assertRaisesRegex(ValueError, 'buildStatus'):
            fetch.extract_metaersp_guide([row, dict(row, buildStatus=2)])
        with self.assertRaisesRegex(ValueError, 'customName'):
            fetch.extract_metaersp_guide([row, dict(row, customName='B')])

    def test_invalid_nested_or_flat_responses_stop(self):
        for bad in [[{'tagSet': [None]}], [{'tagSet': [{}]}], [None],
                    [{'databaseNum': '   ', 'customName': 'test'}],
                    [{'databaseNum': 'DB_a', 'customName': 'no intro'}],
                    [{'databaseNum': 'DB_a', 'customName': 'x', 'intro': {}}],
                    [{'databaseNum': 'DB_a', 'customName': 'x', 'intro': 'A', 'buildStatus': 8}],
                    [{'databaseNum': 'DB_a', 'customName': 'x', 'intro': 'A'}]]:
            with self.subTest(bad=bad), patch.object(fetch, 'http_request_json',
                    return_value={'flag': True, 'code': 200, 'data': bad}):
                with self.assertRaises(ValueError):
                    fetch.fetch_metaersp_live(delay=0)

    def test_timeout_retry_and_tls_eof(self):
        ok = {'flag': True, 'code': 200, 'data': [{'databaseNum': 'DB_A', 'customName': 'A'}]}
        with patch.object(fetch, 'http_request_json', side_effect=[
                TimeoutError(), URLError(ssl.SSLEOFError()), ok]) as request, patch.object(fetch.time, 'sleep') as sleep:
            self.assertEqual(fetch.fetch_metaersp_live(show_mode='concise', retries=2, timeout=5), ok['data'])
            self.assertEqual(request.call_count, 3)
            self.assertEqual(request.call_args.kwargs['timeout'], 5)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 4])

    def test_access_denial_is_not_retried(self):
        for status in (401, 403, 429):
            exc = HTTPError(fetch.METAERSP_GUIDE_URL, status, 'denied', {}, None)
            with patch.object(fetch, 'http_request_json', side_effect=exc) as request:
                with self.assertRaises(RuntimeError):
                    fetch.fetch_metaersp_live(retries=2)
                self.assertEqual(request.call_count, 1)

    def test_incomplete_import_keeps_valid_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / 'previous.json'
            source = Path(tmp) / 'input.json'
            old.write_text('{"records":[{"title":"original"}]}', encoding='utf-8')
            original = old.read_bytes()
            for data in [[], {'data': []}, {'data': [{'tagSet': 'invalid'}]}]:
                write_json(source, data)
                with patch.object(sys, 'argv', ['fetch', '--from-json', str(source), '--output', str(old)]):
                    with self.assertRaises(ValueError):
                        fetch.main()
                self.assertEqual(old.read_bytes(), original)

    def test_bad_vocabulary_and_ignored_status_filters(self):
        row = dict(databaseNum='DB_A', customName='A', intro='A', buildStatus=3, customTagName='中文数据库')
        def reply(data):
            return {'flag': True, 'code': 200, 'data': data}
        subject = {'customSubjectName': '化学', 'id': 3}
        for subjects, types in [([subject, subject], ['期刊']), ([subject], ['期刊', '期刊 ']),
                                ([dict(subject, libraryCode='different')], ['期刊'])]:
            with patch.object(fetch, 'http_request_json',
                              side_effect=[reply([row]), reply(subjects), reply(types)]):
                with self.assertRaisesRegex(ValueError, '词表'):
                    fetch.fetch_metaersp_live(delay=0)
        with patch.object(fetch, 'http_request_json', side_effect=map(reply, [
                [row], [subject], ['期刊'], [row], [row], [], []])):
            with self.assertRaisesRegex(ValueError, '建设状态'):
                fetch.fetch_metaersp_live(delay=0)


class TestCleaning(unittest.TestCase):
    def test_hidden_and_encoded_html(self):
        text, _ = norm.clean_public_text(
            '<p>中文 <b>Journal</b> &amp; Index</p><style>NO</style><script>NO</script>'
            '<template><p>NO</p></template><p>R&amp;D</p>')
        self.assertEqual(text, '中文 Journal & Index R&D')
        self.assertEqual(norm.clean_public_text('&lt;script&gt;NO&lt;/script&gt;Visible')[0], 'Visible')

    def test_nested_auth_userinfo_and_unsafe_schemes(self):
        for url in ('https://example.org/?target=https%253A%252F%252Fa.test%253Faccess_token%253DSYNTHETIC',
                    'https://example.org/#access_token=SYNTHETIC',
                    'https://name:SYNTHETIC@example.org/path',
                    'https://example.org/download;jsessionid=SYNTHETIC',
                    'https://example.org/path?X-Amz-Signature=SYNTHETIC'):
            self.assertEqual(norm.sanitize_url(url), ('https://example.org/', True))
        for url in ['javascript:void(0)', 'data:,SYNTHETIC', 'https://[bad', 'https://host:wrong/']:
            self.assertEqual(norm.sanitize_url(url), (None, True))
        for secret in ['Authorization: Bearer SYNTHETIC', 'Cookie: fake=SYNTHETIC',
                       '账号为SYNTHETIC', '密码：<br>SYNTHETIC', 'api_key=SYNTHETIC']:
            text, flag = norm.clean_public_text('<p>公开</p>' + secret + '<p>Public</p>')
            self.assertTrue(flag)
            self.assertEqual(text, '公开 Public')

    def test_concise_hints_are_not_permissions(self):
        raw = {'databaseNum': 'DB_A', 'customName': 'test platform', 'customTagName': '中文数据库'}
        hints = {'test': {'strict_tokens': ['test platform'], 'subjects': '医学', 'carsi_hint': True}}
        result = norm.normalize_record(raw, hints, '2026-01-01', norm.DEFAULT_PORTAL_URL,
                                       norm.DEFAULT_DETAIL_TEMPLATE, 'zzu-')
        self.assertEqual(result['provenance']['subjects'], 'inferred')
        self.assertEqual(result['provenance']['carsi'], 'unknown')
        self.assertEqual(result['status'], '未知')
        self.assertFalse(result['access_assessment']['carsi_supported'])
        self.assertFalse(norm.infer_carsi('0', 'https://example.org/', True))
        self.assertFalse(catalog.supports_carsi({'access_assessment': {
            'carsi_supported': False, 'off_campus_methods': ['CARSI']}}))

    def test_date_not_inferred_from_processing_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'raw.json'
            payload = {'records': [{'customName': 'Test', 'databaseNum': 'DB_A'}]}
            output = path.with_suffix('.jsonl')
            snap = Path(tmp) / 'snapshot.json'
            def run(day):
                norm.normalize_file(path, output, snap, day, norm.DEFAULT_PORTAL_URL,
                                    norm.DEFAULT_DETAIL_TEMPLATE, 'zzu-', 'imported_snapshot')
            write_json(path, payload)
            with self.assertRaisesRegex(ValueError, '日期'):
                run(None)
            write_json(path, dict(payload, collected_at='2026-01-01T19:00:00+00:00'))
            run(None)
            self.assertEqual(read_json(snap)['checked_on'], '2026-01-02')
            with self.assertRaisesRegex(ValueError, '日期'):
                run('2026-01-01')
            self.assertEqual(read_json(snap)['checked_on'], '2026-01-02')


class TestRelease(unittest.TestCase):
    def test_computed_coverage_matches_all_assets_and_readme(self):
        measured = verify(SKILL_ASSETS)
        stats = catalog.stats()
        self.assertTrue(stats['coverage_consistent'])
        self.assertEqual(stats['coverage'], measured['coverage'])
        self.assertEqual(stats['by_status'], measured['by_status'])
        self.assertEqual(stats['by_group'], measured['by_group'])
        self.assertEqual(stats['tool_survey_total'], measured['counts']['tool_options'])
        self.assertIn(readme_block(measured), (ROOT / 'README.md').read_text('utf-8'))

    def test_snapshot_drift_is_visible(self):
        snapshot = catalog.snapshot_meta()
        snapshot['metaersp']['descriptions'] += 1
        with patch.object(catalog, 'snapshot_meta', return_value=snapshot):
            self.assertFalse(catalog.stats()['coverage_consistent'])

    def test_orphans_backlinks_unknown_tags_and_counts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in FILES:
                shutil.copyfile(SKILL_ASSETS / name, base / name)
            for name, field, invalid in [
                ('public_checks.jsonl', 'source_id', 'ext-missing'),
                ('tool_options.jsonl', 'source_id', 'zzu-missing'),
                ('research_matches.jsonl', 'rank', 999),
                ('catalog.jsonl', 'research_matches', [{'rank': 999}]),
                ('catalog.jsonl', 'metadata', {'学科': '非馆方标签', '类型': ''})]:
                path = base / name
                rows = read_jsonl(path)
                rows[0][field] = invalid
                write_jsonl(path, rows)
                with self.subTest(name=name, field=field), self.assertRaises(ValueError):
                    verify(base)
                shutil.copyfile(SKILL_ASSETS / name, path)
            snap = read_json(base / 'snapshot.json')
            snap['counts']['requirements'] += 1
            write_json(base / 'snapshot.json', snap)
            with self.assertRaisesRegex(ValueError, '计数'):
                verify(base)

    def test_windows_cleanup_retry_preserves_validation_error(self):
        error = OSError('temporary directory still busy')
        error.winerror = 145
        with patch.object(refresh_catalog, 'TemporaryDirectory') as factory, patch.object(
                refresh_catalog.time, 'sleep') as sleep:
            temp = factory.return_value
            temp.name = 'fixture'
            temp.cleanup.side_effect = [error, None]
            with self.assertRaisesRegex(ValueError, 'invalid data'):
                with refresh_catalog.staging_directory():
                    raise ValueError('invalid data')
            self.assertEqual(temp.cleanup.call_count, 2)
            sleep.assert_called_once_with(0.05)

    def test_staging_failure_leaves_assets_and_readme_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in FILES:
                shutil.copyfile(SKILL_ASSETS / name, base / name)
            readme = base / 'README.md'
            shutil.copyfile(ROOT / 'README.md', readme)
            expected = {p: p.read_bytes() for p in base.iterdir()}
            with patch.object(refresh_catalog, 'fetch_metaersp_live', side_effect=TimeoutError()):
                with self.assertRaises(TimeoutError):
                    refresh_catalog.refresh(base, readme, apply=True)
            with patch.object(refresh_catalog, 'fetch_metaersp_live', return_value=[{}]):
                with self.assertRaises(ValueError):
                    refresh_catalog.refresh(base, readme, apply=True)
            self.assertEqual(expected, {p: p.read_bytes() for p in base.iterdir()})

    def test_full_offline_refresh_is_repeatable_and_protects_against_loss(self):
        # Reconstruct a detail envelope from public fields. No live service or HAR required.
        lib = read_jsonl(SKILL_ASSETS / 'catalog.jsonl')
        meta = read_json(SKILL_ASSETS / 'snapshot.json')
        report = meta['metaersp']
        rows = []
        for item in lib:
            access = item['access_assessment']
            code = str(access['metaersp_build_status'])
            filters = {'subjects': list(filter(None, item['metadata']['学科'].split(';'))),
                       'recordTypes': list(filter(None, item['metadata']['类型'].split(';'))),
                       'carsi': access['carsi_supported']}
            if code in ('1', '3'):
                filters['buildStatus'] = code
            rows.append({'databaseNum': item['id'][4:], 'customName': item['title'],
                         'customTagName': access['metaersp_groups'][0],
                         'intro': '<p>Sample</p>' if item.get('description') else None,
                         'buildStatus': int(code), 'officialFilters': filters})
        raw = {'source_mode': 'metaersp:051002:detail', 'records': rows, 'count': len(rows),
               'portal_url': norm.DEFAULT_PORTAL_URL, 'collected_at': meta['collected_at'],
               'metaersp': {'subject_counts': report['subject_counts'],
                            'record_type_counts': report['record_type_counts'],
                            'carsi': report['carsi'], 'requests': meta['request_count'],
                            'build_status_counts': {'1': report['self_built'], '3': report['trials']}}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                refresh_catalog, 'collection_time', return_value=meta['collected_at']):
            base = Path(tmp)
            assets = base / 'assets'
            shutil.copytree(SKILL_ASSETS, assets)
            md = base / 'README.md'
            md.write_text('<!-- snapshot:start -->stale<!-- snapshot:end -->', 'utf-8')
            src = base / 'sample.json'
            write_json(src, raw)
            preview = refresh_catalog.refresh(assets, md, raw=src)
            self.assertIn('README.md', preview['changed_files'])
            self.assertIn('stale', md.read_text('utf-8'))
            refresh_catalog.refresh(assets, md, raw=src, apply=True)
            self.assertIn(readme_block(verify(assets)), md.read_text('utf-8'))
            self.assertEqual(refresh_catalog.refresh(assets, md, raw=src, apply=True)['changed_files'], [])
            original = {p: p.read_bytes() for p in [md, *assets.iterdir()]}
            next(r for r in rows if r['intro'])['intro'] = ''
            write_json(src, raw)
            with self.assertRaisesRegex(ValueError, '覆盖'):
                refresh_catalog.refresh(assets, md, raw=src, apply=True)
            self.assertEqual(original, {p: p.read_bytes() for p in [md, *assets.iterdir()]})

    def test_rename_failure_rolls_back_entire_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            one, two, three = (base / n for n in ('a', 'b', 'c'))
            one.write_bytes(b'old')
            three.write_bytes(b'older')
            replace = os.replace
            def simulate(src, dst):
                if dst == three:
                    raise OSError('simulated')
                replace(src, dst)
            with patch.object(common.os, 'replace', side_effect=simulate), self.assertRaises(OSError):
                common.write_batch({one: 'new', two: 'new', three: 'new'})
            self.assertEqual({p: p.read_bytes() for p in base.iterdir()}, {one: b'old', three: b'older'})

    def test_duplicate_ids_and_ambiguous_rebind(self):
        record = {'id': 'a', 'title': 'Example'}
        with self.assertRaisesRegex(ValueError, '重复'):
            sync_matches.derive([], [record], [record])
        self.assertIsNone(sync_matches.resolve_hint_id('x', [record, dict(record, id='b')],
                                                       {'x': {'aliases': ['Example']}}))

    def test_alias_precision_and_access_conflicts(self):
        results = catalog.find('PubMed Central', 5)['results']
        self.assertIn('PMC', results[0]['title'])
        self.assertNotIn('MEDLINE', results[0]['aliases'])
        for item in catalog.library_catalog():
            acc = item['access_assessment']
            if item['group'] == '免费OA资源' and acc['metaersp_build_status'] == 2:
                self.assertNotIn('公网直连', acc['off_campus_methods'])
                self.assertTrue(acc['notices'])

    def test_private_fallback_requires_matching_url(self):
        record = next(r for r in catalog.library_catalog() if r['id'] in catalog.tool_index())
        with tempfile.TemporaryDirectory() as tmp, patch.object(catalog, 'DATA', Path(tmp)):
            path = Path(tmp) / 'catalog.jsonl'
            write_jsonl(path, [record])
            self.assertIn(record['id'], catalog.tool_index())
            write_jsonl(path, [dict(record, url='https://example.org/')])
            self.assertNotIn(record['id'], catalog.tool_index())

    def test_knowledge_base_has_no_foreign_institution(self):
        kb = read_json(common.PIPELINE_DATA / 'tool_kb.json')
        self.assertEqual(kb['entry_count'], len(kb['entries']))
        self.assertEqual(kb['entry_count'], kb['curated_count'] + kb['imported_from_upstream_count'])
        for path in common.PIPELINE_DATA.glob('*.json'):
            self.assertNotRegex(path.read_text('utf-8'), r'(?i)厦大|厦门大学|xmu\.edu\.cn|\bXMU\b')
        for value in ['https://example.org/?token=SYNTHETIC', {'password': 'SYNTHETIC'}]:
            with self.assertRaises(ValueError):
                scan(value, 'fixture')


class TestInstall(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell')
    def test_windows_short_path_with_source_cache(self):
        import ctypes

        with tempfile.TemporaryDirectory(prefix='zzu ') as tmp:
            root = Path(tmp)
            script = root / 'scripts' / 'update-skill.ps1'
            script.parent.mkdir()
            shutil.copyfile(ROOT / 'scripts' / script.name, script)
            source = root / common.SKILL_DIR.relative_to(ROOT)
            shutil.copytree(common.SKILL_DIR, source, ignore=shutil.ignore_patterns('__pycache__'))
            cache = source / 'scripts' / '__pycache__'
            cache.mkdir()
            (cache / 'demo.pyc').write_bytes(b'fixture')

            # Windows may expose TEMP via a DOS alias. On volumes without short
            # names the API returns the original path and we still check cleanup.
            buf = ctypes.create_unicode_buffer(32768)
            size = ctypes.windll.kernel32.GetShortPathNameW(tmp, buf, len(buf))
            self.assertTrue(0 < size < len(buf))
            dest = Path(buf.value) / 'new' / 'skills'
            cmd = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                   '-File', str(script), '-Local', '-SkillsDir', str(dest)]
            for expected in (b'True', b'False'):
                result = subprocess.run(cmd, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)
                self.assertFalse(list(dest.parent.glob('*-update-*')))
            self.assertTrue((dest / source.name / 'SKILL.md').is_file())
            self.assertFalse(list(dest.rglob('__pycache__')))
            self.assertTrue((cache / 'demo.pyc').is_file())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows PowerShell')
    def test_windows_without_hash_cmdlet_and_changed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'test client' / 'skills'
            env = dict(os.environ, TEST_DEST=str(target), TEST_SCRIPT=str(ROOT / 'scripts/update-skill.ps1'))
            def install():
                result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                    '-Command', "function Get-FileHash { throw 'unavailable' }; "
                    "(& $env:TEST_SCRIPT -Local -SkillsDir $env:TEST_DEST).changed"],
                    env=env, capture_output=True, check=True)
                return result.stdout.strip()
            self.assertEqual(install(), b'True')
            skill = target / common.SKILL_DIR.name
            (skill / '__pycache__').mkdir()
            (skill / '__pycache__' / 'module.pyc').write_bytes(b'test')
            self.assertEqual(install(), b'False')
            (skill / 'SKILL.md').write_bytes(b'changed')
            self.assertEqual(install(), b'True')
            self.assertEqual((skill / 'SKILL.md').read_bytes(), (common.SKILL_DIR / 'SKILL.md').read_bytes())
            backups = list((target.parent / 'skill-backups' / skill.name).iterdir())
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / 'SKILL.md').read_bytes(), b'changed')

    @unittest.skipIf(sys.platform == 'win32', 'Requires native POSIX Bash')
    def test_bash_idempotent_dry_run_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'test client' / 'skills'
            cmd = ['bash', str(ROOT / 'scripts/update-skill.sh'), '--local', '--skills-dir', str(target)]
            subprocess.run([*cmd, '--dry-run'], check=True, capture_output=True)
            self.assertFalse(target.exists())
            subprocess.run(cmd, check=True, capture_output=True)
            second = subprocess.run(cmd, check=True, capture_output=True)
            self.assertIn(b'Unchanged', second.stdout)
            skill = target / common.SKILL_DIR.name
            (skill / 'SKILL.md').write_bytes(b'changed')
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual((skill / 'SKILL.md').read_bytes(), (common.SKILL_DIR / 'SKILL.md').read_bytes())
            backups = list((target.parent / 'skill-backups' / skill.name).iterdir())
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / 'SKILL.md').read_bytes(), b'changed')
