from test_app import client  # noqa: F401  (shared fixture)


async def test_history_session_without_cloud_url_keeps_local_history(client, monkeypatch):
    monkeypatch.delenv('BIOEZ_CLOUD_HISTORY_URL', raising=False)
    response = await client.post('/history/session', json={'subject': '11111111-1111-4111-8111-111111111111', 'token': 'x'})
    assert response.status_code == 200 and response.json() == {'ok': True}
    assert (await client.get('/conversations')).json() == []
    assert (await client.post('/history/session', json={})).json() == {'ok': True}
