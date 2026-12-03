import pytest

from pemon import report


@pytest.fixture(scope="session")
def sources(tmp_path_factory):
    return tmp_path_factory.mktemp("sources")


@pytest.fixture(scope="session")
def result(sources):
    """The whole pipeline, run once on freshly generated sources in a temporary folder."""
    return report.run(draw=False, sources=sources)
