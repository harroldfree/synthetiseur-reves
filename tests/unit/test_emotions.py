"""Tests du référentiel des émotions et du classifieur lexical (sans base de données)."""

import re

import pytest

from dreams.emotions import (
    DEFAULT_EMOTION,
    EMOTION_CHOICES,
    EMOTIONS,
    VALENCE,
    dominant,
    lexicon_scores,
    mood_score,
    normalize_emotion,
    normalize_scores,
    strip_accents,
)


def test_huit_emotions_avec_neutre_par_defaut():
    assert len(EMOTIONS) == 8
    assert DEFAULT_EMOTION in EMOTIONS


def test_codes_coherents_avec_les_cles():
    for code, meta in EMOTIONS.items():
        assert meta.code == code


def test_couleurs_hexadecimales():
    for meta in EMOTIONS.values():
        assert re.fullmatch(r"#[0-9a-f]{6}", meta.color)


def test_choix_du_champ_emotion():
    assert ("colere", "Colère") in EMOTION_CHOICES
    assert len(EMOTION_CHOICES) == len(EMOTIONS)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("joie", "joie"),
        ("Fear", "peur"),
        ("Colère", "colere"),
        ("sérénité", "serenite"),
        ("  SADNESS ", "tristesse"),
        ("inconnu", DEFAULT_EMOTION),
        (None, DEFAULT_EMOTION),
        ("", DEFAULT_EMOTION),
    ],
)
def test_normalize_emotion(raw, expected):
    assert normalize_emotion(raw) == expected


def test_strip_accents():
    assert strip_accents("Éléphant à l'Été") == "elephant a l'ete"


def test_normalize_scores_sums_to_one_and_merges_aliases():
    scores = normalize_scores({"fear": 2, "peur": 2, "joy": 4, "bad": "x", "zero": 0})
    assert scores == {"peur": 0.5, "joie": 0.5}
    assert abs(sum(scores.values()) - 1) < 1e-6


def test_normalize_scores_empty():
    assert normalize_scores(None) == {}
    assert normalize_scores({"joie": -1}) == {}


def test_lexicon_detects_fear():
    scores = lexicon_scores("J'étais poursuivi par un monstre dans le noir, j'avais peur.")
    assert dominant(scores) == "peur"


def test_lexicon_detects_serenity():
    scores = lexicon_scores("Je flottais sur un lac calme et paisible, tout était silence.")
    assert dominant(scores) == "serenite"


def test_lexicon_neutral_when_no_keyword():
    assert lexicon_scores("Je mangeais une tartine.") == {DEFAULT_EMOTION: 1.0}


def test_dominant_empty():
    assert dominant({}) == DEFAULT_EMOTION


def test_mood_score_bounds_and_mix():
    assert mood_score({"joie": 1.0}) == 100
    assert mood_score({"peur": 1.0}) == -100
    assert mood_score({"joie": 0.5, "peur": 0.5}) == 0
    assert mood_score({"serenite": 0.6, "tristesse": 0.4}) == 16
    assert mood_score({}) == 0
    assert mood_score(None) == 0


def test_every_emotion_has_a_valence():
    assert set(VALENCE) == set(EMOTIONS)
