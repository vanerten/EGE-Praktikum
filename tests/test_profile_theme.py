from fastapi.testclient import TestClient

from test_scoring import setup


def test_theme_belongs_to_authenticated_user(tmp_path, monkeypatch):
    app, teacher, student, headers = setup(tmp_path, monkeypatch)
    endpoint = '/api/me/theme'
    account = student.get('/api/me').json()
    data = {'user_id': account['id'], 'theme': 'light'}
    assert TestClient(app.app).put(endpoint, json=data, headers=headers).status_code == 401
    assert student.put(endpoint, json=data).status_code == 403
    assert teacher.put(endpoint, json=data, headers=headers).status_code == 409
    assert student.put(endpoint, json=data | {'theme': 'blue'}, headers=headers).status_code == 400
    assert student.get('/api/me').json()['theme'] == 'dark'
    assert student.put(endpoint, json=data, headers=headers).json() == {'theme': 'light'}
    assert teacher.get('/api/me').json()['theme'] == 'dark'
    other = TestClient(app.app)
    other.post('/api/login', json={'last_name': 'Иванова', 'access_code': account['access_code']})
    assert other.get('/api/me').json()['theme'] == 'light'
    assert other.put(endpoint, json=data | {'theme': 'dark'}, headers=headers).is_success
    assert student.get('/api/me').json()['theme'] == 'dark'
