"""Offline contract tests for the detail pipeline. All responses are test doubles."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import fetch_zzu_catalog as fetch
import normalize_catalog as norm
from common import read_json, read_jsonl, write_json


class TestMetaERSP(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {'databaseNum': 'DB_MOCK_CNKI', 'customName': '中国知网(CNKI)资源总库',
             'intro': '<p>全文<strong>期刊</strong>&nbsp;A</p><style>hide</style><p>学位论文</p>',
             'carsiUrl': 'https://example.org/', 'buildStatus': 2, 'buildStatusName': '商业'},
            {'databaseNum': 'DB_MOCK_SD', 'customName': 'Elsevier ScienceDirect',
             'buildStatus': 0, 'buildStatusName': '免费'},
            {'databaseNum': 'DB_MOCK_TRIAL', 'customName': '测试试用资源', 'buildStatus': 3},
            {'databaseNum': 'DB_MOCK_RESSET', 'customName': '测试自建资源', 'buildStatus': 1},
        ]
        self.requests = []
        self.responses = {
            ('customSubjectIds', '[710]'): [0],
            ('customSubjectIds', '[721]'): [0, 2],
            ('recordType', '["期刊"]'): [0, 1],
            ('recordType', '["专利"]'): [0],
            ('recordType', '["档案"]'): [],
            ('otherVisitMode', '["CARSI访问入口"]'): [1, 3],
            ('buildStatus', '["3"]'): [2],
            ('buildStatus', '["1"]'): [3],
        }

    def respond(self, url, *, method, body, headers):
        self.requests.append((url, body))
        self.assertEqual(headers['librarycode'], '051002')
        self.assertEqual(headers['applycode'], 'meta_bc')
        self.assertEqual(headers['content-type'], 'application/json;charset=UTF-8')
        self.assertEqual(headers['origin'], 'https://resourcelib.zzu.edu.cn')
        if url == fetch.METAERSP_SUBJECT_URL:
            self.assertEqual((method, body), ('POST', None))
            data = [{'id': 710, 'customSubjectName': '综合'},
                    {'id': 721, 'customSubjectName': '化学/化工/能源'}]
        elif url == fetch.METAERSP_TYPE_URL:
            self.assertEqual((method, body), ('GET', None))
            data = ['期刊', '专利', '档案']
        else:
            self.assertEqual((url, method), (fetch.METAERSP_GUIDE_URL, 'POST'))
            if body['showMode'] == 'concise':
                data = [{'tagSet': [
                    {'customTagName': '免费数据库', 'portalGuideVoList': self.rows[:2]},
                    {'customTagName': '中文数据库', 'portalGuideVoList': self.rows[2:] + self.rows[:1]},
                ]}]
            else:
                self.assertEqual(body['showMode'], 'detail')
                filters = [(k, body[k]) for k in ('customSubjectIds', 'recordType', 'otherVisitMode',
                                                  'buildStatus') if body[k]]
                self.assertLessEqual(len(filters), 1)
                data = [self.rows[i] for i in self.responses[filters[0]]] if filters else self.rows
        return {'flag': True, 'code': 200, 'data': data}

    def normalize(self, payload, directory):
        raw = directory / 'raw.json'
        write_json(raw, payload)
        return norm.normalize_file(raw, directory / 'catalog.jsonl', directory / 'snapshot.json',
                                   '2026-12-13', norm.DEFAULT_PORTAL_URL, norm.DEFAULT_DETAIL_TEMPLATE,
                                   'zzu-', 'live_portal_snapshot')

    def test_detail_reverse_lookup_and_normalization(self):
        report = {}
        with patch.object(fetch, 'http_request_json', self.respond):
            rows = fetch.fetch_metaersp_live(delay=0, report=report)
        self.assertEqual(self.requests[0][1]['showMode'], 'detail')
        self.assertEqual(len(self.requests), 4 + len(self.responses))
        self.assertEqual(report['record_type_counts']['档案'], 0)
        payload = {'records': rows, 'count': len(rows), 'metaersp': report}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            summary = self.normalize(payload, directory)
            self.assertEqual(summary['skipped'], 0)
            snapshot = read_json(directory / 'snapshot.json')
            self.assertEqual(snapshot['metaersp']['carsi'], 2)
            self.assertEqual(snapshot['metaersp']['descriptions'], 1)
            cat = {r['id']: r for r in read_jsonl(directory / 'catalog.jsonl')}
            cnki = cat['zzu-DB_MOCK_CNKI']
            self.assertEqual(cnki['description'], '全文期刊 A 学位论文')
            self.assertEqual(cnki['metadata']['学科'], '综合;化学/化工/能源')
            self.assertEqual(cnki['metadata']['类型'], '期刊;专利')
            self.assertEqual(cnki['group'], '中文资源')
            self.assertFalse(cnki['access_assessment']['carsi_supported'])
            self.assertNotIn('CARSI', cnki['access_assessment']['off_campus_methods'])
            self.assertNotIn('listLinks', cnki)
            free = cat['zzu-DB_MOCK_SD']
            self.assertNotIn('description', free)
            self.assertEqual(free['metadata']['学科'], '')
            self.assertEqual(free['access_assessment']['off_campus_methods'], ['公网直连', 'CARSI'])
            self.assertEqual(cat['zzu-DB_MOCK_TRIAL']['status'], '试用')
            self.assertEqual(cat['zzu-DB_MOCK_RESSET']['status'], '自建')
            self.assertEqual(cat['zzu-DB_MOCK_RESSET']['metadata']['类型'], '')
            for row in cat.values():
                for field in ('account_login', 'fields', 'export', 'api_permission'):
                    self.assertEqual(row['access_assessment'][field], 'not_tested')
            rows[0]['officialFilters']['carsi'] = True
            with self.assertRaisesRegex(ValueError, 'CARSI'):
                self.normalize(payload, directory)
            self.assertEqual(read_json(directory / 'snapshot.json'), snapshot)

    def test_concise_only(self):
        with patch.object(fetch, 'http_request_json', self.respond):
            rows = fetch.fetch_metaersp_live(show_mode='concise')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(len(rows), len(self.rows))
        self.assertNotIn('officialFilters', rows[0])

    def test_grouped_detail_uses_one_guide_and_deduplicates_filtered_results(self):
        def grouped(url, **kwargs):
            payload = self.respond(url, **kwargs)
            if url == fetch.METAERSP_GUIDE_URL and payload['data']:
                self.assertEqual(kwargs['body']['showMode'], 'detail')
                selected = payload['data']
                payload['data'] = [{'layout': 'center', 'tagSet': [
                    {'customTagName': '中文数据库', 'portalGuideVoList': selected},
                    {'customTagName': '免费数据库', 'portalGuideVoList': selected[:1]},
                ]}]
            return payload

        report = {}
        with patch.object(fetch, 'http_request_json', grouped):
            rows = fetch.fetch_metaersp_live(delay=0, report=report)
        self.assertEqual(report['requests'], 3 + len(self.responses))
        self.assertEqual(report['carsi'], 2)
        self.assertEqual(report['subject_counts']['综合'], 1)
        self.assertEqual(len(rows), len(self.rows))
        self.assertEqual(rows[0]['extraTagNames'], ['免费数据库'])
        self.assertEqual(rows[0]['intro'], self.rows[0]['intro'])

    def test_unknown_filtered_id_stops_the_run(self):
        def unexpected(url, **kwargs):
            payload = self.respond(url, **kwargs)
            if (kwargs['body'] or {}).get('customSubjectIds'):
                payload['data'][0] = {'databaseNum': 'DB_MOCK_CSMAR'}
            return payload

        with patch.object(fetch, 'http_request_json', unexpected):
            with self.assertRaisesRegex(ValueError, '全量目录之外'):
                fetch.fetch_metaersp_live(delay=0)
        self.assertEqual(self.requests[-1][1]['customSubjectIds'], '[710]')

    def test_request_failure_keeps_previous_file(self):
        for failure in (TimeoutError('simulated'), {'flag': False, 'code': 500, 'data': []},
                        {'flag': True, 'code': 200, 'data': [{}]}):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'previous.json'
                write_json(output, {'previous': True})
                with patch.object(sys, 'argv', ['fetch', '--metaersp', '--output', str(output)]), \
                        patch.object(fetch, 'http_request_json', side_effect=[failure]) as mock:
                    with self.assertRaises((ValueError, RuntimeError)):
                        fetch.main()
                    self.assertEqual(mock.call_count, 1)
                    self.assertEqual(read_json(output), {'previous': True})

    def test_intro_and_url_redaction(self):
        for key in ('loginPwd', 'LOGINname', 'passcode', 'accessId', 'code', '%63ode'):
            url = f'https://example.org/path?a=1&amp;{key}=SYNTHETIC'
            self.assertEqual(norm.sanitize_url(url.replace('&amp;', '&')), ('https://example.org/', True))
            text, redacted = norm.clean_public_text(
                f'<a href="{url}">链接</a><script>SYNTHETIC</script><br>{url}<p>密码：SYNTHETIC</p>')
            self.assertTrue(redacted)
            self.assertEqual(text, '链接 https://example.org/')
        self.assertEqual(norm.sanitize_url('/path?code=SYNTHETIC'), (None, True))
        self.assertEqual(norm.sanitize_url('https://example.org/?postcode=1'),
                         ('https://example.org/?postcode=1', False))


if __name__ == '__main__':
    unittest.main()
