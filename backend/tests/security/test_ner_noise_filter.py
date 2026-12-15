"""
NER noise filter: generic legal vocabulary / public institutions / lone verbs must not become
sensitive candidates, while real names, organisations and places must still be detected.
Deterministic: spaCy Docs are built by hand (no model output involved). Synthetic data only.
"""
import pytest
from spacy.tokens import Doc, Span
from spacy.vocab import Vocab

from backend.services import detection as detection_module
from backend.services.detection import detection_engine


def _ent(words, label, pos=None):
    doc = Doc(Vocab(), words=words, pos=pos or ["PROPN"] * len(words))
    return Span(doc, 0, len(words), label=label)


@pytest.mark.parametrize("text", ["Teléfono", "TELEFONO", "teléfono", "DIAS", "Judicial", "ADMINISTRACION",
                                   "Seguridad Social", "SEGURIDAD", "SEPE", "Ministerio Fiscal", "Notifíquese"])
def test_generic_terms_are_dropped_regardless_of_accent_and_case(text):
    ent = _ent(text.split(), "LOC")
    assert detection_engine._is_ner_noise(ent, "ADDRESS") is True


def test_stoplist_matches_whole_entity_only():
    assert detection_engine._is_ner_noise(_ent(["Seguridad", "Social", "Madrid"], "ORG"), "ORG") is False
    assert detection_engine._is_ner_noise(_ent(["Banco", "Santander"], "ORG"), "ORG") is False


def test_lone_lowercase_token_is_dropped():
    assert detection_engine._is_ner_noise(_ent(["podrá"], "PER", pos=["AUX"]), "PERSON") is True


def test_lone_verb_is_dropped_for_place_or_org_but_never_for_person():
    assert detection_engine._is_ner_noise(_ent(["Examinada"], "LOC", pos=["VERB"]), "ADDRESS") is True
    assert detection_engine._is_ner_noise(_ent(["Añade"], "ORG", pos=["VERB"]), "OTHER_SENSITIVE") is True
    # A surname mis-tagged as a verb must still reach the reviewer: missing a name is worse than noise.
    assert detection_engine._is_ner_noise(_ent(["Mata"], "PER", pos=["VERB"]), "PERSON") is False


@pytest.mark.parametrize("words,label,canonical", [
    (["Antonio", "Ballesteros", "Alonso"], "PER", "PERSON"),
    (["Joan", "Sala", "Roca"], "PER", "PERSON"),
    (["Sala"], "PER", "PERSON"),            # also a surname: deliberately NOT in the stoplist
    (["Miquel"], "ORG", "OTHER_SENSITIVE"),  # a given name: deliberately NOT in the stoplist
    (["Inca"], "LOC", "ADDRESS"),
    (["Palma"], "LOC", "ADDRESS"),
])
def test_real_entities_are_kept(words, label, canonical):
    assert detection_engine._is_ner_noise(_ent(words, label), canonical) is False


def test_missing_stoplist_fails_open_towards_recall(tmp_path, monkeypatch):
    saved = set(detection_engine.ner_stoplist)
    try:
        monkeypatch.setattr(detection_module, "NER_STOPLIST_FILE", tmp_path / "does_not_exist.yaml")
        detection_engine.ner_stoplist = set()
        detection_engine._load_ner_stoplist()
        assert detection_engine.ner_stoplist == set()
        assert detection_engine._is_ner_noise(_ent(["Judicial"], "LOC"), "ADDRESS") is False
    finally:
        detection_engine.ner_stoplist = saved


def test_shipped_stoplist_is_loaded_and_normalised():
    assert "telefono" in detection_engine.ner_stoplist          # accent-stripped, lower-cased
    assert "administracion de justicia" in detection_engine.ner_stoplist
    assert "sala" not in detection_engine.ner_stoplist           # surname guard
    assert "miquel" not in detection_engine.ner_stoplist         # given-name guard


def test_judicial_nig_is_detected_by_the_legal_profile():
    text = "Equipo/usuario: SSS. NIG: 07040 44 4 2026 0005424 y NIG 0704044420260005424."
    pages = [{"page_num": 1, "text": text, "rects": [], "width": 595.0, "height": 842.0}]
    matches = detection_engine.analyze_document_content("doc-nig", "legal", pages)
    nig = [m for m in matches if m.rule_id == "nig"]
    assert {m.raw_text for m in nig} == {"07040 44 4 2026 0005424", "0704044420260005424"}
    assert all(m.entity_type == "CASE_ID" for m in nig)
