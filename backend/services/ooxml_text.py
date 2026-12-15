"""
Visible-text model of OOXML parts, shared by the DOCX purge and the DOCX verifier.

Why this exists: Word splits a sentence into many runs (`<w:r><w:t>`) whenever formatting changes,
so a value such as "Gonzalez Mendizabal" is routinely stored as "Gonza" + "lez Mendizabal". A search
over the raw XML cannot see it (tags sit in the middle), and a literal replace cannot remove it.
Both the purge and the verifier therefore work on the *visible text* of each part: every text node
of every paragraph (body, nested tables, text boxes, headers/footers of any kind, footnotes,
comments, DrawingML), normalised the same way, with each normalised character mapped back to the
exact text node and offset it came from.

Using one extractor for both sides makes them consistent by construction: whatever the verifier can
find, the purge can remove.
"""
import unicodedata
from typing import Any, Dict, Iterator, List, Optional, Tuple

from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

# Elements that carry human-visible (or recoverable) text.
#  - w:t / a:t        regular text
#  - w:delText        text deleted under "track changes" (still stored, still recoverable)
#  - w:instrText      field codes (e.g. HYPERLINK "mailto:...")
TEXT_TAGS = {
    f"{{{W_NS}}}t",
    f"{{{W_NS}}}delText",
    f"{{{W_NS}}}instrText",
    f"{{{A_NS}}}t",
}
PARAGRAPH_TAGS = {f"{{{W_NS}}}p", f"{{{A_NS}}}p"}

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# Refs: (text_node, char_offset_in_node)
Ref = Tuple[Any, int]


def safe_xml_parser() -> etree.XMLParser:
    """Parser for untrusted uploads: no entity expansion, no network, no DTD loading."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
    )


def normalize_char(c: str) -> str:
    """Per-character equivalent of normalization.normalize_text (NFKC, strip accents, lowercase)."""
    nfkc = unicodedata.normalize("NFKC", c)
    stripped = "".join(ch for ch in unicodedata.normalize("NFD", nfkc) if not unicodedata.combining(ch))
    return stripped.lower()


def paragraph_text_nodes(root: Any) -> List[List[Any]]:
    """
    Text nodes grouped by their nearest paragraph, in document order. A paragraph that wraps a text
    box contributes its own text nodes separately from the nested paragraphs inside the box.
    """
    groups: Dict[Any, List[Any]] = {}
    order: List[Any] = []
    for node in root.iter():
        if node.tag not in TEXT_TAGS:
            continue
        owner = root
        for anc in node.iterancestors():
            if anc.tag in PARAGRAPH_TAGS:
                owner = anc
                break
        if owner not in groups:
            groups[owner] = []
            order.append(owner)
        groups[owner].append(node)
    return [groups[o] for o in order]


def raw_visible_text(root: Any) -> str:
    """Un-normalised visible text, one paragraph per line (for the verifier's exact-match check)."""
    return "\n".join("".join(n.text or "" for n in group) for group in paragraph_text_nodes(root))


class VisibleStreams:
    """
    Normalised views of a part's visible text.
      spaced:  whitespace collapsed to single spaces; paragraphs separated by a space
      compact: no whitespace at all (matches values laid out with odd spacing, e.g. "942 / 2026")
    `*_refs[i]` is the (text_node, offset) the i-th normalised character came from
    (None for the synthetic separators).
    """

    def __init__(self, root: Any):
        sp_chars: List[str] = []
        sp_refs: List[Optional[Ref]] = []
        cp_chars: List[str] = []
        cp_refs: List[Ref] = []

        def add_separator():
            if sp_chars and sp_chars[-1] != " ":
                sp_chars.append(" ")
                sp_refs.append(None)

        for group in paragraph_text_nodes(root):
            for node in group:
                for offset, ch in enumerate(node.text or ""):
                    for nc in normalize_char(ch):
                        if nc.isspace():
                            add_separator()
                        else:
                            ref = (node, offset)
                            sp_chars.append(nc)
                            sp_refs.append(ref)
                            cp_chars.append(nc)
                            cp_refs.append(ref)
            add_separator()

        self.spaced = "".join(sp_chars)
        self.spaced_refs = sp_refs
        self.compact = "".join(cp_chars)
        self.compact_refs = cp_refs


def find_hits(stream: str, refs: List[Optional[Ref]], needle: str) -> Iterator[List[Ref]]:
    """Yields the source refs of every (possibly overlapping) occurrence of `needle` in `stream`."""
    start = stream.find(needle)
    while start != -1:
        yield [r for r in refs[start:start + len(needle)] if r is not None]
        start = stream.find(needle, start + 1)


def redact_part(root: Any, spaced_needles, compact_needles, marker: str = "[REDIGIDO]") -> int:
    """
    Replaces every occurrence of the needles in the part's visible text, in place and across run
    boundaries, keeping the surrounding runs (and so their formatting) intact. Each hit leaves one
    marker at its first character. Returns the number of hits redacted.
    """
    if not spaced_needles and not compact_needles:
        return 0
    streams = VisibleStreams(root)
    marks: Dict[Any, Dict[int, str]] = {}
    hits = 0

    for needles, stream, refs in (
        (spaced_needles, streams.spaced, streams.spaced_refs),
        (compact_needles, streams.compact, streams.compact_refs),
    ):
        if not stream:
            continue
        for needle in needles:
            for hit in find_hits(stream, refs, needle):
                if not hit:
                    continue
                hits += 1
                # Offsets covered per node: the whole stretch between the hit's first and last
                # character (this also removes the whitespace the normalised streams do not map).
                spans: Dict[Any, List[int]] = {}
                for node, offset in hit:
                    spans.setdefault(node, []).append(offset)
                nodes = list(spans)
                for idx, node in enumerate(nodes):
                    length = len(node.text or "")
                    lo = min(spans[node]) if idx == 0 else 0
                    hi = max(spans[node]) if idx == len(nodes) - 1 else length - 1
                    for offset in range(lo, hi + 1):
                        marks.setdefault(node, {}).setdefault(offset, "X")
                marks[hit[0][0]][hit[0][1]] = "M"

    for node, per_char in marks.items():
        text = node.text or ""
        out = []
        for i, ch in enumerate(text):
            state = per_char.get(i)
            if state == "M":
                out.append(marker)
            elif state is None:
                out.append(ch)
        node.text = "".join(out)
        node.set(_XML_SPACE, "preserve")
    return hits
