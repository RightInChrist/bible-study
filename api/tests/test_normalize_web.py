"""The WEB fixture carries plain English, with no USFM markup left in it."""
from __future__ import annotations

from pathlib import Path

from scripts.normalize_web import normalize

# Matthew 5:3 as the pinned upstream file has it, trailing spaces dropped.
# Words inside the words-of-Jesus marker (wj) use the nested "+w", not "w".
_UPSTREAM_5_3 = r"""\v 3 \wj “\+w Blessed|strong="G3107"\+w* \+w are|strong="G1510"\+w* \+w the|strong="G3588"\+w* \+w poor|strong="G4434"\+w* \+w in|strong="G3588"\+w* \+w spirit|strong="G4151"\+w*,\wj*
\q2 \wj \+w for|strong="G3754"\+w* theirs \+w is|strong="G1510"\+w* \+w the|strong="G3588"\+w* Kingdom \+w of|strong="G4151"\+w* \+w Heaven|strong="G3772"\+w*.\wj*\x + \xo 5:3 \xt Isaiah 57:15; 66:2\x*
\q1"""
_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "web" / "matthew.txt"
_MARKUP_CHARACTERS = frozenset('\\|"=*+')


def test_nested_word_markers_are_stripped(tmp_path: Path) -> None:
    source = tmp_path / "web.usfm"
    output = tmp_path / "matthew.txt"
    source.write_text("\\c 5\n" + _UPSTREAM_5_3 + "\n", encoding="utf-8")

    assert normalize(source, output)[0] == 1
    assert output.read_text(encoding="utf-8") == (
        "5:3 “Blessed are the poor in spirit, for theirs is the Kingdom of Heaven.\n"
    )


def test_committed_web_fixture_has_no_markup() -> None:
    lines = _FIXTURE.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1071
    assert [line for line in lines if _MARKUP_CHARACTERS & set(line)] == []
