"""Référentiel des émotions et classifieur lexical de secours.

Ce module est volontairement sans dépendance Django : il est utilisé par le
pipeline, les vues et les tests unitaires purs.
"""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class EmotionMeta:
    """Métadonnées d'affichage d'une émotion.

    Attributes:
        code: Identifiant stocké en base.
        label: Libellé affiché.
        emoji: Emoji associé.
        color: Couleur hexadécimale (graphiques, badges, images de secours).
        keywords: Mots-clés (sans accents) pour le classifieur lexical.
    """

    code: str
    label: str
    emoji: str
    color: str
    keywords: tuple[str, ...]


EMOTIONS: dict[str, EmotionMeta] = {
    meta.code: meta
    for meta in (
        EmotionMeta(
            "joie",
            "Joie",
            "😊",
            "#ffc233",
            (
                "joie",
                "heureux",
                "heureuse",
                "rire",
                "fete",
                "content",
                "bonheur",
                "danser",
                "chanter",
                "sourire",
                "amour",
                "gagne",
                "cadeau",
                "plage",
            ),
        ),
        EmotionMeta(
            "serenite",
            "Sérénité",
            "🌙",
            "#2ec4b6",
            (
                "calme",
                "paisible",
                "serein",
                "sereine",
                "doux",
                "douce",
                "flotter",
                "nuage",
                "lac",
                "mer",
                "silence",
                "repos",
                "jardin",
                "lumiere",
                "voler",
                "vole",
            ),
        ),
        EmotionMeta(
            "surprise",
            "Surprise",
            "✨",
            "#ff8a3d",
            (
                "soudain",
                "surpris",
                "surprise",
                "etrange",
                "bizarre",
                "incroyable",
                "magique",
                "apparu",
                "transforme",
                "inattendu",
                "etonne",
            ),
        ),
        EmotionMeta(
            "peur",
            "Peur",
            "😨",
            "#9b5de5",
            (
                "peur",
                "poursuivi",
                "poursuit",
                "monstre",
                "noir",
                "tomber",
                "tombe",
                "cri",
                "crier",
                "fuir",
                "fuyais",
                "cauchemar",
                "angoisse",
                "terreur",
                "mort",
                "sang",
                "perdu",
                "piege",
                "enferme",
            ),
        ),
        EmotionMeta(
            "tristesse",
            "Tristesse",
            "😢",
            "#3a86ff",
            (
                "triste",
                "pleure",
                "pleurer",
                "larmes",
                "seul",
                "seule",
                "abandon",
                "deuil",
                "manque",
                "regret",
                "perdu",
                "absence",
                "gris",
                "pluie",
            ),
        ),
        EmotionMeta(
            "colere",
            "Colère",
            "😠",
            "#ef233c",
            (
                "colere",
                "furieux",
                "furieuse",
                "dispute",
                "crie",
                "frapper",
                "injuste",
                "enerve",
                "rage",
                "bagarre",
                "conflit",
                "hurler",
            ),
        ),
        EmotionMeta(
            "confusion",
            "Confusion",
            "🌀",
            "#f15bb5",
            (
                "confus",
                "labyrinthe",
                "comprends",
                "melange",
                "flou",
                "incoherent",
                "retrouve",
                "change",
                "impossible",
                "absurde",
                "tourne",
            ),
        ),
        EmotionMeta("neutre", "Neutre", "😐", "#9aa5b1", ()),
    )
}

EMOTION_CHOICES: list[tuple[str, str]] = [(m.code, m.label) for m in EMOTIONS.values()]
DEFAULT_EMOTION = "neutre"

# Synonymes renvoyés par les LLM / modèles anglophones -> code interne.
ALIASES: dict[str, str] = {
    "joy": "joie",
    "happiness": "joie",
    "happy": "joie",
    "calm": "serenite",
    "serenity": "serenite",
    "peace": "serenite",
    "sérénité": "serenite",
    "surprise": "surprise",
    "wonder": "surprise",
    "fear": "peur",
    "anxiety": "peur",
    "anxiete": "peur",
    "anxiété": "peur",
    "sadness": "tristesse",
    "sad": "tristesse",
    "anger": "colere",
    "colère": "colere",
    "angry": "colere",
    "confusion": "confusion",
    "confused": "confusion",
    "neutral": "neutre",
}


