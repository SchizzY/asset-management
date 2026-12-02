from datetime import date

import pytest

THIS_YEAR = date.today().year


def post(client, body):
    return client.post("/assessments", json=body)


def error_locs(res) -> list[list]:
    return [e["loc"] for e in res.json()["detail"]]


@pytest.mark.parametrize(
    "field, value",
    [
        # wrong types / no coercion
        ("yearOfBirth", "1985"),
        ("yearOfBirth", 1985.0),
        ("yearOfBirth", True),
        ("initialAmount", "25000"),
        ("initialAmount", True),
        ("exclusions", "none"),
        ("notes", 42),
        # out of range
        ("yearOfBirth", THIS_YEAR - 17),
        ("yearOfBirth", THIS_YEAR - 111),
        ("initialAmount", 0),
        ("initialAmount", -1),
        ("initialAmount", 10**13),
        ("initialAmount", 1.005),
        ("monthlyContribution", -0.01),
        # not one of the options
        ("horizon", "forever"),
        ("maxLoss", -15),
        ("portfolioPreference", "D"),
        ("baseCurrency", "usd"),
        ("baseCurrency", "JPY"),
        # exclusions rules
        ("exclusions", []),
        ("exclusions", ["none", "no_crypto"]),
        ("exclusions", ["no_crypto", "no_crypto"]),
        ("exclusions", ["gambling"]),
        # notes
        ("notes", "x" * 1001),
        ("notes", "hi\x00there"),
    ],
)
def test_rejects_bad_field(client, payload, field, value) -> None:
    res = post(client, {**payload, field: value})
    assert res.status_code == 422
    assert any(loc[:2] == ["body", field] for loc in error_locs(res))


@pytest.mark.parametrize("field", ["yearOfBirth", "horizon", "exclusions", "notes"])
def test_rejects_missing_field(client, payload, field) -> None:
    body = {k: v for k, v in payload.items() if k != field}
    assert post(client, body).status_code == 422


def test_rejects_unknown_field(client, payload) -> None:
    res = post(client, {**payload, "isAdmin": True})
    assert res.status_code == 422
    # The unknown key's name is client input, so it isn't echoed back.
    assert ["body", "<unknown field>"] in error_locs(res)
    assert "isAdmin" not in res.text


def test_rejects_snake_case_keys(client, payload) -> None:
    body = {**{k: v for k, v in payload.items() if k != "yearOfBirth"}, "year_of_birth": 1985}
    assert post(client, body).status_code == 422


@pytest.mark.parametrize("body", [b"[]", b'"text"', b"null", b"1"])
def test_rejects_non_object_body(client, body) -> None:
    res = client.post("/assessments", content=body, headers={"Content-Type": "application/json"})
    assert res.status_code == 422


def test_errors_do_not_echo_input(client, payload) -> None:
    secret = "do-not-reflect-<script>"
    res = post(client, {**payload, "horizon": secret})
    assert res.status_code == 422
    assert secret not in res.text


@pytest.mark.parametrize(
    "overrides",
    [
        {"monthlyContribution": 0},
        {"exclusions": ["none"]},
        {"exclusions": ["sharia_only", "no_crypto", "esg_preference"]},
        {"notes": "Saving for a house deposit.\nMaybe in 2030."},
        {"notes": "   "},
        {"yearOfBirth": THIS_YEAR - 18},
        {"initialAmount": 0.01},
    ],
)
def test_accepts_valid_edges(client, payload, overrides) -> None:
    assert post(client, {**payload, **overrides}).status_code == 201
