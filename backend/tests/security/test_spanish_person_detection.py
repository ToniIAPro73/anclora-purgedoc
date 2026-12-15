"""
Regression: es_core_news_* tags people as `PER` (en_core_web_* uses `PERSON`). The profiles list
`PERSON`, so Spanish person names were never detected and survived a "verified" purge.
Synthetic text only (REAL_DOCUMENTS_IN_TESTS=false).
"""
import pytest

from backend.services.detection import detection_engine


@pytest.mark.skipif("es" not in detection_engine.nlp_models, reason="es_core_news_sm not installed")
@pytest.mark.parametrize("profile_id", ["legal", "rrhh", "soporte"])
def test_spanish_person_names_are_detected_as_person(profile_id):
    text = "El demandante D. Antonio Ballesteros Alonso presentó la demanda en el Juzgado de Palma."
    pages = [{"page_num": 1, "text": text, "rects": [], "width": 595.0, "height": 842.0}]

    matches = detection_engine.analyze_document_content("doc-per", profile_id, pages)

    persons = [m for m in matches if m.entity_type == "PERSON"]
    assert any("Ballesteros" in m.raw_text for m in persons), [(m.entity_type, m.raw_text) for m in matches]
