"""The token check (auth.current_user). No database: test tokens are signed with a
locally generated Ed25519 key and the keys are served from a fake JWKS."""

import base64
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import auth
from conftest import API_KEY, ISSUER
from app.main import app

KID = "test-key-1"
USER = "GfhdzRodbrwHq3c8XkTb2uPZy0aLmN4s"


def _jwk(private: Ed25519PrivateKey, kid: str) -> dict:
    raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    return {"kty": "OKP", "crv": "Ed25519", "x": x, "alg": "EdDSA", "kid": kid}


SIGNING_KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()


def token(
    *,
    key: Ed25519PrivateKey = SIGNING_KEY,
    kid: str | None = KID,
    sub: object = USER,
    iss: str = ISSUER,
    aud: str = "asset-management-api",
    exp_in: int = 900,
    drop: tuple[str, ...] = (),
) -> str:
    now = int(time.time())
    claims = {"sub": sub, "iss": iss, "aud": aud, "iat": now, "exp": now + exp_in}
    for name in drop:
        claims.pop(name)
    headers = {"kid": kid} if kid else {}
    return jwt.encode(claims, key, algorithm="EdDSA", headers=headers)


def _unsigned(alg: str, signature: bytes = b"") -> str:
    """A token whose header names `alg`, built by hand (PyJWT won't sign these)."""
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    now = int(time.time())
    header = enc(json.dumps({"alg": alg, "typ": "JWT", "kid": KID}).encode())
    body = enc(json.dumps({"sub": USER, "iss": ISSUER, "aud": "asset-management-api",
                           "iat": now, "exp": now + 900}).encode())
    return f"{header}.{body}.{enc(signature)}"


@pytest.fixture(autouse=True)
def fake_jwks(monkeypatch) -> list[int]:
    """Serve the test key as Better Auth's JWKS; count fetches."""
    fetches: list[int] = []
    client = jwt.PyJWKClient("http://jwks.invalid/api/auth/jwks", cache_keys=True)

    def fetch_data():
        fetches.append(1)
        data = {"keys": [_jwk(SIGNING_KEY, KID)]}
        if client.jwk_set_cache is not None:
            client.jwk_set_cache.put(data)
        return data

    monkeypatch.setattr(client, "fetch_data", fetch_data)
    monkeypatch.setattr(auth, "jwks", client)
    return fetches


# A bare app with one route behind current_user, to test the dependency alone.
probe = FastAPI()


@probe.get("/who")
async def who(user: str = Depends(auth.current_user)) -> dict:
    return {"user": user}


def call(header: str | None) -> TestClient:
    client = TestClient(probe)
    return client.get("/who", headers={"Authorization": header} if header is not None else {})


def test_a_valid_token_gets_through() -> None:
    res = call(f"Bearer {token()}")
    assert res.status_code == 200 and res.json() == {"user": USER}


def test_keys_are_fetched_once_and_cached(fake_jwks) -> None:
    for _ in range(3):
        assert call(f"Bearer {token()}").status_code == 200
    assert len(fake_jwks) == 1


@pytest.mark.parametrize(
    "header",
    [
        None,  # missing
        "",
        "Bearer",
        "Bearer ",
        "Basic dXNlcjpwYXNz",
        "not-a-token",
        "Bearer not.a.token",
    ],
)
def test_a_missing_or_malformed_token_is_401(header) -> None:
    res = call(header)
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "bad",
    [
        {"exp_in": -60},  # expired (past the 10 s leeway)
        {"iss": "https://evil.example"},  # wrong issuer
        {"aud": "someone-else"},  # wrong audience
        {"key": OTHER_KEY},  # bad signature: same kid, different key
        {"drop": ("exp",)},  # no expiry
        {"drop": ("sub",)},  # no user
        {"sub": ""},  # empty user
        {"sub": "a'; DROP TABLE assessments; --"},  # not an id
        {"sub": 12345},  # not a string
    ],
)
def test_a_bad_token_is_401(bad) -> None:
    assert call(f"Bearer {token(**bad)}").status_code == 401


def test_an_unknown_key_id_is_401_after_one_refetch(fake_jwks) -> None:
    assert call(f"Bearer {token(kid='rotated-away')}").status_code == 401
    assert len(fake_jwks) == 2  # first fetch, then one refresh looking for the new key


def test_no_key_id_is_401() -> None:
    assert call(f"Bearer {token(kid=None)}").status_code == 401


def test_alg_none_is_401() -> None:
    assert call(f"Bearer {_unsigned('none')}").status_code == 401


def test_hs256_signed_with_the_public_key_is_401() -> None:
    """The classic confusion attack: HMAC with the public key as the secret."""
    import hashlib
    import hmac

    public = _jwk(SIGNING_KEY, KID)["x"].encode()
    unsigned = _unsigned("HS256")
    head, body, _ = unsigned.split(".")
    sig = hmac.new(public, f"{head}.{body}".encode(), hashlib.sha256).digest()
    forged = f"{head}.{body}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"
    assert call(f"Bearer {forged}").status_code == 401


def test_unreachable_keys_are_503_not_401(monkeypatch) -> None:
    client = jwt.PyJWKClient("http://127.0.0.1:1/api/auth/jwks", timeout=1)
    monkeypatch.setattr(auth, "jwks", client)
    res = call(f"Bearer {token()}")
    assert res.status_code == 503


def test_the_token_is_never_logged(caplog) -> None:
    bad = token(aud="someone-else")
    call(f"Bearer {bad}")
    assert bad not in caplog.text
    assert "token rejected (InvalidAudienceError)" in caplog.text


def test_the_api_key_is_still_required() -> None:
    """A valid token without the X-API-Key is refused by the existing guard."""
    anon = TestClient(app, base_url="http://localhost")
    res = anon.get("/assessments/00000000-0000-0000-0000-000000000000",
                   headers={"Authorization": f"Bearer {token()}"})
    assert res.status_code == 401
    assert res.json() == {"detail": "Missing or invalid API key."}
    keyed = TestClient(app, base_url="http://localhost", headers={"X-API-Key": API_KEY})
    assert keyed.get("/").status_code == 200  # the key alone still opens unscoped routes
