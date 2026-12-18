"""Pure matching rules for readings at load time (plan §4 "Matching at load")."""
from __future__ import annotations

from bible_readings.match import MatchSentence, match_reading
from bible_readings.schema import MatchKey, VerseRange


def _key(
    *,
    sentence_id: str = "mat-5-4",
    text: str = "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
    fixture_version: str = "v1",
    start_chapter: int = 5,
    start_verse: int = 4,
    end_chapter: int | None = None,
    end_verse: int = 4,
) -> MatchKey:
    return MatchKey(
        sentence_id=sentence_id,
        verse_range=VerseRange(
            start_chapter=start_chapter,
            start_verse=start_verse,
            end_chapter=start_chapter if end_chapter is None else end_chapter,
            end_verse=end_verse,
        ),
        text_sblgnt=text,
        fixture_version=fixture_version,
    )


def _sentence(
    sentence_id: str,
    text: str,
    *,
    start_chapter: int = 5,
    start_verse: int = 4,
    end_chapter: int | None = None,
    end_verse: int = 4,
) -> MatchSentence:
    return MatchSentence(
        sentence_id=sentence_id,
        text_sblgnt=text,
        start_chapter=start_chapter,
        start_verse=start_verse,
        end_chapter=start_chapter if end_chapter is None else end_chapter,
        end_verse=end_verse,
    )


def test_current_fixture_version_matches_own_id_with_punctuation_change() -> None:
    sentences = [
        _sentence("mat-5-4", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι,"),
        _sentence("mat-5-9", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.", start_verse=4),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-4",
            text="Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
            fixture_version="v1",
        ),
        sentences,
        "v1",
    )
    assert (sentence_id, state) == ("mat-5-4", "matched")


def test_older_key_attaches_by_greek_and_range_not_shifted_id() -> None:
    sentences = [
        _sentence("mat-5-4", "Ἄλλο ῥῆμα ἐνταῦθα."),
        _sentence("mat-5-5", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.", start_verse=5),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-4",
            text="Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
            start_verse=5,
            end_verse=5,
            fixture_version="old",
        ),
        sentences,
        "new",
    )
    assert (sentence_id, state) == ("mat-5-5", "matched")


def test_punctuation_only_difference_still_matches() -> None:
    sentences = [
        _sentence("mat-5-4", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι,"),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-4",
            text="Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
            fixture_version="old",
        ),
        sentences,
        "new",
    )
    assert (sentence_id, state) == ("mat-5-4", "matched")


def test_repeated_saying_uses_verse_range_even_when_old_id_names_other_copy() -> None:
    saying = "Μακάριοι οἱ πενθοῦντες."
    sentences = [
        _sentence("mat-5-4", saying, start_verse=4),
        _sentence("mat-5-39", saying, start_verse=39),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-39",
            text=saying,
            start_verse=4,
            end_verse=4,
            fixture_version="old",
        ),
        sentences,
        "new",
    )
    assert (sentence_id, state) == ("mat-5-4", "matched")


def test_two_copies_in_same_verse_keyed_to_older_fixture_are_unmatched() -> None:
    saying = "Ἀμὴν λέγω ὑμῖν."
    sentences = [
        _sentence("mat-5-39", saying, start_verse=31, end_verse=31),
        _sentence("mat-5-40", saying, start_verse=31, end_verse=31),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-39",
            text=saying,
            start_verse=31,
            end_verse=31,
            fixture_version="old",
        ),
        sentences,
        "new",
    )
    assert (sentence_id, state) == (None, "unmatched")


def test_greek_that_exists_nowhere_is_unmatched() -> None:
    sentences = [
        _sentence("mat-5-4", "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι."),
    ]
    sentence_id, state = match_reading(
        _key(text="Λόγος οὐδαμοῦ.", fixture_version="old"),
        sentences,
        "new",
    )
    assert (sentence_id, state) == (None, "unmatched")


def test_unique_text_with_non_overlapping_range_matches_by_rule_three() -> None:
    sentences = [
        _sentence("mat-5-4", "Μοναδικὸν ῥῆμα.", start_verse=4),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-9-1",
            text="Μοναδικὸν ῥῆμα.",
            start_chapter=9,
            start_verse=1,
            end_verse=1,
            fixture_version="old",
        ),
        sentences,
        "new",
    )
    assert (sentence_id, state) == ("mat-5-4", "matched")


def test_current_version_wrong_text_at_id_falls_through_to_greek_match() -> None:
    sentences = [
        _sentence("mat-5-4", "Διαφορετικὸν κείμενον."),
        _sentence("mat-5-5", "Μοναδικὸν ῥῆμα.", start_verse=5),
    ]
    sentence_id, state = match_reading(
        _key(
            sentence_id="mat-5-4",
            text="Μοναδικὸν ῥῆμα.",
            start_verse=5,
            end_verse=5,
            fixture_version="v1",
        ),
        sentences,
        "v1",
    )
    assert (sentence_id, state) == ("mat-5-5", "matched")
