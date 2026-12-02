"""The API logs what happened, but never secrets or submitted answers."""

import logging

from conftest import API_KEY


def test_stored_assessment_is_logged(client, payload, caplog) -> None:
    caplog.set_level(logging.INFO, logger="asset-management")
    res = client.post("/assessments", json=payload)
    assert res.status_code == 201
    assert f"stored assessment id={res.json()['id']}" in caplog.text


def test_rejection_logs_reason_not_key(anon, payload, caplog) -> None:
    caplog.set_level(logging.INFO, logger="asset-management")
    wrong = "wrong-key-" + "y" * 32
    res = anon.post("/assessments", json=payload, headers={"X-API-Key": wrong})
    assert res.status_code == 401
    assert "rejected POST /assessments -> 401" in caplog.text
    assert wrong not in caplog.text and API_KEY not in caplog.text


def test_validation_failure_logs_fields_not_values(client, payload, caplog) -> None:
    caplog.set_level(logging.INFO, logger="asset-management")
    payload["notes"] = "secret-ish personal note"
    payload["yearOfBirth"] = 1800
    res = client.post("/assessments", json=payload)
    assert res.status_code == 422
    assert "422 invalid fields: yearOfBirth" in caplog.text
    assert "secret-ish" not in caplog.text and "1800" not in caplog.text


def test_unknown_keys_are_not_logged_or_echoed(client, payload, caplog) -> None:
    # A client-chosen key could forge log lines or reflect content back.
    caplog.set_level(logging.INFO, logger="asset-management")
    forged = "x\n12:00:00 INFO    asset-management.assessments  stored assessment id=FORGED"
    payload[forged] = 1
    res = client.post("/assessments", json=payload)
    assert res.status_code == 422
    assert "FORGED" not in caplog.text and "\n12:00:00" not in caplog.text
    assert "422 invalid fields: <unknown field>" in caplog.text
    assert "FORGED" not in res.text
    assert res.json()["detail"][0]["loc"] == ["body", "<unknown field>"]


def test_known_field_and_list_index_locations_are_kept(client, payload) -> None:
    payload["exclusions"] = ["no_crypto", "not-an-option"]
    res = client.post("/assessments", json=payload)
    assert res.status_code == 422
    assert ["body", "exclusions", 1] in [e["loc"] for e in res.json()["detail"]]
