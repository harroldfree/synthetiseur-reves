"""Tests de l'analyse des rêves (LLM + repli lexical)."""

from unittest.mock import MagicMock

from dreams.services.analysis import (
    analyze,
    fallback_prompt,
    fallback_title,
    lexicon_analysis,
    parse_llm_output,
)
from dreams.services.http import ApiError

TEXT = "J'étais poursuivi par un monstre dans un couloir noir et j'avais très peur."


def test_analyze_uses_llm_when_available():
    client = MagicMock()
    client.chat_json.return_value = {
        "title": "Le couloir sans fin",
        "summary": "Une poursuite angoissante.",
        "emotions": {"peur": 0.8, "confusion": 0.2},
        "image_prompt": "A dark endless corridor",
    }
    result = analyze(TEXT, client)
    assert result.source == "groq"
    assert result.emotion == "peur"
    assert result.title == "Le couloir sans fin"
    assert result.scores == {"peur": 0.8, "confusion": 0.2}


def test_analyze_falls_back_to_lexicon_on_api_error():
    client = MagicMock()
    client.chat_json.side_effect = ApiError("groq", "down")
    result = analyze(TEXT, client)
    assert result.source == "lexique"
    assert result.emotion == "peur"
    assert result.image_prompt


def test_analyze_without_client():
    assert analyze(TEXT, None).source == "lexique"


def test_analyze_empty_text():
    assert analyze("", None).emotion == "neutre"


def test_parse_llm_output_completes_missing_fields():
    result = parse_llm_output({"emotion": "Joy"}, "Je dansais à une fête joyeuse avec mes amis")
    assert result.emotion == "joie"
    assert result.title
    assert result.summary
    assert "Dreamlike" in result.image_prompt


def test_parse_llm_output_invalid_scores_use_lexicon():
    result = parse_llm_output({"emotions": "n'importe quoi"}, TEXT)
    assert result.emotion == "peur"


def test_fallback_title():
    assert fallback_title("") == "Rêve sans titre"
    assert fallback_title("un deux trois") == "Un deux trois"
    assert fallback_title("a b c d e f g h").endswith("…")


def test_fallback_prompt_contains_mood():
    assert "dark" in fallback_prompt("texte", "peur")
    assert "soft" in fallback_prompt("texte", "inconnue")


def test_lexicon_analysis_summary_truncated():
    long_text = "mot " * 50
    assert lexicon_analysis(long_text).summary.endswith("…")
