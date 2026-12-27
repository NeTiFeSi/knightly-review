import pytest
from knightly.cache import SqliteCache


@pytest.fixture
def cache(tmp_path):
    c = SqliteCache(tmp_path / "cache.sqlite")
    yield c
    c.close()
