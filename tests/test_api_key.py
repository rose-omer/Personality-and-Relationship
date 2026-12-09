"""Sunucuda anahtar yokken ziyaretçinin kendi Gemini anahtarıyla analiz."""

import pytest

import app as app_module
from ai import FakeAnalyzer
from app import API_KEY_SESSION, create_app
from tests.conftest import TEST_CONFIG

KEY = "AIza" + "x" * 35


class KeyRecordingAnalyzer(FakeAnalyzer):
    keys: list[str] = []

    def __init__(self, api_key=None, model=None):
        KeyRecordingAnalyzer.keys.append(api_key)


@pytest.fixture
def keyless_app(store, monkeypatch):
    KeyRecordingAnalyzer.keys = []
    monkeypatch.setattr(app_module, "GeminiAnalyzer", KeyRecordingAnalyzer)
    return create_app(dict(TEST_CONFIG), store=store)


@pytest.fixture
def keyless(keyless_app):
    return keyless_app.test_client()


def test_server_without_key_has_no_analyzer(keyless_app):
    assert keyless_app.extensions["analyzer"] is None


def test_single_test_asks_for_key_first(keyless):
    response = keyless.get("/test/single")
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/anahtar?sonra=/test/single")


def test_key_page_explains_where_to_get_key(keyless):
    body = keyless.get("/anahtar").get_data(as_text=True)
    assert "https://aistudio.google.com/api-keys" in body
    assert "sunucuya ya da veritabanına yazılmaz" in body


def test_saving_key_redirects_to_safe_target(keyless):
    response = keyless.post("/anahtar", data={"gemini_key": KEY, "sonra": "/test/single"})
    assert response.status_code == 303
    assert response.headers["Location"] == "/test/single"
    assert keyless.get("/test/single").status_code == 200


def test_open_redirect_is_blocked(keyless):
    response = keyless.post("/anahtar", data={"gemini_key": KEY, "sonra": "//evil.example"})
    assert response.headers["Location"] == "/"


def test_new_dotted_key_format_is_accepted(keyless):
    new_key = "AQ." + "Ab" * 30
    response = keyless.post("/anahtar", data={"gemini_key": new_key})
    assert response.status_code == 303
    with keyless.session_transaction() as sess:
        assert sess[API_KEY_SESSION] == new_key


def test_invalid_key_is_rejected_and_not_stored(keyless):
    response = keyless.post("/anahtar", data={"gemini_key": "kisa anahtar"})
    assert response.status_code == 400
    with keyless.session_transaction() as sess:
        assert API_KEY_SESSION not in sess


def test_single_uses_visitor_key(keyless, answers):
    keyless.post("/anahtar", data={"gemini_key": KEY})
    response = keyless.post("/test/single", data={**answers, "onay": "1"})
    assert response.status_code == 303
    assert KeyRecordingAnalyzer.keys[-1] == KEY


def test_single_without_key_keeps_answers_and_asks_for_key(keyless, answers):
    response = keyless.post("/test/single", data={**answers, "onay": "1"})
    body = response.get_data(as_text=True)
    assert response.status_code == 503
    assert 'name="gemini_key"' in body
    assert "aistudio.google.com/api-keys" in body
    # Anahtarla tekrar dene: aynı form, soru yeniden cevaplanmaz.
    retry = keyless.post("/test/single", data={**answers, "onay": "1", "gemini_key": KEY})
    assert retry.status_code == 303


def test_couple_without_key_fails_softly_then_retries_with_key(keyless, answers, store):
    keyless.post("/test/couple", data={"name1": "Ada", "name2": "Can", "onay": "1"})
    session_id = next(iter(store._couples))
    for user in ("user1", "user2"):
        keyless.post(f"/test/couple/{session_id}/{user}", data={**answers, "onay": "1"})
    page = keyless.get(f"/analyze/couple?session_id={session_id}")
    assert page.status_code == 503
    assert 'name="gemini_key"' in page.get_data(as_text=True)

    keyless.post("/analyze/couple/retry", data={"session_id": session_id, "gemini_key": KEY})
    assert store.get_couple(session_id).status == "hazir"
    assert KeyRecordingAnalyzer.keys[-1] == KEY


def test_key_can_be_deleted(keyless):
    keyless.post("/anahtar", data={"gemini_key": KEY})
    keyless.post("/anahtar/sil")
    with keyless.session_transaction() as sess:
        assert API_KEY_SESSION not in sess
