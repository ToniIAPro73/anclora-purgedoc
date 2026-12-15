"""
Regression: the purge must be as wide as the post-purge verifier.

The verifier (fail-closed) searches the WHOLE document, normalised (accents, case, whitespace), for
every approved value. The purge used to be page-scoped and literal, so a value detected on one page
but repeated on another page, accented differently, split across lines, or laid out with extra
spacing survived the purge and made the verification fail ("Residual sensitive token detected...").

All fixtures here are synthetic (REAL_DOCUMENTS_IN_TESTS=false).
"""
import fitz  # PyMuPDF

from backend.models import MatchItem, hash_text
from backend.services.redaction import redaction_engine
from backend.services.verification import verification_engine


def _match(raw: str, page: int, entity_type: str = "OTHER_SENSITIVE") -> MatchItem:
    return MatchItem(
        document_id="xpage",
        entity_type=entity_type,
        source=["ner"],
        confidence=0.82,
        original_text_hash=hash_text(raw),
        text_preview=raw[:15],
        raw_text=raw,
        page=page,
        bbox=None,
        status="accepted",
        profile_id="legal",
        profile_version="1.0.0",
    )


def _purge_and_verify(tmp_path, build_pdf, matches):
    src = tmp_path / "src.pdf"
    out = tmp_path / "out.pdf"
    doc = fitz.open()
    build_pdf(doc)
    doc.save(str(src))
    doc.close()
    redaction_engine.purge_pdf(str(src), str(out), matches, is_scanned=False)
    passed, failures, _ = verification_engine.verify_pdf(str(out), matches, is_scanned=False)
    text = "\n".join(p.get_text() for p in fitz.open(str(out)))
    return passed, failures, text


def test_value_detected_on_one_page_is_purged_on_every_page(tmp_path):
    def build(doc):
        p1 = doc.new_page()
        p1.insert_text((50, 100), "Contacto: Gonzalez Mendizabal Hnos en la oficina", fontsize=11)
        p2 = doc.new_page()
        p2.insert_text((50, 100), "Segunda pagina menciona Gonzalez Mendizabal Hnos otra vez", fontsize=11)
        p3 = doc.new_page()
        p3.insert_text((50, 100), "Tercera pagina sin datos sensibles", fontsize=11)

    # Detected on page 1 only (NER is context dependent), repeated on page 2.
    passed, failures, text = _purge_and_verify(tmp_path, build, [_match("Gonzalez Mendizabal Hnos", page=1)])
    assert passed, failures
    assert "Mendizabal" not in text
    assert "Tercera pagina sin datos sensibles" in text  # untouched content is preserved


def test_accent_case_and_line_break_variants_are_purged(tmp_path):
    def build(doc):
        p1 = doc.new_page()
        p1.insert_text((50, 100), "Juzgado de la Administración de", fontsize=11)
        p1.insert_text((50, 118), "Justicia de Palma", fontsize=11)
        p2 = doc.new_page()
        p2.insert_text((50, 100), "ADMINISTRACION DE JUSTICIA", fontsize=11)  # upper case, no accent

    # Detected as a multi-line, accented phrase (as spaCy returns it), page 1 only.
    passed, failures, text = _purge_and_verify(
        tmp_path, build, [_match("Administración de \nJusticia", page=1, entity_type="ADDRESS")]
    )
    assert passed, failures
    assert "ADMINISTRAC" not in text.upper() and "JUSTICIA" not in text.upper()
    assert "Juzgado de la" in text and "de Palma" in text  # neighbouring words are preserved


def test_case_number_laid_out_with_spacing_and_leading_zeros_is_purged(tmp_path):
    def build(doc):
        p1 = doc.new_page()
        p1.insert_text((50, 100), "Procedimiento 942/2026, y a la vista", fontsize=11)
        # Form header lays the same number out as separate cells: "0000942 / 2026"
        p1.insert_text((50, 140), "Ref:", fontsize=11)
        p1.insert_text((90, 140), "0000942", fontsize=11)
        p1.insert_text((140, 140), "/", fontsize=11)
        p1.insert_text((150, 140), "2026", fontsize=11)

    passed, failures, text = _purge_and_verify(tmp_path, build, [_match("942/2026", page=1, entity_type="CASE_ID")])
    assert passed, failures
    assert "942" not in text
    assert "Ref:" in text and "y a la vista" in text


def test_verifier_still_fails_closed_when_purge_is_skipped(tmp_path):
    """The verifier stays strict: an unpurged copy of the same document must NOT verify."""
    src = tmp_path / "unpurged.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((50, 100), "Gonzalez Mendizabal Hnos", fontsize=11)
    doc.save(str(src))
    doc.close()
    passed, failures, _ = verification_engine.verify_pdf(
        str(src), [_match("Gonzalez Mendizabal Hnos", page=1)], is_scanned=False
    )
    assert passed is False and failures
