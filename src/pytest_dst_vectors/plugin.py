"""pytest plugin: `dst_case` parametrization, `dst_check` fixture, `--dst-vectors` option.

Adds no data of its own and never uses the network; all cases come from dst_test_vectors.
"""
import os

import dst_test_vectors as dtv
import pytest

_FILTERS = ("kind", "zone", "tag", "year")
_PATH_KEY = pytest.StashKey[object]()


def pytest_addoption(parser):
    group = parser.getgroup("dst-vectors", "DST test vectors")
    group.addoption("--dst-vectors", dest="dst_vectors", default=None, metavar="PATH",
                    help="vectors JSON file in the dst-test-vectors format "
                         "(default: the sample bundled with dst-test-vectors)")
    parser.addini("dst_vectors_file", "vectors JSON file (same as --dst-vectors; "
                  "relative paths are taken from the rootdir)")


def _resolve_path(config):
    """Absolute path of the vectors file, or None for the bundled sample."""
    cli = config.getoption("dst_vectors")
    if cli:
        return os.path.abspath(cli)
    ini = config.getini("dst_vectors_file")
    if ini:
        return os.path.normpath(os.path.join(str(config.rootpath), ini))
    return None


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "dst_vectors(kind=None, zone=None, tag=None, year=None): parametrize the test's "
        "`dst_case` argument over the matching DST test vectors")
    path = _resolve_path(config)
    try:
        meta, loaded = dtv.load(path)
    except (OSError, ValueError, KeyError) as e:
        raise pytest.UsageError(f"dst-vectors: cannot read vectors file {path!r}: {e!r}") from e
    config.stash[_PATH_KEY] = path


def _path(config):
    return config.stash[_PATH_KEY]


def pytest_report_header(config):
    path = _path(config)
    meta, loaded = dtv.load(path)
    return (f"dst-vectors: {path or 'bundled sample'}, tzdata {meta.get('tzdata_version')}, "
            f"{len(loaded)} cases")


def _filters(metafunc):
    marker = metafunc.definition.get_closest_marker("dst_vectors")
    if marker is None:
        return {}
    if marker.args:
        pytest.fail(f"{metafunc.definition.nodeid}: dst_vectors takes keyword arguments only "
                    f"({', '.join(_FILTERS)}), got positional {marker.args!r}", pytrace=False)
    unknown = sorted(set(marker.kwargs) - set(_FILTERS))
    if unknown:
        pytest.fail(f"{metafunc.definition.nodeid}: unknown dst_vectors argument(s) "
                    f"{', '.join(unknown)}; allowed: {', '.join(_FILTERS)}", pytrace=False)
    return {k: v for k, v in marker.kwargs.items() if v is not None}


def pytest_generate_tests(metafunc):
    if "dst_case" not in metafunc.fixturenames:
        return
    filters = _filters(metafunc)
    where = metafunc.definition.nodeid
    try:
        selected = dtv.cases(path=_path(metafunc.config), **filters)
    except ValueError as e:
        pytest.fail(f"{where}: bad dst_vectors filter {filters!r}: {e}", pytrace=False)
    if not selected:
        pytest.fail(f"{where}: dst_vectors filters {filters!r} match 0 cases in "
                    f"{_path(metafunc.config) or 'the bundled sample'}", pytrace=False)
    metafunc.parametrize("dst_case", selected, ids=[c.id for c in selected])


@pytest.fixture
def dst_check(request):
    """dst_test_vectors.check bound to the active vectors file:
    dst_check(func, policy="compatible", **filters) -> list of mismatches."""
    path = _path(request.config)

    def bound(func, policy="compatible", **filters):
        return dtv.check(func, policy, path=path, **filters)

    return bound
