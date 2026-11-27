import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import dst_test_vectors as dtv
import pytest

SAMPLE_JSON = os.path.join(os.path.dirname(dtv.__file__), "data", "sample.json")

TEST_SRC = """
import pytest

@pytest.mark.dst_vectors({args})
def test_it(dst_case):
    assert dst_case.zone
"""

FILTER_SETS = [
    {"kind": "gap"},
    {"kind": "overlap"},
    {"kind": "normal"},
    {"zone": "Europe/London"},
    {"zone": ["America/New_York", "Pacific/Chatham"]},
    {"tag": "midnight"},
    {"tag": "delta_30min", "kind": "gap"},
    {"year": 2026, "kind": "overlap"},
    {"zone": "America/Havana", "kind": "normal", "tag": "dst"},
]


def _args(filters):
    return ", ".join(f"{k}={v!r}" for k, v in filters.items())


def _write_small_file(path):
    data = json.load(open(SAMPLE_JSON, encoding="utf-8"))
    picked = []
    for kind_flag in ("gap", "overlap", "normal"):
        for raw in data["cases"]:
            c = dtv.Case(raw)
            if c.kind == kind_flag and c.zone == "America/New_York":
                picked.append(raw)
                break
    data["cases"] = picked
    data["tzdata_version"] = "test-9"
    path.write_text(json.dumps(data), encoding="utf-8")
    return picked


@pytest.mark.parametrize("filters", FILTER_SETS, ids=lambda f: _args(f))
def test_marker_count_matches_cases(pytester, filters):
    pytester.makepyfile(TEST_SRC.format(args=_args(filters)))
    result = pytester.runpytest()
    expected = len(dtv.cases(**filters))
    assert expected > 0
    result.assert_outcomes(passed=expected)


def test_no_marker_gets_all_cases(pytester):
    pytester.makepyfile("def test_it(dst_case):\n    assert dst_case.kind in ('gap', 'overlap', 'normal')\n")
    pytester.runpytest().assert_outcomes(passed=len(dtv.cases()))


def test_ids_are_case_ids(pytester):
    pytester.makepyfile(TEST_SRC.format(args='kind="overlap", zone="America/New_York"'))
    result = pytester.runpytest("--collect-only", "-q")
    want = [f"test_ids_are_case_ids.py::test_it[{c.id}]" for c in dtv.cases(kind="overlap", zone="America/New_York")]
    assert want and result.outlines[: len(want)] == want


def test_dst_case_is_case_object(pytester):
    pytester.makepyfile(
        "import dst_test_vectors as dtv\n"
        "def test_it(dst_case):\n    assert isinstance(dst_case, dtv.Case)\n")
    pytester.runpytest().assert_outcomes(passed=len(dtv.cases()))


def test_marker_registered(pytester):
    result = pytester.runpytest("--markers")
    result.stdout.fnmatch_lines(["@pytest.mark.dst_vectors(kind=None, zone=None, tag=None, year=None):*"])
    pytester.makepyfile(TEST_SRC.format(args='kind="gap"'))
    pytester.runpytest("--strict-markers").assert_outcomes(passed=len(dtv.cases(kind="gap")))


def test_header_default(pytester):
    result = pytester.runpytest("--collect-only")
    result.stdout.fnmatch_lines([f"dst-vectors: bundled sample, tzdata {dtv.TZDATA_VERSION}, 36 cases"])


def test_option_file(pytester):
    f = pytester.path / "small.json"
    picked = _write_small_file(f)
    pytester.makepyfile("def test_it(dst_case):\n    assert dst_case.zone == 'America/New_York'\n")
    result = pytester.runpytest(f"--dst-vectors={f}")
    result.assert_outcomes(passed=3)
    result.stdout.fnmatch_lines([f"dst-vectors: {f}, tzdata test-9, 3 cases"])
    assert len(picked) == 3


def test_option_relative_path_and_marker_filters(pytester):
    _write_small_file(pytester.path / "small.json")
    pytester.makepyfile(TEST_SRC.format(args='kind="gap"'))
    pytester.runpytest("--dst-vectors=small.json").assert_outcomes(passed=1)


