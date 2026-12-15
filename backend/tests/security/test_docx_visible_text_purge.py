"""
DOCX purge / verifier regression (synthetic documents only; REAL_DOCUMENTS_IN_TESTS=false).

Word stores one sentence as many runs, so a value is often split ("Gonza" + "lez Mendizabal").
The raw-XML verifier could not see such values and the literal purge could not remove them, so a
DOCX could be reported as verified while still leaking. The purge and the verifier now share one
visible-text model (backend/services/ooxml_text.py).
"""
import io
import re
import unicodedata
import zipfile

import docx
import pytest
from docx.shared import Inches
from lxml import etree

from backend.models import MatchItem, hash_text
from backend.services import ooxml_text
from backend.services.redaction import redaction_engine
from backend.services.verification import verification_engine

W = ooxml_text.W_NS


def _match(raw, entity_type="OTHER_SENSITIVE"):
    return MatchItem(
        document_id="docx-visible",
        entity_type=entity_type,
        source=["ner"],
        confidence=0.82,
        original_text_hash=hash_text(raw),
        text_preview=raw[:10],
        raw_text=raw,
        page=1,
        status="accepted",
        profile_id="legal",
        profile_version="1.0.0",
    )


def _textbox_paragraph(*run_texts):
    runs = "".join(f"<w:r><w:t>{t}</w:t></w:r>" for t in run_texts)
    return etree.fromstring(
        f'<w:p xmlns:w="{W}"><w:r><w:pict><w:txbxContent><w:p>{runs}</w:p></w:txbxContent></w:pict></w:r></w:p>'
    )


def _leaks(path, keys):
    """Ground truth, independent of the code under test: paragraph visible text per XML part."""
    found = set()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith(".xml"):
                continue
            try:
                root = etree.fromstring(z.read(name))
            except etree.XMLSyntaxError:
                continue
            for para in root.iter(f"{{{W}}}p"):
                text = "".join(t.text or "" for t in para.iter(f"{{{W}}}t", f"{{{W}}}delText"))
                flat = unicodedata.normalize("NFD", text.lower())
                flat = re.sub(r"[̀-ͯ\s]+", "", flat)
                for key in keys:
                    if key in flat:
                        found.add((name, key))
    return found


def _split_run_document(path):
    """A document whose sensitive value is split across runs in places a literal replace never reaches."""
    d = docx.Document()
    p = d.add_paragraph("Cliente: ")
    p.add_run("Gonzalez").bold = True
    p.add_run(" Mendizabal")
    section = d.sections[0]
    section.different_first_page_header_footer = True
    first = section.first_page_header.paragraphs[0]
    first.add_run("Remitente: Gonza").bold = True
    first.add_run("lez Mendizabal")
    outer = d.add_table(rows=1, cols=1)
    outer.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = "Anidado: Gonza"
    nested = outer.cell(0, 0).tables[0].cell(0, 0).paragraphs[0]
    nested.add_run("lez Mendizabal")
    section.header.add_table(rows=1, cols=1, width=Inches(3)).cell(0, 0).text = "Tabla cabecera: Gonzalez Mendizabal"
    d.element.body.insert(0, _textbox_paragraph("Caja: Gonza", "lez Mendizabal"))
    d.save(path)


def test_verifier_flags_value_split_across_runs_in_an_unpurged_docx(tmp_path):
    """The old raw-XML verifier reported this document as clean."""
    src = tmp_path / "leaky.docx"
    _split_run_document(src)

    passed, failures, details = verification_engine.verify_docx(str(src), [_match("Gonzalez Mendizabal")])

    assert passed is False
    assert any("visible text" in f for f in failures), failures
    assert details["visible_text_parts_checked"] >= 1


def test_purge_removes_split_run_values_everywhere_and_verification_passes(tmp_path):
    src, out = tmp_path / "in.docx", tmp_path / "out.docx"
    _split_run_document(src)
    matches = [_match("Gonzalez Mendizabal")]

    redaction_engine.purge_docx(str(src), str(out), matches)

    assert _leaks(str(out), ["gonzalezmendizabal"]) == set()
    passed, failures, _ = verification_engine.verify_docx(str(out), matches)
    assert passed, failures


