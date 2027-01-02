"""Opening documents must not read keys or send text anywhere."""
import keyring
import pytest
from PyQt6.QtTest import QTest

from core.ai_handler import AIHandler
from core.pdf_indexer import PDFIndexer, keyword_passages
from core.security_manager import SecurityManager


@pytest.fixture
def ai(qapp, monkeypatch):
    """Handler whose network and key access is recorded instead of performed."""
    h = AIHandler()
    h.keys, h.sent, h.indexed = [], [], []
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(lambda p: h.keys.append(p) or "test"))
    for p in ("openai", "anthropic", "gemini", "kimi"):
        monkeypatch.setattr(h, f"_call_{p}", lambda q, s, k, st, p=p: h.sent.append((p, s)) or "yanıt")
    monkeypatch.setattr(h, "_call_local", lambda q, s, st: h.sent.append(("local", s)) or "yanıt")

    def index(texts, provider):
        h.indexed.append(provider)
        return False
    monkeypatch.setattr(h.indexer, "index_texts", index)
    return h


def test_open_merge_save_and_close_touch_no_key_and_index_nothing(window, pdfs, monkeypatch):
    calls = []
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(lambda p: calls.append(p)))
    monkeypatch.setattr(PDFIndexer, "index_texts", lambda *a: calls.append("index"))
    assert window._open_file(pdfs[0])
    window._merge_files([pdfs[1]])
    window.toggle_ai_assistant()
    window.save_pdf()
    QTest.qWait(100)
    window.close_pdf()
    assert calls == []


def test_question_uses_the_current_document(window, pdfs):
    assert window._open_file(pdfs[0])
    assert window.ai_handler.document_key is None
    dock = window.ai_assistant_content
    dock.chat_input.setText("Ne yazıyor?")
    dock.on_send_clicked()
    first = window.ai_handler.document_key
    assert "A0" in window.ai_handler._page_texts[0]
    window._merge_files([pdfs[1]])
    dock.chat_input.setText("Peki şimdi?")
    dock.on_send_clicked()
    assert window.ai_handler.document_key != first and len(window.ai_handler._page_texts) == 5
    window.close_pdf()
    assert window.ai_handler.document_key is None and window.ai_handler._page_texts == []


@pytest.mark.parametrize("provider,indexed", [("openai", ["openai"]), ("gemini", ["gemini"]),
                                              ("anthropic", []), ("local", [])])
def test_text_only_goes_to_the_selected_provider(ai, provider, indexed):
    ai.current_provider = provider
    ai.generate_response("bütçe nedir", emit=False, document=("k", ["Bütçesi 8.000 TL", "başka"]))
    assert ai.indexed == indexed
    assert [p for p, _ in ai.sent] == [provider] and "8.000 TL" in ai.sent[0][1]
    assert set(ai.keys) <= {provider}


@pytest.mark.parametrize("failure", [RuntimeError("model yok"), None])
def test_local_model_never_falls_back_to_the_cloud(ai, monkeypatch, failure):
    def local(*a):
        if failure:
            raise failure
    monkeypatch.setattr(ai, "_call_local", local)
    ai.current_provider = "local"
    with pytest.raises(RuntimeError):
        ai.generate_response("gizli", emit=False, document=("k", ["gizli metin"]))
    assert ai.sent == [] and ai.keys == [] and ai.indexed == []


def test_cloud_provider_still_falls_back(ai, monkeypatch):
    def broken(*a):
        raise RuntimeError("401")
    monkeypatch.setattr(ai, "_call_openai", broken)
    ai.current_provider = "openai"
    assert ai.generate_response("soru", emit=False) == "yanıt"
    assert [p for p, _ in ai.sent] == ["anthropic"]


@pytest.fixture
def dialog_env(qapp, monkeypatch, tmp_path):
    """Settings dialog on a temporary settings file and an in-memory key store."""
    from PyQt6 import QtCore
    from PyQt6.QtWidgets import QMessageBox
    ini = QtCore.QSettings(str(tmp_path / "ai.ini"), QtCore.QSettings.Format.IniFormat)
    monkeypatch.setattr(QtCore, "QSettings", lambda *a: ini)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    store = {"openai": "k1", "gemini": "k2"}
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(store.get))
    monkeypatch.setattr(SecurityManager, "set_api_key", staticmethod(lambda p, k: store.update({p: k}) or True))
    monkeypatch.setattr(SecurityManager, "delete_api_key", staticmethod(lambda p: store.pop(p, None) is not None))
    return ini, store


def test_local_model_can_be_selected_in_settings(dialog_env):
    from gui.ai_settings_dialog import AISettingsDialog
    ini, store = dialog_env
    d = AISettingsDialog()
    assert d.provider.currentData() == "openai"
    d.provider.setCurrentIndex(d.provider.findData("local"))
    d.gemini_key.clear()
    d.save_settings()
    h = AIHandler()
    h.settings = ini
    h.reload_provider()
    assert h.current_provider == "local"
    assert store == {"openai": "k1"}
    assert AISettingsDialog().provider.currentData() == "local"


def test_denied_keychain_does_not_erase_keys_on_save(dialog_env, monkeypatch):
    from gui.ai_settings_dialog import AISettingsDialog
    _, store = dialog_env
    monkeypatch.setattr(SecurityManager, "get_api_key", staticmethod(lambda p: None))
    AISettingsDialog().save_settings()
    assert store == {"openai": "k1", "gemini": "k2"}


@pytest.mark.parametrize("length,note", [(100, False), (20000, True)])
def test_long_text_is_shortened_for_the_local_model(qapp, monkeypatch, length, note):
    class Llm:
        def tokenize(self, b, add_bos):
            return list(b)

        def detokenize(self, t):
            return bytes(t)

        def __call__(self, p, max_tokens, **k):
            assert len(p) + max_tokens <= 4096
            return {"choices": [{"text": "özet"}]}
    h = AIHandler()
    monkeypatch.setattr(h.local_manager, "get_model_path", lambda n: "m")
    h._local_llm, h._current_local_model_path = Llm(), "m"
    assert ("baş kısmı" in h._call_local("a" * length, "sistem", False)) is note


def test_keyword_passages():
    pages = [f"sayfa {i} dolgu metni" for i in range(20)] + ["BURSLARIN aylık tutarı"]
    assert "[Sayfa 21]" in keyword_passages(pages, "Bursun aylığı? burslar", count=2)[-1]
    assert keyword_passages(["", "  "], "x") == []


def test_key_is_read_once_per_session(monkeypatch):
    reads = []
    monkeypatch.setattr(SecurityManager, "_cache", {})
    monkeypatch.setattr(keyring, "get_password", lambda s, p: reads.append(p) or "k1")
    monkeypatch.setattr(keyring, "set_password", lambda *a: None)
    monkeypatch.setattr(keyring, "delete_password", lambda *a: None)
    assert SecurityManager.get_api_key("openai") == SecurityManager.get_api_key("openai") == "k1"
    assert reads == ["openai"]
    SecurityManager.set_api_key("openai", "k2")
    assert SecurityManager.get_api_key("openai") == "k2"
    SecurityManager.delete_api_key("openai")
    SecurityManager.get_api_key("openai")
    assert reads == ["openai", "openai"]
