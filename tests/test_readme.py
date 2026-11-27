"""Runs every Python code block of README.md as a test file under the plugin."""
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
BLOCKS = re.findall(r"```python\n(.*?)```", README, re.S)

FULLFILE = "dst_test_vectors.json"


def _stand_in(pytester):
    import dst_test_vectors as dtv
    sample = os.path.join(os.path.dirname(dtv.__file__), "data", "sample.json")
    pytester.path.joinpath(FULLFILE).write_text(open(sample, encoding="utf-8").read(), encoding="utf-8")


def test_readme_has_three_examples():
    assert len(BLOCKS) == 3


@pytest.mark.parametrize("i", range(len(BLOCKS)))
def test_readme_block(pytester, i):
    code = BLOCKS[i]
    assert "def test_" in code
    pytester.makepyfile(**{f"test_readme_{i}": code})
    _stand_in(pytester)
    result = pytester.runpytest()
    assert result.ret == 0, result.stdout.str()
    assert "passed" in result.stdout.str()
    if "Europe/London" in code:  # example 3: also with option and ini, as the README shows
        for args in (["--dst-vectors=" + FULLFILE], []):
            if not args:
                ini = re.search(r"```ini\n(.*?)```", README, re.S).group(1)
                pytester.makeini(ini)
            r = pytester.runpytest(*args)
            r.assert_outcomes(passed=8)
            r.stdout.fnmatch_lines([f"dst-vectors: *{FULLFILE}, tzdata 2026f, 36 cases"])


def test_readme_cli_line_matches():
    assert "pytest --dst-vectors=dst_test_vectors.json" in README
    assert "dst_vectors_file = dst_test_vectors.json" in README
