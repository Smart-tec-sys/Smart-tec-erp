"""Run local tests while refusing any database other than in-memory SQLite."""
from pathlib import Path
import sys
from unittest.mock import patch

from sqlalchemy.engine import Engine
import pytest

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / 'tests')]
connect = Engine.connect


def memory_only(engine, *args, **kwargs):
    if engine.dialect.name != 'sqlite' or engine.url.database not in {None, '', ':memory:'}:
        raise AssertionError('Tests may only connect to in-memory SQLite')
    return connect(engine, *args, **kwargs)


with patch.object(Engine, 'connect', memory_only):
    raise SystemExit(pytest.main(['-q', '-p', 'no:cacheprovider', *sys.argv[1:]]))