def test_ini_option(pytester):
    _write_small_file(pytester.path / "small.json")
    pytester.makeini("[pytest]\ndst_vectors_file = small.json\n")
    pytester.makepyfile("def test_it(dst_case):\n    pass\n")
    result = pytester.runpytest()
    result.assert_outcomes(passed=3)
    result.stdout.fnmatch_lines(["dst-vectors: *small.json, tzdata test-9, 3 cases"])


def test_cli_beats_ini(pytester):
    _write_small_file(pytester.path / "small.json")
    pytester.makeini("[pytest]\ndst_vectors_file = small.json\n")
    pytester.makepyfile("def test_it(dst_case):\n    pass\n")
    pytester.runpytest(f"--dst-vectors={SAMPLE_JSON}").assert_outcomes(passed=36)


def test_missing_file_is_usage_error(pytester):
    result = pytester.runpytest("--dst-vectors=nope.json")
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*cannot read vectors file*nope.json*"])


def test_dst_check_uses_active_file(pytester):
    _write_small_file(pytester.path / "small.json")
    pytester.makepyfile(
        "import dst_test_vectors as dtv\n"
        "def test_it(dst_check):\n"
        "    seen = []\n"
        "    def f(zone, local):\n"
        "        seen.append(zone)\n"
        "        return dtv.to_utc(local, zone)\n"
        "    assert dst_check(f) == []\n"
        "    assert len(seen) == 3\n"
        "    assert dst_check(lambda z, l: dtv.to_utc(l, z), kind='gap') == []\n")
    pytester.runpytest("--dst-vectors=small.json").assert_outcomes(passed=1)


def test_dst_check_reports_mismatch(pytester):
    pytester.makepyfile(
        "from datetime import datetime, timezone\n"
        "def test_it(dst_check):\n"
        "    bad = dst_check(lambda z, l: datetime(2000, 1, 1, tzinfo=timezone.utc), kind='gap')\n"
        "    assert len(bad) == 10\n")
    pytester.runpytest().assert_outcomes(passed=1)


def test_zero_match_fails_collection(pytester):
    pytester.makepyfile(TEST_SRC.format(args='zone="Mars/Olympus", kind="gap"'))
    result = pytester.runpytest()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*dst_vectors filters*Mars/Olympus*match 0 cases*"])


def test_zero_match_names_file(pytester):
    f = pytester.path / "small.json"
    _write_small_file(f)
    pytester.makepyfile(TEST_SRC.format(args='year=2031'))
    result = pytester.runpytest(f"--dst-vectors={f}")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*'year': 2031*match 0 cases in*small.json*"])


def test_bad_kind(pytester):
    pytester.makepyfile(TEST_SRC.format(args='kind="spring"'))
    result = pytester.runpytest()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*bad dst_vectors filter*spring*kind must be one of*"])


def test_unknown_marker_argument(pytester):
    pytester.makepyfile(TEST_SRC.format(args='colour="red"'))
    result = pytester.runpytest()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*unknown dst_vectors argument*colour*"])


def test_positional_marker_argument(pytester):
    pytester.makepyfile(TEST_SRC.format(args='"gap"'))
    result = pytester.runpytest()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*keyword arguments only*"])


def test_tests_without_dst_case_untouched(pytester):
    pytester.makepyfile(
        "import pytest\n"
        "@pytest.mark.dst_vectors(kind='gap')\n"
        "def test_plain():\n    pass\n")
    pytester.runpytest().assert_outcomes(passed=1)


# ---- independent checks of the bundled sample ---------------------------------------------

SAMPLE_ZONES = ["America/New_York", "Europe/London", "America/Havana", "Australia/Lord_Howe",
                "Pacific/Chatham"]


def _tzdata_versions():
    """Versions of the tz databases in use: (zoneinfo's, zdump's)."""
    import zoneinfo
    zi = None
    for d in zoneinfo.TZPATH:
        p = os.path.join(d, "tzdata.zi")
        if os.path.exists(p):
            zi = open(p).readline().split()[-1]
            break
    if zi is None:
        try:
            from importlib.metadata import version
            y, n = version("tzdata").split(".")[:2]
            zi = y + chr(ord("a") + int(n) - 1)
        except Exception:  # noqa: BLE001
            zi = None
    sysp = "/usr/share/zoneinfo/tzdata.zi"
    sys_v = open(sysp).readline().split()[-1] if os.path.exists(sysp) else None
    return zi, sys_v


