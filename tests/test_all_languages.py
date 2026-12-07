"""Every answer the agents write from a template exists in all five app languages.

A table without a language fell back to English: a Telugu or Tamil farmer got an English answer (with
its sources) from the market, orders, sell-or-store and safety layers, and from the spraying-weather
check and crop-health messages in Telugu. Here each table must have en/hi/mr/te/ta with the same keys
and the same {placeholders}, so every language shows the same facts and the same sources.
"""
import re
import string

import pytest

from kisanvaani import safety, weather
from kisanvaani.agents import crop_health, market, orders, sell_or_store, vocab

LANGS = {"en", "hi", "mr", "te", "ta"}
TABLES = {
    "market.TEXT": market.TEXT, "market.TEXT_EXTRA": market.TEXT_EXTRA, "orders.TEXT": orders.TEXT,
    "sell_or_store.TEXT": sell_or_store.TEXT, "safety.TEXT": safety.TEXT, "weather.TEXT": weather.TEXT,
    "weather.FIELD_NAMES": weather.FIELD_NAMES, "crop_health.TEXT": crop_health.TEXT,
}


def _fields(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


@pytest.mark.parametrize("name", TABLES)
def test_table_has_every_language_with_the_same_keys_and_placeholders(name):
    table = TABLES[name]
    assert set(table) >= LANGS, f"{name} is missing {sorted(LANGS - set(table))}"
    for lang in LANGS:
        assert table[lang].keys() == table["en"].keys(), (name, lang)
        for key, text in table["en"].items():
            assert _fields(table[lang][key]) == _fields(text), (name, lang, key)


@pytest.mark.parametrize("lang, script", [("te", r"[ఀ-౿]"), ("ta", r"[஀-௿]")])
def test_status_words_and_names_are_in_the_answer_language(lang, script):
    assert set(orders.STATUS[lang]) == set(orders.STATUS["hi"])
    assert set(sell_or_store.STATUS_WORD[lang]) == set(sell_or_store.STATUS_WORD["hi"])
    for table in (vocab.COMMODITIES, vocab.MANDIS, vocab.DISTRICTS):
        for key in table:
            assert re.match(script, vocab.display(key, table, lang)), (lang, key)


def test_order_status_keeps_the_table_word_for_the_eval_check():
    assert "delivered" in orders.STATUS["te"]["delivered"] and "delivered" in orders.STATUS["ta"]["delivered"]


@pytest.mark.parametrize("question", ["என் கணக்கில் எவ்வளவு பாக்கி உள்ளது?", "என் கணக்கு இருப்பு என்ன?"])
def test_tamil_balance_questions_reach_the_finance_agent(question):
    from kisanvaani.agents import finance
    assert finance.can_handle(question)
