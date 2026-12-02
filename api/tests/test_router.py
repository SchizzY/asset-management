def test_hello(client) -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert res.json() == {"message": "Hello, world"}


def test_create_assessment(client, payload, fake_session) -> None:
    res = client.post("/assessments", json=payload)
    assert res.status_code == 201
    body = res.json()
    assert body["message"] == "assessments"
    [record] = fake_session.added
    assert body["id"] == str(record.id)
    assert fake_session.committed
    assert record.input_version == 1
    assert record.inputs == payload  # stored exactly as accepted, camelCase keys


def test_invalid_payload_is_not_stored(client, payload, fake_session) -> None:
    res = client.post("/assessments", json={**payload, "horizon": "forever"})
    assert res.status_code == 422
    assert fake_session.added == []
