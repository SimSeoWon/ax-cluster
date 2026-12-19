"""Regression checks for isolated incremental Python health screening."""

import ast
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import health_experiment, health_static


def _compare(experiment, texts):
    blobs = {path: sha256(source.encode()).hexdigest() for path, source in texts.items()}
    operating = {path for path in texts if path.endswith(".py") and "/test_" not in path}
    current = health_static.score(texts, operating, operating=operating)
    expected = {
        path: [signal for signal in signals if signal["signal"] in {"S3", "S4"}]
        for path, signals in current.items()
    }
    result = experiment.compare(texts, blobs, operating, {})
    return result, expected


class IncrementalHealthTests(unittest.TestCase):
    """Verify baseline parity across revisions and isolate the proposed notices."""

    def test_unchanged_facts_and_path_changes_preserve_baseline_signals(self):
        """Re-resolve relative imports and discard facts for deleted paths."""
        experiment = health_experiment.Experiment()
        initial = {
            "pkg/source.py": "from . import helper\ndef configured(): pass\n",
            "pkg/helper.py": "def load():\n    from . import source\n",
            "pkg/test_source.py": "from pkg.source import configured\n",
            "config/run.toml": 'callback = "configured"\n',
            "pkg/invalid.py": "def ???",
        }
        result, expected = _compare(experiment, initial)
        self.assertEqual(result["global"], expected)
        self.assertEqual(result["unexamined"], ["pkg/invalid.py"])
        result, expected = _compare(experiment, initial)
        self.assertEqual(result["global"], expected)
        self.assertEqual(result["parsed_operating"], 0)

        changed = {
            "new/source.py": initial["pkg/source.py"],
            "new/helper.py": "from . import source\n",
            "new/__init__.py": "",
            "pkg/test_source.py": initial["pkg/test_source.py"],
            "config/run.toml": 'callback = "other"\n',
        }
        result, expected = _compare(experiment, changed)
        self.assertEqual(result["global"], expected)
        self.assertEqual(result["parsed_operating"], 2)
        self.assertNotIn("pkg/source.py", result["global"])
        self.assertIn("최상위 import 순환", repr(result["global"]["new/source.py"]))

    def test_reference_and_external_protocol_exceptions(self):
        """Keep test refs, external bases, and dynamic method exemptions distinct."""
        experiment = health_experiment.Experiment()
        texts = {
            "pkg/source.py": (
                "from ext import Interface\n"
                "class Adapter(Interface):\n    def external(self): pass\n"
                "class Parser:\n    def _run(self): pass\n"
                "    def parse(self, name): return getattr(self, '_' + name)()\n"
                "def only_test(): pass\n"
                "Adapter()\nParser().parse('run')\n"
            ),
            "pkg/test_source.py": "from pkg.source import only_test\n",
        }
        result, expected = _compare(experiment, texts)
        self.assertEqual(result["global"], expected)
        self.assertFalse(any(s["signal"] == "S3" for s in result["global"]["pkg/source.py"]))
        texts["ext.py"] = "class Interface: pass\n"
        result, expected = _compare(experiment, texts)
        self.assertEqual(result["global"], expected)
        self.assertIn("Adapter.external", repr(result["global"]["pkg/source.py"]))

    def test_cascade_distinguishes_flat_module_and_fragmented_class(self):
        """Avoid promoting size alone while retaining disconnected class groups."""
        texts = {
            "flat.py": "\n".join(f"v{index} = {index}" for index in range(200)),
            "mixed.py": "class Mixed:\n" + "\n".join(
                f"    def f{index}(self):\n        self.state{index % 3} = {index}\n"
                for index in range(80)
            ) + "\nMixed()\n",
        }
        result, _ = _compare(health_experiment.Experiment(), texts)
        self.assertIn("flat.py", result["candidates"])
        self.assertNotIn("flat.py", result["structure"])
        self.assertEqual(result["structure"]["mixed.py"][0]["components"], 3)
        self.assertIn("mixed.py", result["notices"])

    def test_long_function_counts_logical_lines_only(self):
        """Ignore text and nested definitions when sizing a long function."""
        limit = health_experiment.LOGICAL_FUNCTION_LINES
        padded = (
            "def padded():\n"
            '    """Doc.\n' + "    text\n" * 40 + '    """\n'
            + "    # note\n" * 20 + "\n" * 10
            + "    def helper():\n" + "        x = 1\n" * 60
            + "".join(f"    y{index} = {index}\n" for index in range(limit - 1))
        )
        dense = "def dense():\n" + "".join(
            f"    y{index} = {index}\n" for index in range(limit + 40)
        )
        padded_findings = health_experiment._tier_two(ast.parse(padded), padded)
        dense_findings = health_experiment._tier_two(ast.parse(dense), dense)
        self.assertNotIn("padded", [f.get("function") for f in padded_findings])
        self.assertEqual(dense_findings[0]["function"], "dense")
        self.assertEqual(dense_findings[0]["logical"], limit + 41)

    def test_logical_lines_ignore_form_feed_split_1303(self):
        """R837-1·R838-1 — \\x0c 같은 문자를 줄 경계로 보지 않아 AST 줄 번호와 맞는다."""
        limit = health_experiment.LOGICAL_FUNCTION_LINES
        body = "".join(f"    y{index} = {index}\n" for index in range(limit + 40))

        def logical(mark):
            source = "def odd():\n    s = 1  # a" + mark + "\n" + body
            return [(f["function"], f["logical"]) for f in health_experiment._tier_two(ast.parse(source), source)]
        self.assertEqual(logical("\x0c"), logical(""))
        self.assertEqual(logical("\u2028"), [("odd", limit + 42)])

    def test_growth_warning_respects_new_file_grace(self):
        """Require a history span before using repeated net additions as a warning."""
        day = health_experiment.DAY
        source = "value = 1\n" * 101
        recent = [(20 * day - offset * day, 50, 0) for offset in range(4)]
        mature = [(20 * day - offset * 5 * day, 50, 0) for offset in range(4)]
        self.assertEqual(health_experiment._tier_one(source, recent), (False, False))
        self.assertEqual(health_experiment._tier_one(source, mature), (True, True))


if __name__ == "__main__":
    unittest.main()
