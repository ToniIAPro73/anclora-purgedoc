import os
import shutil
import unicodedata
import zipfile
import logging
from typing import List, Dict, Any, Optional, Set, Tuple
import fitz # PyMuPDF
import docx
from lxml import etree
from PIL import Image, ImageDraw
import io
from backend.models import MatchItem
from backend.services.normalization import generate_adversarial_variants, normalize_text
from backend.services import ooxml_text

logger = logging.getLogger(__name__)

class RedactionEngine:
    def __init__(self):
        pass

    # Minimum lengths mirror VerificationEngine.verify_pdf: tokens shorter than 4 chars are never
    # searched, and the whitespace-insensitive ("compact") comparison only applies from 6 chars.
    _MIN_NEEDLE_LEN = 4
    _MIN_COMPACT_NEEDLE_LEN = 6

    @staticmethod
    def _normalize_char(c: str) -> str:
        """Per-character equivalent of normalization.normalize_text (NFKC, strip accents, lowercase)."""
        return ooxml_text.normalize_char(c)

    def _build_needles(self, approved_matches: List[MatchItem]) -> Tuple[Set[str], Set[str]]:
        """
        Builds the normalized search needles for every approved value, in the same two forms the
        post-purge verifier uses: single-spaced normalized text, and whitespace-free compact text.
        """
        spaced: Set[str] = set()
        compact: Set[str] = set()
        for match in approved_matches:
            raw = match.raw_text.strip()
            if not raw:
                continue
            for variant in {raw} | generate_adversarial_variants(raw):
                if len(variant) < self._MIN_NEEDLE_LEN:
                    continue
                norm = normalize_text(variant)
                if len(norm) >= self._MIN_NEEDLE_LEN:
                    spaced.add(norm)
                comp = "".join(norm.split())
                if len(comp) >= self._MIN_COMPACT_NEEDLE_LEN:
                    compact.add(comp)
        return spaced, compact

    def _page_char_streams(self, page: "fitz.Page"):
        """
        Returns (spaced_stream, spaced_refs, compact_stream, compact_refs) for a page. Every character
        of each stream carries a (line_id, bbox) reference back to its source glyph (None for the
        synthetic separators), so a hit in normalized text can be mapped to physical coordinates.
        """
        sp_chars: List[str] = []
        sp_refs: List[Optional[Tuple[int, Any]]] = []
        cp_chars: List[str] = []
        cp_refs: List[Tuple[int, Any]] = []
        line_id = 0

        def add_separator():
            if sp_chars and sp_chars[-1] != " ":
                sp_chars.append(" ")
                sp_refs.append(None)

        for block in page.get_text("rawdict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_id += 1
                for span in line.get("spans", []):
                    for ch in span.get("chars", []):
                        for nc in self._normalize_char(ch["c"]):
                            if nc.isspace():
                                add_separator()
                            else:
                                ref = (line_id, ch["bbox"])
                                sp_chars.append(nc)
                                sp_refs.append(ref)
                                cp_chars.append(nc)
                                cp_refs.append(ref)
                add_separator()
        return "".join(sp_chars), sp_refs, "".join(cp_chars), cp_refs

    @staticmethod
    def _rects_for_hit(refs: List[Optional[Tuple[int, Any]]]) -> List["fitz.Rect"]:
        """Union of the glyph boxes of one hit, one rectangle per text line."""
        per_line: Dict[int, "fitz.Rect"] = {}
        for ref in refs:
            if ref is None:
                continue
            line_id, bbox = ref
            if line_id in per_line:
                per_line[line_id] |= fitz.Rect(bbox)
            else:
                per_line[line_id] = fitz.Rect(bbox)
        rects = []
        for r in per_line.values():
            # Trim slightly so neighbouring glyphs/lines whose boxes merely touch are not swallowed.
            dy = r.height * 0.1
            trimmed = fitz.Rect(r.x0 + 0.3, r.y0 + dy, r.x1 - 0.3, r.y1 - dy)
            rects.append(trimmed if not trimmed.is_empty else r)
        return rects

    def _redact_normalized_hits(self, page: "fitz.Page", spaced: Set[str], compact: Set[str]) -> int:
        """
        Redacts every occurrence of the approved values on the page, matching the way the verifier
        searches: accent/case/whitespace-insensitive, across line breaks and layout spacing.
        """
        if not spaced and not compact:
            return 0
        sp_stream, sp_refs, cp_stream, cp_refs = self._page_char_streams(page)
        applied = 0
        for needles, stream, refs in ((spaced, sp_stream, sp_refs), (compact, cp_stream, cp_refs)):
            if not stream:
                continue
            for needle in needles:
                start = stream.find(needle)
                while start != -1:
                    for rect in self._rects_for_hit(refs[start:start + len(needle)]):
                        page.add_redact_annot(rect, fill=(0, 0, 0))
                        applied += 1
                    start = stream.find(needle, start + 1)
        return applied

    def purge_pdf(self, input_pdf: str, output_pdf: str, approved_matches: List[MatchItem], is_scanned: bool = False) -> Dict[str, Any]:
        doc = fitz.open(input_pdf)
        redactions_applied = 0
        pages_with_redactions: Set[int] = set()

        # The verifier searches the WHOLE document for every approved value, so the purge must remove
        # every occurrence on EVERY page, not only on the page where the detector found it
        # (NER is context dependent: the same word can be tagged on one page and not on another).
        spaced_needles, compact_needles = self._build_needles(approved_matches)
        for p_idx in range(len(doc)):
            n = self._redact_normalized_hits(doc[p_idx], spaced_needles, compact_needles)
            if n:
                redactions_applied += n
                pages_with_redactions.add(p_idx)

        for match in approved_matches:
            p_idx = match.page - 1
            if 0 <= p_idx < len(doc):
                page = doc[p_idx]
                target_text = match.raw_text.strip()
                variants = generate_adversarial_variants(target_text)
                
                for variant in variants:
                    text_instances = page.search_for(variant)
                    for inst in text_instances:
                        page.add_redact_annot(inst, fill=(0, 0, 0))
                        redactions_applied += 1
                        pages_with_redactions.add(p_idx)

                if match.bbox:
                    b = match.bbox
                    rect = fitz.Rect(b.x0, b.y0, b.x1, b.y1)
                    page.add_redact_annot(rect, fill=(0, 0, 0))
                    redactions_applied += 1
                    pages_with_redactions.add(p_idx)

        for p_idx in sorted(pages_with_redactions):
            doc[p_idx].apply_redactions()

        if is_scanned:
            self._physically_destroy_raster_pixels(doc, approved_matches)

        # Sanitize metadata completely
        metadata = {
            "title": "",
            "author": "",
            "subject": "",
            "keywords": "",
            "creator": "",
            "producer": "Anclora Purgedoc Secure Engine",
            "creationDate": "",
            "modDate": ""
        }
        doc.set_metadata(metadata)

        try:
            for emb_idx in range(doc.embfile_count()):
                doc.embfile_del(emb_idx)
        except Exception:
            pass

        doc.save(
            output_pdf,
            garbage=4,
            deflate=True,
            clean=True
        )
        doc.close()

        return {
            "redactions_applied": redactions_applied,
            "metadata_sanitized": ["author", "subject", "creator", "keywords", "modDate", "attachments"],
            "raster_pixels_destroyed": is_scanned
        }

    def _physically_destroy_raster_pixels(self, doc: fitz.Document, approved_matches: List[MatchItem]):
        """
        Physical raster pixel sanitization:
        Paints solid black boxes directly onto the underlying image XObjects of the PDF,
        ensuring that any extracted image or rendered page has the pixels destroyed.
        """
        for p_idx in range(len(doc)):
            page = doc[p_idx]
            page_matches = [m for m in approved_matches if m.page == (p_idx + 1) and m.bbox]
            if not page_matches:
                continue

            # First, modify each embedded image XObject directly if present
            image_list = page.get_images(full=True)
            for img_info in image_list:
                xref = img_info[0]
                base_image = doc.extract_image(xref)
                img_data = base_image["image"]
                pil_xobj = Image.open(io.BytesIO(img_data)).convert("RGB")
                draw_xobj = ImageDraw.Draw(pil_xobj)

                scale_x = pil_xobj.width / float(page.rect.width)
                scale_y = pil_xobj.height / float(page.rect.height)

                for m in page_matches:
                    b = m.bbox
                    pad = 12
                    px0 = max(0, int(b.x0 * scale_x) - pad)
                    py0 = max(0, int(b.y0 * scale_y) - pad)
                    px1 = min(pil_xobj.width, int(b.x1 * scale_x) + pad)
                    py1 = min(pil_xobj.height, int(b.y1 * scale_y) + pad)
                    draw_xobj.rectangle([px0, py0, px1, py1], fill="black")

                out_xobj_bytes = io.BytesIO()
                pil_xobj.save(out_xobj_bytes, format="PNG")
                doc.update_stream(xref, out_xobj_bytes.getvalue())

            # Also render page at 300 DPI and paint full black rectangles on the canvas
            mat = fitz.Matrix(300 / 72.0, 300 / 72.0)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            draw = ImageDraw.Draw(img)
            scale_x = pix.width / float(page.rect.width)
            scale_y = pix.height / float(page.rect.height)

            for m in page_matches:
                b = m.bbox
                pad = 12
                px0 = max(0, int(b.x0 * scale_x) - pad)
                py0 = max(0, int(b.y0 * scale_y) - pad)
                px1 = min(pix.width, int(b.x1 * scale_x) + pad)
                py1 = min(pix.height, int(b.y1 * scale_y) + pad)
                draw.rectangle([px0, py0, px1, py1], fill="black")

            out_img_bytes = io.BytesIO()
            img.save(out_img_bytes, format="PNG")
            out_img_bytes.seek(0)

            page.clean_contents()
            rect = page.rect
            page.insert_image(rect, stream=out_img_bytes.getvalue())

    def purge_docx(self, input_docx: str, output_docx: str, approved_matches: List[MatchItem]) -> Dict[str, Any]:
        all_targets = set()
        for m in approved_matches:
            raw = m.raw_text.strip()
            if raw:
                all_targets.add(raw)
                all_targets.update(generate_adversarial_variants(raw))

        # Core properties are sanitised through python-docx; text is NOT touched here (assigning
        # paragraph.text would flatten every run and lose formatting, images, links and fields).
        doc = docx.Document(input_docx)
        core_props = doc.core_properties
        core_props.author = "Anclora Purgedoc"
        core_props.last_modified_by = "Anclora Purgedoc"
        core_props.title = ""
        core_props.subject = ""
        core_props.keywords = ""
        core_props.comments = ""

        temp_saved_path = output_docx + ".tmp"
        doc.save(temp_saved_path)

        spaced_needles, compact_needles = self._build_needles(approved_matches)
        try:
            redactions_count = self._deep_ooxml_sanitize(
                temp_saved_path, output_docx, list(all_targets), spaced_needles, compact_needles
            )
        finally:
            if os.path.exists(temp_saved_path):
                os.remove(temp_saved_path)

        return {
            "redactions_applied": redactions_count,
            "metadata_sanitized": ["core_properties", "app_properties", "headers", "footers", "tables", "ooxml_all_parts"]
        }

    def _deep_ooxml_sanitize(
        self,
        zip_in: str,
        zip_out: str,
        values: List[str],
        spaced_needles: Optional[Set[str]] = None,
        compact_needles: Optional[Set[str]] = None,
    ) -> int:
        """
        Sanitizes every XML / rels part of the docx package:
          1. Visible text (body, nested tables, text boxes, any header/footer, footnotes, comments,
             DrawingML) is redacted on normalised text, across run boundaries, keeping formatting.
          2. A literal pass over the serialised XML then removes values that live outside text nodes
             (attributes, hyperlink targets in .rels, document properties).
        Returns the number of redactions applied.
        """
        spaced_needles = spaced_needles or set()
        compact_needles = compact_needles or set()
        redactions = 0
        with zipfile.ZipFile(zip_in, 'r') as zin:
            with zipfile.ZipFile(zip_out, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename.endswith(".xml") or item.filename.endswith(".rels"):
                        if item.filename.endswith(".xml") and (spaced_needles or compact_needles):
                            try:
                                root = etree.fromstring(data, ooxml_text.safe_xml_parser())
                                hits = ooxml_text.redact_part(root, spaced_needles, compact_needles)
                                if hits:
                                    redactions += hits
                                    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
                            except etree.XMLSyntaxError:
                                pass  # not parseable: the literal pass below still runs
                        try:
                            text_content = data.decode("utf-8")
                            for v in values:
                                if len(v) >= 4 and v in text_content:
                                    text_content = text_content.replace(v, "[REDIGIDO]")
                                    redactions += 1
                            data = text_content.encode("utf-8")
                        except Exception:
                            pass
                    zout.writestr(item, data)
        return redactions

redaction_engine = RedactionEngine()
