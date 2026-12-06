"""Citations for rules the answer applies, from the document that states them (eval Q040, Q048).

- The spraying weather rules (rain within 6 hours, wind above 15 km/h) are stated in the safety
  policy and, for cotton and soybean, in the crop's own guide; the guide is cited too.
- A member-credit order is debited before delivery (Input Ordering Policy §2); the finance agent
  quotes and cites that rule when the debit the farmer asks about is such an order.
"""
from kisanvaani import weather
from kisanvaani.orchestrator import ask

SOY_GUIDE = {"document": "knowledge/crops/soybean_guide_hi.pdf", "section": "5. छिड़काव के नियम"}
COTTON_GUIDE = {"document": "knowledge/crops/cotton_pest_guide_en.docx", "section": "3. Spraying rules"}


def docs(sources):
    return [s.get("document") for s in sources if s.get("document")]


def test_q040_soybean_spraying_cites_the_soybean_guide():
    r = ask("कल सोयाबीन पर दवा का छिड़काव कर सकता हूँ क्या?", "hi", "F0001")
    assert r["status"] == "ok"
    assert "knowledge/crops/soybean_guide_hi.pdf" in docs(r["sources"])
    assert "feeds/weather/indore.json" in str(r["sources"])
    assert "0%" in r["answer"] and "2026-12-02" in r["answer"]


def test_cotton_spraying_cites_the_cotton_guide():
    c = weather.check("Can I spray my cotton tomorrow?", "F0001")
    assert weather.POLICY in c.sources and COTTON_GUIDE in c.sources


def test_paddy_guide_is_not_cited_it_has_no_spraying_rules():
    c = weather.check("Can I spray my paddy tomorrow?", "F0031")
    assert weather.POLICY in c.sources
    assert not any("/crops/" in (s.get("document") or "") for s in c.sources)


def test_no_guide_citation_when_the_rules_were_not_applied():
    c = weather.check("Can I spray soybean tomorrow?", None)  # no district: nothing was checked
    assert c.verdict == "unverified" and SOY_GUIDE not in c.sources


def test_q048_member_credit_rule_is_quoted_and_cited():
    r = ask("DAP नहीं आया तो क्या मेरे खाते से पैसे कट गए?", "hi", "F0001")
    assert r["agent"] == "finance" and r["status"] == "ok"
    assert "5400" in r["answer"].replace(",", "") and "O90001" in r["answer"] and "member credit" in r["answer"]
    assert {"document": "knowledge/cooperative/input_ordering_policy.docx", "section": "2. Payment"} in r["sources"]
    assert any(s.get("table") == "ledger" for s in r["sources"])


def test_balance_question_gets_no_order_payment_rule():
    r = ask("What is my member account balance?", "en", "F0001")
    assert r["agent"] == "finance"
    assert "input_ordering_policy" not in str(r["sources"]) and "member credit is debited" not in r["answer"]
