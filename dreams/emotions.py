"""Référentiel des émotions.

Ce module est volontairement sans dépendance Django : il est utilisé par le
modèle, les vues et les tests unitaires purs.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class EmotionMeta:
    """Métadonnées d'affichage d'une émotion.

    Attributes:
        code: Identifiant stocké en base.
        label: Libellé affiché.
        emoji: Emoji associé.
        color: Couleur hexadécimale (graphiques, badges, images de secours).
    """

    code: str
    label: str
    emoji: str
    color: str


EMOTIONS: dict[str, EmotionMeta] = {
    meta.code: meta
    for meta in (
        EmotionMeta("joie", "Joie", "😊", "#f5b700"),
        EmotionMeta("serenite", "Sérénité", "🌙", "#4cc9a6"),
        EmotionMeta("surprise", "Surprise", "✨", "#a06cd5"),
        EmotionMeta("peur", "Peur", "😨", "#7b2cbf"),
        EmotionMeta("tristesse", "Tristesse", "😢", "#4361ee"),
        EmotionMeta("colere", "Colère", "😠", "#e63946"),
        EmotionMeta("confusion", "Confusion", "🌀", "#8d99ae"),
        EmotionMeta("neutre", "Neutre", "😐", "#adb5bd"),
    )
}

EMOTION_CHOICES: list[tuple[str, str]] = [(m.code, m.label) for m in EMOTIONS.values()]
DEFAULT_EMOTION = "neutre"
