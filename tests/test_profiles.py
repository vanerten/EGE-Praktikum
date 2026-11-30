import pytest

from scripts.test_profiles import populate
from test_scoring import setup


def test_profiles_reject_real_students(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    with app.db() as connection:
        before = connection.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        with pytest.raises(ValueError):
            populate(connection, tmp_path, {'students': 1, 'attempts': 1, 'tasks_per_pool': 2})
        assert connection.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == before
