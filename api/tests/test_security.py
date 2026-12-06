import json

from conftest import ORIGIN


def raw_post(client, body: bytes, headers: dict):
    return client.post("/assessments", content=body, headers=headers)


def test_cors_preflight_allowed_origin(client) -> None:
    res = client.options(
        "/assessments",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == ORIGIN


def test_cors_preflight_unknown_origin(client) -> None:
    res = client.options(
        "/assessments",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert res.status_code == 400
    assert "access-control-allow-origin" not in res.headers


def test_allowed_origin_post(client, payload) -> None:
    res = client.post("/assessments", json=payload, headers={"Origin": ORIGIN})
    assert res.status_code == 201
    assert res.headers["access-control-allow-origin"] == ORIGIN


def test_unknown_origin_rejected(client, payload) -> None:
    res = client.post("/assessments", json=payload, headers={"Origin": "https://evil.example"})
    assert res.status_code == 403


def test_null_origin_rejected(client, payload) -> None:
    res = client.post("/assessments", json=payload, headers={"Origin": "null"})
    assert res.status_code == 403


def test_untrusted_host_rejected(client) -> None:
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_wrong_content_type(client, payload) -> None:
    res = raw_post(client, json.dumps(payload).encode(), {"Content-Type": "text/plain"})
    assert res.status_code == 415


def test_missing_content_type(client, payload) -> None:
    res = raw_post(client, json.dumps(payload).encode(), {})
    assert res.status_code == 415


def test_form_content_type(client) -> None:
    res = raw_post(client, b"a=1", {"Content-Type": "application/x-www-form-urlencoded"})
    assert res.status_code == 415


def test_json_with_charset_ok(client, payload) -> None:
    res = raw_post(
        client, json.dumps(payload).encode(), {"Content-Type": "application/json; charset=utf-8"}
    )
    assert res.status_code == 201


def test_body_too_large(client) -> None:
    res = raw_post(client, b"{" + b" " * 20_000 + b"}", {"Content-Type": "application/json"})
    assert res.status_code == 413


def test_lying_content_length(client) -> None:
    # Declares a small body but sends a large one.
    body = b'{"notes": "' + b"x" * 20_000 + b'"}'
    res = raw_post(client, body, {"Content-Type": "application/json", "Content-Length": "10"})
    assert res.status_code == 413


def test_invalid_content_length(client) -> None:
    res = raw_post(client, b"{}", {"Content-Type": "application/json", "Content-Length": "-5"})
    assert res.status_code == 400


def test_smuggling_headers_rejected(client) -> None:
    res = raw_post(
        client,
        b"{}",
        {"Content-Type": "application/json", "Content-Length": "2", "Transfer-Encoding": "chunked"},
    )
    assert res.status_code == 400


def test_malformed_json(client) -> None:
    res = raw_post(client, b"{not json", {"Content-Type": "application/json"})
    assert res.status_code == 422


def test_missing_api_key(anon, payload) -> None:
    res = anon.post("/assessments", json=payload)
    assert res.status_code == 401


def test_missing_api_key_on_get(anon) -> None:
    assert anon.get("/").status_code == 401


def test_wrong_api_key(anon, payload) -> None:
    res = anon.post("/assessments", json=payload, headers={"X-API-Key": "guess"})
    assert res.status_code == 401


def test_key_checked_before_body(anon) -> None:
    # Without a key the body is never parsed or validated.
    res = anon.post("/assessments", content=b"{not json", headers={"Content-Type": "application/json"})
    assert res.status_code == 401


def test_requires_api_key_at_startup(monkeypatch) -> None:
    import importlib

    from app.core import config

    monkeypatch.setenv("API_KEY", "short")
    try:
        importlib.reload(config)
        raised = False
    except RuntimeError:
        raised = True
    finally:
        monkeypatch.undo()
        importlib.reload(config)
    assert raised
