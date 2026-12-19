"""문서 수정안의 승인·정본·오래된 입력 경계를 검사한다."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master.doc_sync import DocSyncError, digest
from master.doc_sync.apply import apply_draft
from master.doc_sync.registry import collect


def approved(doc):
    """대조 패스 승인 기록 — 실제 판정은 test_doc_sync_verify 가 본다 (#1186)."""
    return dict(reviewer='agy', verdict='APPROVE', findings=[], after_sha256=doc['after_sha256'])


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.doc = self.root / 'guide.md'
        self.doc.write_text('old\n', encoding='utf-8')
        (self.root / 'source.py').write_text('VALUE = 1\n', encoding='utf-8')
        self.registry = self.root / 'registry.json'
        self.entries = [dict(id='guide', path='guide.md', role='guide', protected=False,
                             instructions='', evidence=['source.py'])]
        self.save_registry()

    def save_registry(self):
        self.registry.write_text(json.dumps(dict(version=1, documents=self.entries)), encoding='utf-8')

    def artifact(self, after='new\n'):
        plan = collect(self.root, self.registry)
        for doc in plan['documents']:
            doc.update(decision='update', after=after, after_sha256=digest(after),
                       reason='refresh', citations=['source.py:1'], diff='')
            doc['verification'] = approved(doc)
        return plan

    def apply(self, artifact, **kwargs):
        return apply_draft(self.root, self.registry, artifact, **kwargs)

    def test_update_without_verification_rejected_1186(self):
        for change in (lambda d: d.pop('verification'),
                       lambda d: d['verification'].update(verdict='REQUEST_CHANGES(1건)'),
                       lambda d: d['verification'].update(after_sha256=digest('other\n'))):
            draft = self.artifact()
            change(draft['documents'][0])
            with self.assertRaisesRegex(DocSyncError, '근거 대조 승인 없음: guide'):
                self.apply(draft, confirm=True, approved_ids=['guide'])
            self.assertEqual(self.doc.read_text(encoding='utf-8'), 'old\n')

    def test_preview_and_explicit_selection(self):
        draft = self.artifact()
        self.assertEqual(self.apply(draft)['changed'], ['guide'])
        self.assertEqual(self.doc.read_text(), 'old\n')
        self.assertEqual(self.apply(draft, confirm=True)['skipped'], ['guide'])
        self.assertEqual(self.doc.read_text(), 'old\n')
        self.apply(draft, confirm=True, approved_ids=['guide'])
        self.assertEqual(self.doc.read_text(), 'new\n')
        self.assertEqual(self.apply(draft, confirm=True, approved_ids=['guide'])['unchanged'], ['guide'])

    def test_stale_document_and_evidence(self):
        draft = self.artifact()
        self.doc.write_text('someone else\n')
        with self.assertRaises(DocSyncError):
            self.apply(draft, confirm=True, approved_ids=['guide'])
        self.doc.write_text('old\n')
        (self.root / 'source.py').write_text('VALUE = 2\n')
        with self.assertRaises(DocSyncError):
            self.apply(draft)

    def test_registry_and_artifact_tampering(self):
        draft = self.artifact()
        for key, value in [('target', '../outside'), ('protected', True), ('before_sha256', '0')]:
            tampered = copy.deepcopy(draft)
            tampered['documents'][0][key] = value
            with self.assertRaises(DocSyncError):
                self.apply(tampered)
        self.entries[0]['instructions'] = 'changed'
        self.save_registry()
        with self.assertRaises(DocSyncError):
            self.apply(draft)

    def test_symlink_and_mode_preserved(self):
        link = self.root / 'entry.md'
        link.symlink_to('guide.md')
        self.entries[0]['path'] = 'entry.md'
        self.save_registry()
        self.doc.chmod(0o640)
        self.apply(self.artifact(), confirm=True, approved_ids=['guide'])
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_text(), 'new\n')
        self.assertEqual(self.doc.stat().st_mode & 0o777, 0o640)

    def test_protected_requires_distinct_approval(self):
        self.entries[0]['protected'] = True
        self.save_registry()
        draft = self.artifact()
        with self.assertRaises(DocSyncError):
            self.apply(draft, confirm=True, approved_ids=['guide'])
        self.apply(draft, confirm=True, approved_ids=['guide'], allow_protected=True)

    def test_marker_and_new_broken_links(self):
        self.doc.write_text('AX-ENTRY-MARK: test\n[old](missing.md)\n')
        with self.assertRaises(DocSyncError):
            self.apply(self.artifact('removed\n'))
        after = self.doc.read_text() + '[new](new-missing.md)\n'
        with self.assertRaises(DocSyncError):
            self.apply(self.artifact(after))
        after = self.doc.read_text() + '[web](https://example.org) [anchor](#test)\n```md\n[x](example.md)\n```\n'
        self.apply(self.artifact(after), confirm=True, approved_ids=['guide'])
        self.assertEqual(self.doc.read_text(), after)

    def test_all_documents_validated_before_any_write(self):
        (self.root / 'second.md').write_text('old\n')
        self.entries.append(dict(self.entries[0], id='second', path='second.md'))
        self.save_registry()
        draft = self.artifact()
        draft['documents'][1]['after_sha256'] = 'invalid'
        with self.assertRaises(DocSyncError):
            self.apply(draft, confirm=True, approved_ids=['guide', 'second'])
        self.assertEqual(self.doc.read_text(), 'old\n')

    def test_edited_artifact_cannot_remove_content_or_evidence(self):
        for changes in [dict(after=' \n', after_sha256=digest(' \n')),
                        dict(reason='  '), dict(citations=[]),
                        dict(citations=['unknown.py:1']),
                        dict(citations=['source.py:0']),
                        dict(citations=['source.py:2']),
                        dict(citations=['source.py:abc'])]:
            draft = self.artifact()
            draft['documents'][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(DocSyncError):
                self.apply(draft, confirm=True, approved_ids=['guide'])
        self.assertEqual(self.doc.read_text(), 'old\n')

    def test_flags_require_bools_and_surrogate_is_rejected(self):
        for flags in [dict(confirm='yes'), dict(allow_protected=1)]:
            with self.assertRaises(DocSyncError):
                self.apply(self.artifact(), **flags)
        draft = self.artifact()
        draft['documents'][0]['after'] = '\ud800'
        with self.assertRaises(DocSyncError):
            self.apply(draft)


class InventoryApplyTests(ApplyTests):
    """inventory 근거를 실은 수정안의 미리보기·오래된 근거 거부 (#1016)."""

    def setUp(self):
        super().setUp()
        (self.root / 'master').mkdir()
        self.module = self.root / 'master' / 'alpha.py'
        self.module.write_text('"""알파."""\n', encoding='utf-8')
        self.entries = [dict(self.entries[0], inventory=True)]
        self.save_registry()

    def test_inventory_preview_and_stale_inventory_rejected(self):
        draft = self.artifact()
        doc = draft['documents'][0]
        self.assertEqual(doc['evidence'][-1]['path'], 'inventory:master')
        doc['citations'] = ['source.py:1', 'inventory:master:2']
        self.assertEqual(self.apply(draft)['changed'], ['guide'])
        self.assertEqual(self.doc.read_text(), 'old\n')
        self.module.write_text('"""바뀐 알파."""\n', encoding='utf-8')
        with self.assertRaisesRegex(DocSyncError, '오래되거나 변조된 근거'):
            self.apply(draft)

    def test_inventory_citation_line_range_checked(self):
        draft = self.artifact()
        draft['documents'][0]['citations'] = ['inventory:master:999']
        with self.assertRaisesRegex(DocSyncError, '줄번호'):
            self.apply(draft)



REPO = Path(__file__).resolve().parents[1]


class PublicGuideApplyTests(unittest.TestCase):
    """공개 흐름 문서 수정안은 화면 계약을 지켜야 적용된다 (#1088)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'docs/webui/flows').mkdir(parents=True)
        self.flow = self.root / 'docs/webui/flows/gate-flow.md'
        self.flow.write_text((REPO / 'docs/webui/flows/gate-flow.md').read_text(encoding='utf-8'), encoding='utf-8')
        self.guide = self.root / 'docs/webui/onboarding-guide.md'
        self.guide.write_text((REPO / 'docs/webui/onboarding-guide.md').read_text(encoding='utf-8'), encoding='utf-8')
        (self.root / 'source.py').write_text('VALUE = 1\n', encoding='utf-8')
        self.registry = self.root / 'registry.json'
        self.registry.write_text(json.dumps(dict(version=1, documents=[
            dict(id='flow-gate', path='docs/webui/flows/gate-flow.md', role='flow', protected=False,
                 instructions='', evidence=['source.py']),
            dict(id='flow-onboarding', path='docs/webui/onboarding-guide.md', role='guide', protected=False,
                 instructions='', evidence=['source.py'])])), encoding='utf-8')

    def draft(self, ident, after):
        plan = collect(self.root, self.registry, ids=[ident])
        plan['documents'] = [d for d in plan['documents'] if d['id'] == ident]
        for doc in plan['documents']:
            doc.update(decision='update', after=after, after_sha256=digest(after),
                       reason='refresh', citations=['source.py:1'], diff='')
            doc['verification'] = approved(doc)
        return plan

    def assert_rejected(self, ident, path, after, pattern):
        before = path.read_text(encoding='utf-8')
        with self.assertRaisesRegex(DocSyncError, pattern):
            apply_draft(self.root, self.registry, self.draft(ident, after), confirm=True, approved_ids=[ident])
        self.assertEqual(path.read_text(encoding='utf-8'), before, '거절이면 쓰기 0')

    def test_flow_contract_violations_rejected(self):
        text = self.flow.read_text(encoding='utf-8')
        self.assert_rejected('flow-gate', self.flow, text.replace('{{GATE_MAX_ATTEMPTS}}', '3'), 'placeholders')
        renamed = text.replace('| triage | master', '| retry | master').replace('| triage |', '| retry |')
        self.assert_rejected('flow-gate', self.flow, renamed, 'stages')
        self.assert_rejected('flow-gate', self.flow,
                             text.replace('| advance | skeleton | 개선요청 · 라운드 +1 |\n', ''), 'edges')
        self.assert_rejected('flow-gate', self.flow, text.replace('push · 파견', 'push · 파견 10.0.0.7'), '공개 제약')
        self.assert_rejected('flow-gate', self.flow, text.replace('| 키 | 제목 | 설명 |', '| 키 | 이름 | 설명 |', 1),
                             '파서')

    def test_flow_sentence_change_applied(self):
        after = self.flow.read_text(encoding='utf-8').replace('막히면 파견되지 않는다', '막히면 보내지 않는다')
        apply_draft(self.root, self.registry, self.draft('flow-gate', after), confirm=True, approved_ids=['flow-gate'])
        self.assertEqual(self.flow.read_text(encoding='utf-8'), after)

    def test_flow_label_same_text_count_increase_rejected_1305(self):
        """#1305 R727-1 — 원본에 같은 문구 위반이 1건 있어도, 수정안이 같은 문구 위반을 더 만들면 거절한다."""
        from master.doc_sync import apply as A
        with patch('master.webui.flow_guide.parse', side_effect=lambda text: text), \
                patch('master.webui.flow_svg.label_problems',
                      side_effect=lambda text: ['라벨 겹침: x'] * text.count('!')):
            with self.assertRaisesRegex(DocSyncError, '라벨 배치 위반'):
                A._check_flow_labels('docs/webui/flows/gate-flow.md', 'a!', 'a! b!')   # 같은 문구 1 → 2
            A._check_flow_labels('docs/webui/flows/gate-flow.md', 'a!', 'a! b')        # 1 → 1 은 통과(#1187)

    def test_flow_new_label_overflow_rejected_1187(self):
        """#1187 — 라벨이 흐름도 밖으로 나가는 수정안은 거절·쓰기 0."""
        text = self.flow.read_text(encoding='utf-8')
        long = '마감 승인 · 사람 게이트 · ' + '아주 긴 설명 ' * 12
        self.assert_rejected('flow-gate', self.flow,
                             text.replace('| advance | finalize | 마감 승인 · 사람 게이트 |',
                                          f'| advance | finalize | {long} |'), '라벨 배치 위반')

    def test_flow_existing_label_problem_not_blocking_1187(self):
        """#1187 — 원본에 이미 있던 라벨 위반은 막지 않는다: 설명 문장 수정은 적용된다."""
        long = '마감 승인 · 사람 게이트 · ' + '아주 긴 설명 ' * 12
        base = self.flow.read_text(encoding='utf-8').replace(
            '| advance | finalize | 마감 승인 · 사람 게이트 |', f'| advance | finalize | {long} |')
        self.flow.write_text(base, encoding='utf-8')
        after = base.replace('막히면 파견되지 않는다', '막히면 보내지 않는다')
        self.assertNotEqual(after, base)
        apply_draft(self.root, self.registry, self.draft('flow-gate', after), confirm=True, approved_ids=['flow-gate'])
        self.assertEqual(self.flow.read_text(encoding='utf-8'), after)

    def test_onboarding_contract(self):
        text = self.guide.read_text(encoding='utf-8')
        self.assert_rejected('flow-onboarding', self.guide, text.replace('| /gate-flow |', '| /gate-x |'), '파서')
        lines = text.splitlines(keepends=True)
        rows = [i for i, line in enumerate(lines) if line.startswith('| ') and '| /' in line]
        swapped = list(lines)
        swapped[rows[0]], swapped[rows[1]] = lines[rows[1]], lines[rows[0]]
        self.assert_rejected('flow-onboarding', self.guide, ''.join(swapped), 'flow_paths')
        after = text.replace('흐름을 봅니다.', '흐름을 살펴봅니다.', 1)
        apply_draft(self.root, self.registry, self.draft('flow-onboarding', after),
                    confirm=True, approved_ids=['flow-onboarding'])
        self.assertEqual(self.guide.read_text(encoding='utf-8'), after)


class RealRegistryPublicGuideTests(unittest.TestCase):
    """실제 등록부가 공개 흐름 문서 6건을 싣고, 근거가 바뀐 범위에서 plan 이 그 문서를 잡는다 (#1088)."""

    IDS = ['flow-onboarding', 'flow-distributed-work', 'flow-commit', 'flow-wayfinder', 'flow-issue', 'flow-gate']

    def test_registered_and_tracked(self):
        manifest = json.loads((REPO / 'docs/document-registry.json').read_text(encoding='utf-8'))
        entries = {d['id']: d for d in manifest['documents']}
        self.assertTrue(set(self.IDS) <= set(entries))
        flows = sorted(p.relative_to(REPO).as_posix() for p in (REPO / 'docs/webui/flows').glob('*.md'))
        paths = sorted(entries[i]['path'] for i in self.IDS)
        self.assertEqual(paths, sorted(flows + ['docs/webui/onboarding-guide.md']), '흐름 문서 전부가 등록돼 있다')
        for ident in self.IDS:
            self.assertFalse(entries[ident]['protected'])
            self.assertIn('master/webui/flow_guide.py', entries[ident]['evidence'])
        gate = entries['flow-gate']['evidence']
        for source in ('master/webui/gate_flow_page.py', 'master/work/revise.py', 'master/work/pystatic.py',
                       'master/layer2_verify.py', 'master/work/followup.py', 'master/work/skeleton_gate.py'):
            self.assertIn(source, gate)

    def test_since_dry_run_picks_flow_gate(self):
        # #1087 T1(c151650)..T2(37d6f59) 는 gate_flow_page.py 를 만들었다 — flow-gate 가 대상이어야 한다.
        try:
            plan = collect(REPO, REPO / 'docs/document-registry.json', since='c151650', until='37d6f59')
        except DocSyncError as exc:
            self.skipTest(f'이력이 없는 체크아웃: {exc}')
        included = {d['id']: d for d in plan['selection']['included']}
        self.assertIn('flow-gate', included)
        self.assertIn('master/webui/gate_flow_page.py', included['flow-gate']['matched_paths'])
        self.assertNotIn('flow-wayfinder', included)


if __name__ == '__main__':
    unittest.main()
