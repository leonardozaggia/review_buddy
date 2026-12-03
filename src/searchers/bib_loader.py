"""
Version-independent BibTeX loading.

bibtexparser 2.0 removed the 1.x entry points (`load`, `loads`) and changed the
entry model: 1.x returns plain dicts with the cite key under 'ID' and the type
under 'ENTRYTYPE'; 2.x returns `Entry` objects. A fresh install can pull either
major version, so every reader in this project goes through `load_bib_entries`,
which returns the 1.x dict shape on both.

No project imports here on purpose: `paper_downloader` imports this module both
as part of the `src.searchers` package and as a plain top-level module.
"""

from pathlib import Path
from typing import Dict, List, Union


def load_bib_entries(bib_file: Union[str, Path]) -> List[Dict[str, str]]:
    """
    Parse a BibTeX file into a list of dicts.

    Each dict has the cite key under 'ID', the entry type under 'ENTRYTYPE', and
    every field under its lowercased name - the bibtexparser 1.x layout.
    """
    import bibtexparser

    with open(bib_file, encoding="utf-8") as f:
        text = f.read()

    if hasattr(bibtexparser, "loads"):  # bibtexparser 1.x
        return bibtexparser.loads(text).entries

    return _entries_from_v2(bibtexparser.parse_string(text))


def _entries_from_v2(library) -> List[Dict[str, str]]:
    """Convert a bibtexparser 2.x Library to 1.x-style entry dicts."""
    blocks = [(block, False) for block in library.entries]

    # 2.x drops an entry whose cite key repeats an earlier one into
    # `failed_blocks`. 1.x kept both, and a duplicate key is no reason to lose
    # a paper, so put those back. They are raw: the parser set them aside
    # before stripping the {...} / "..." around each value.
    for failed in getattr(library, "failed_blocks", []):
        entry = getattr(failed, "ignore_error_block", None)
        if entry is not None and hasattr(entry, "fields"):
            blocks.append((entry, True))

    # Restore file order (recovered duplicates were appended at the end).
    blocks.sort(key=lambda b: b[0].start_line if b[0].start_line is not None else 0)

    entries = []
    for block, raw in blocks:
        entry = {"ENTRYTYPE": str(block.entry_type).lower(), "ID": block.key}
        for field in block.fields:
            value = field.value if isinstance(field.value, str) else str(field.value)
            entry[str(field.key).lower()] = _strip_enclosing(value) if raw else value
        entries.append(entry)
    return entries


def _strip_enclosing(value: str) -> str:
    """Remove one pair of {...} or "..." that wraps the whole value."""
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    if len(value) >= 2 and value[0] == "{" and value[-1] == "}":
        # Only if the opening brace closes at the very end: "{A} and {B}"
        # starts and ends with braces but is not wrapped by a single pair.
        depth = 0
        for i, ch in enumerate(value):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and i < len(value) - 1:
                    return value
        return value[1:-1]
    return value