def strip_accents(text: str) -> str:
    """Supprime les accents et met en minuscules.

    Args:
        text: Texte brut.

    Returns:
        Le texte normalisé.
    """
    normalized = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in normalized if not unicodedata.combining(c))


def normalize_emotion(value: str | None) -> str:
    """Convertit un libellé quelconque en code d'émotion connu.

    Args:
        value: Libellé (ex. ``"Fear"``, ``"colère"``, ``"joie"``).

    Returns:
        Un code présent dans ``EMOTIONS`` (``"neutre"`` par défaut).
    """
    if not value:
        return DEFAULT_EMOTION
    raw = value.strip().lower()
    if raw in EMOTIONS:
        return raw
    if raw in ALIASES:
        return ALIASES[raw]
    plain = strip_accents(raw)
    if plain in EMOTIONS:
        return plain
    return ALIASES.get(plain, DEFAULT_EMOTION)


def normalize_scores(scores: dict | None) -> dict[str, float]:
    """Nettoie et normalise un dictionnaire de scores d'émotions.

    Les clés inconnues sont regroupées via ``normalize_emotion``, les valeurs
    invalides ignorées, puis l'ensemble est ramené à une somme de 1.

    Args:
        scores: Scores bruts ``{libellé: valeur}``.

    Returns:
        Scores normalisés, triés par valeur décroissante, arrondis à 3 décimales.
    """
    cleaned: dict[str, float] = {}
    for key, value in (scores or {}).items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        code = normalize_emotion(str(key))
        cleaned[code] = cleaned.get(code, 0.0) + number
    total = sum(cleaned.values())
    if total <= 0:
        return {}
    ordered = sorted(cleaned.items(), key=lambda item: item[1], reverse=True)
    return {code: round(value / total, 3) for code, value in ordered}


_WORD_RE = re.compile(r"[a-z]+")


def lexicon_scores(text: str) -> dict[str, float]:
    """Classifie un texte par comptage de mots-clés (classifieur de secours).

    Utilisé quand les APIs sont indisponibles : l'application doit toujours
    répondre, même en mode dégradé.

    Args:
        text: Récit du rêve.

    Returns:
        Scores normalisés ; ``{"neutre": 1.0}`` si aucun mot-clé n'est trouvé.
    """
    words = _WORD_RE.findall(strip_accents(text or ""))
    counts: dict[str, float] = {}
    for word in words:
        for meta in EMOTIONS.values():
            if any(word == kw or (len(kw) > 4 and word.startswith(kw)) for kw in meta.keywords):
                counts[meta.code] = counts.get(meta.code, 0.0) + 1.0
    return normalize_scores(counts) or {DEFAULT_EMOTION: 1.0}


def dominant(scores: dict[str, float]) -> str:
    """Retourne l'émotion dominante d'un dictionnaire de scores.

    Args:
        scores: Scores normalisés.

    Returns:
        Le code de l'émotion au score le plus élevé.
    """
    if not scores:
        return DEFAULT_EMOTION
    return max(scores.items(), key=lambda item: item[1])[0]


# Tonalité de chaque émotion, de -1 (pénible) à +1 (agréable) : sert à la « météo émotionnelle ».
VALENCE: dict[str, float] = {
    "joie": 1.0,
    "serenite": 0.8,
    "surprise": 0.2,
    "neutre": 0.0,
    "confusion": -0.4,
    "tristesse": -0.8,
    "peur": -1.0,
    "colere": -1.0,
}


def mood_score(scores: dict[str, float] | None) -> int:
    """Calcule la tonalité d'un rêve, de -100 (pénible) à +100 (agréable).

    C'est la moyenne des tonalités des émotions, pondérée par leurs scores.

    Args:
        scores: Scores des émotions (somme proche de 1).

    Returns:
        Le score de tonalité arrondi.
    """
    if not scores:
        return 0
    total = sum(scores.values()) or 1.0
    value = sum(VALENCE.get(code, 0.0) * score for code, score in scores.items()) / total
    return round(max(-1.0, min(1.0, value)) * 100)