def test_accent_case_and_spacing_variants_are_purged(tmp_path):
    src, out = tmp_path / "in.docx", tmp_path / "out.docx"
    d = docx.Document()
    d.add_paragraph("Sede: ADMINISTRACIÓN DE JUSTICIA de Palma")
    d.add_paragraph("Ref:  942 / 2026")
    d.add_paragraph("Texto neutro que debe conservarse.")
    d.save(str(src))
    matches = [_match("Administración de Justicia", "ADDRESS"), _match("942/2026", "CASE_ID")]

    redaction_engine.purge_docx(str(src), str(out), matches)

    assert _leaks(str(out), ["administraciondejusticia", "942/2026"]) == set()
    passed, failures, _ = verification_engine.verify_docx(str(out), matches)
    assert passed, failures
    text = "\n".join(p.text for p in docx.Document(str(out)).paragraphs)
    assert "Texto neutro que debe conservarse." in text and "de Palma" in text


def test_purge_keeps_run_formatting_and_inline_images(tmp_path):
    from PIL import Image

    png = tmp_path / "pixel.png"
    Image.new("RGB", (8, 8), "white").save(png)
    src, out = tmp_path / "in.docx", tmp_path / "out.docx"
    d = docx.Document()
    p = d.add_paragraph()
    p.add_run("Importante ").bold = True
    p.add_run("Gonzalez Mendizabal").italic = True
    p.add_run(" firma").bold = True
    p.add_run().add_picture(str(png), width=Inches(0.5))
    d.save(str(src))

    redaction_engine.purge_docx(str(src), str(out), [_match("Gonzalez Mendizabal")])

    result = docx.Document(str(out)).paragraphs[0]
    assert [(r.text, r.bold, r.italic) for r in result.runs if r.text] == [
        ("Importante ", True, None),
        ("[REDIGIDO]", None, True),
        (" firma", True, None),
    ]
    assert len(result._p.findall(f".//{{{W}}}drawing")) == 1  # the inline image survives


def test_tracked_change_deleted_text_is_purged(tmp_path):
    src, out = tmp_path / "in.docx", tmp_path / "out.docx"
    d = docx.Document()
    d.add_paragraph("Parrafo base")
    d.element.body.insert(
        0,
        etree.fromstring(
            f'<w:p xmlns:w="{W}"><w:del w:id="1" w:author="x"><w:r><w:delText>Gonzalez Mendizabal</w:delText></w:r></w:del></w:p>'
        ),
    )
    d.save(str(src))
    matches = [_match("Gonzalez Mendizabal")]

    redaction_engine.purge_docx(str(src), str(out), matches)

    assert _leaks(str(out), ["gonzalezmendizabal"]) == set()
    assert verification_engine.verify_docx(str(out), matches)[0] is True


def test_xml_parser_for_uploads_does_not_expand_external_entities():
    xml = (
        b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY e SYSTEM "file:///etc/hostname">]>'
        b'<w:p xmlns:w="' + W.encode() + b'"><w:r><w:t>&e;</w:t></w:r></w:p>'
    )
    root = etree.fromstring(xml, ooxml_text.safe_xml_parser())
    with open("/etc/hostname", encoding="utf-8") as fh:
        hostname = fh.read().strip()
    assert hostname not in ooxml_text.raw_visible_text(root)


def test_verifier_still_passes_a_clean_document(tmp_path):
    src = tmp_path / "clean.docx"
    d = docx.Document()
    d.add_paragraph("Documento sin datos sensibles.")
    d.save(str(src))
    passed, failures, _ = verification_engine.verify_docx(str(src), [_match("Gonzalez Mendizabal")])
    assert passed, failures


@pytest.mark.parametrize("fixture_ext", [".docx"])
def test_zip_output_is_a_valid_docx_package(tmp_path, fixture_ext):
    src, out = tmp_path / ("in" + fixture_ext), tmp_path / ("out" + fixture_ext)
    _split_run_document(src)
    redaction_engine.purge_docx(str(src), str(out), [_match("Gonzalez Mendizabal")])
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        assert "word/document.xml" in z.namelist()
    docx.Document(str(out))  # reopens cleanly with python-docx
