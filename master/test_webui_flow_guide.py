"""Tests for the public flow guide format and its SVG/HTML rendering."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

# The official integration runner executes this file as a script.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.webui import flow_guide, flow_svg


EXAMPLE = """# 공개 흐름

## 레인

| 키 | 제목 | 설명 |
| --- | --- | --- |
| author | 요청자 | 변경을 올린다 |
| server | 마스터 | 리뷰를 처리한다 |

## 단계

| 키 | 레인 | 유형 | 제목 | 요약 | 입력 | 출력 |
| --- | --- | --- | --- | --- | --- | --- |
| push | author | human | 커밋 | 변경을 보낸다 | 변경 파일 | 커밋 |
| review | server | local | 초고 | {{DRAFT_MODEL}} 사용 | 커밋 | 초고 |

## 연결

| 출발 | 도착 | 설명 |
| --- | --- | --- |
| push | review | Git push |
| review | push | 개선요청 |
"""


class PublicFlowGuideTests(unittest.TestCase):
    def test_resolves_only_named_code_constants(self):
        with patch("master.context_synth.review_runner.DRAFT_MODEL", "public-model"):
            guide = flow_guide.parse(EXAMPLE)
        self.assertEqual(guide.stages[1].summary, "public-model 사용")
        for spelling in ("{{HOME}}", "{{DRAFT_MODEL", "{{DRAFT_MODEL.__class__}}"):
            with self.subTest(spelling=spelling), self.assertRaises(ValueError):
                flow_guide.parse(EXAMPLE.replace("{{DRAFT_MODEL}}", spelling))

    def test_rejects_invalid_structure_and_references(self):
        for before, after in (
            ("## 연결", "## 레인"),
            ("| author | 요청자", "| server | 요청자"),
            ("| push | author | human", "| push | missing | human"),
            ("| push | author | human", "| push | author | other"),
            ("| push | review | Git", "| push | missing | Git"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                flow_guide.parse(EXAMPLE.replace(before, after))

    def test_rejects_private_values_before_rendering(self):
        for value in ("10.42.0.7", "/home/account/file", r"C:\\Users\\account",
                      "Bearer sample-secret", "api_key=sample", "staff@example.internal"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "public flow"):
                flow_guide.parse(EXAMPLE.replace("변경 파일", value))
        with patch("master.context_synth.review_runner.DRAFT_MODEL", "/home/account/model"):
            with self.assertRaisesRegex(ValueError, "public flow"):
                flow_guide.parse(EXAMPLE)

    def test_renders_dialog_fragment_links_details_and_back_edge(self):
        guide = flow_guide.parse(EXAMPLE.replace("변경 파일", "<img src=x onerror=alert(1)>"))
        result = flow_svg.render(guide, "demo")
        self.assertIn('<svg ', result)
        self.assertIn('href="#demo-stage-push"', result)
        self.assertIn('id="demo-stage-push" tabindex="-1"', result)
        self.assertIn('<dt>입력</dt><dd>&lt;img src=x onerror=alert(1)&gt;', result)
        self.assertIn('class="flow-edge loop"', result)
        self.assertIn('<dialog class="flow-dialog" aria-label="단계 상세">', result)
        self.assertIn('method="dialog"><button autofocus>닫기</button>', result)
        self.assertNotIn("flow-inspector", result)
        self.assertNotIn("<img", result)
        self.assertEqual(result.count("<script>"), 1)
        self.assertNotRegex(result, r"<script\b[^>]*\bsrc\s*=")


if __name__ == "__main__":
    unittest.main()
