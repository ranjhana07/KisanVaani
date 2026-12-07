"""The eval grader accepts a word spelled with other vowel signs (dialects say and write the vowels
differently), but not a different word."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import grade_eval  # noqa: E402


@pytest.mark.parametrize("answer", [
    "प्रति एकड़ 2 फेरोमोन ट्रैप लगाएं।",
    "प्रति एकड़ 2 फिरोमोन ट्रैप लगाएं।",   # फि for फे
    "2 फेरोमॉन ट्रैप",                   # ॉ for ो
    "फेरोमोन-ट्रैपों का उपयोग करें",
    "2 ఫిరోమోన్ ఉచ్చులు",                 # Telugu, ఫి for ఫె
    "Use 2 pheromone traps per acre.",
])
def test_pheromone_in_any_spelling(answer):
    assert grade_eval.contains(answer, "pheromone")


@pytest.mark.parametrize("answer", [
    "Florimectin 5 SG का उपयोग करें।",
    "फसल में फर्क नहीं",       # फ र only: too short to be the same word
])
def test_other_words_are_not_pheromone(answer):
    assert not grade_eval.contains(answer, "pheromone")


def test_near_needs_three_consonants():
    assert not grade_eval.near("नही", "नहीं")  # short words are matched exactly only
    assert grade_eval.contains("गेरुआ रोग", "rust") and grade_eval.contains("गेरूआ रोग", "rust")


def test_numbers_still_whole():
    assert not grade_eval.contains("60,000 x 3 = 55", "35") and grade_eval.contains("₹4,850", "4850")