def _agree_or_skip(db_version, fn):
    """Run fn; an AssertionError fails the test, unless the tz database in use is not the version
    the vectors were built from (then a difference is expected, so skip)."""
    try:
        fn()
    except AssertionError:
        if db_version != dtv.TZDATA_VERSION:
            pytest.skip(f"tz database is {db_version}, vectors are {dtv.TZDATA_VERSION}: may differ")
        raise


def test_zoneinfo_fold_semantics_agree_with_every_case():
    """Python zoneinfo (PEP 495 fold) vs every bundled gap/overlap case. Independent of dtv.check."""
    zi_v, _ = _tzdata_versions()

    def run():
        n = 0
        for c in dtv.cases():
            if c.kind == "normal":
                continue
            z = ZoneInfo(c.zone)
            f0 = c.local.replace(tzinfo=z, fold=0).astimezone(timezone.utc)
            f1 = c.local.replace(tzinfo=z, fold=1).astimezone(timezone.utc)
            if c.kind == "overlap":
                assert (f0, f1) == (c.earlier, c.later), c.id
            else:  # gap: fold=0 -> offset before (later instant), fold=1 -> offset after (earlier)
                assert (f0, f1) == (c.later, c.earlier), c.id
            assert c.compatible == f0, c.id
            n += 1
        assert n == len(dtv.cases(kind="gap")) + len(dtv.cases(kind="overlap")) == 18

    _agree_or_skip(zi_v, run)


def _zdump(zone):
    out = subprocess.run(["zdump", "-v", "-c", "2026,2027", zone], capture_output=True, text=True,
                         check=True).stdout
    rows = []
    for line in out.splitlines():
        m = re.match(r"\S+\s+\w+ (\w+) +(\d+) (\d+):(\d+):(\d+) (\d{4}) UT = .* isdst=\d gmtoff=(-?\d+)$", line)
        if m:
            mon, day, hh, mm, ss, yr, off = m.groups()
            t = datetime.strptime(f"{yr} {mon} {day} {hh}:{mm}:{ss}", "%Y %b %d %H:%M:%S").replace(tzinfo=timezone.utc)
            rows.append((t, int(off)))
    # some zdump builds also print far-future sentinel lines (years like 2147485547): skipped by \d{4}
    return rows


def _zdump_transitions(zone):
    """[(instant, offset_before_s, offset_after_s)] where the UTC offset changes, 2026."""
    rows = _zdump(zone)
    out = []
    for (t0, o0), (t1, o1) in zip(rows, rows[1:]):
        if (t1 - t0).total_seconds() == 1 and o0 != o1:
            out.append((t1, o0, o1))
    return out


@pytest.mark.skipif(shutil.which("zdump") is None, reason="zdump not installed")
@pytest.mark.parametrize("zone", SAMPLE_ZONES)
def test_zdump_agrees_with_gap_and_overlap_cases(zone):
    """Transition instants and offsets from `zdump -v` vs the bundled cases, in 2026."""
    _, sys_v = _tzdata_versions()
    from datetime import timedelta

    def run():
        trans = {t: (b, a) for t, b, a in _zdump_transitions(zone)}
        zone_cases = [c for c in dtv.cases(zone=zone) if c.kind in ("gap", "overlap")]
        assert zone_cases
        # every transition named by a case is a transition zdump reports
        assert {c.transition_utc for c in zone_cases} <= set(trans)
        for c in zone_cases:
            before, after = (timedelta(seconds=s) for s in trans[c.transition_utc])
            naive_utc = c.local.replace(tzinfo=timezone.utc)
            if c.kind == "gap":
                assert after > before, c.id
                assert naive_utc - before == c.compatible == c.later, c.id
                assert naive_utc - after == c.earlier, c.id
            else:
                assert before > after, c.id
                assert naive_utc - before == c.earlier, c.id
                assert naive_utc - after == c.later, c.id

    _agree_or_skip(sys_v, run)
