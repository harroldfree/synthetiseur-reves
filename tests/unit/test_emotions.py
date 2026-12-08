"""Tests du référentiel des émotions (sans base de données)."""

import re

from dreams.emotions import DEFAULT_EMOTION, EMOTION_CHOICES, EMOTIONS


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
