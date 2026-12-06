"""Data quality checks on the data pack, and the data quality report.

Usage (venv):  python scripts/data_quality.py      -> reports/DATA_QUALITY.md + a summary on stdout

Reads the pack's files directly (read-only), not the database, so the report describes the data as
supplied, before any loading. Every check is listed in the report, with what it found; a problem
also says how the system handles it (HANDLING below, written after checking the code path).
"Now" is the pack's fixed clock: 1 Dec 2026, 21:30 IST.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "KisanVaani_Assignment/kisanvaani-data-pack"
S = PACK / "structured"
REPORT = ROOT / "reports/DATA_QUALITY.md"
TODAY = date(2026, 12, 1)


def load(name: str) -> list[dict]:
    with open(S / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def d(value: str) -> date | None:
    return date.fromisoformat(value[:10]) if value and value.strip() else None


def num(value: str) -> float | None:
    return float(value) if value not in (None, "") else None


T = {name[:-4]: load(name) for name in sorted(p.name for p in S.glob("*.csv"))}
findings: list[dict] = []
clean: list[str] = []


def check(key: str, title: str, problems: list[str]) -> None:
    """One check: `problems` lists each offending row (empty = the check passed)."""
    if problems:
        findings.append({"key": key, "title": title, "rows": problems})
    else:
        clean.append(title)


# ---- 1. counts the pack README states ----------------------------------------------------------
stated = {"farmers": 40, "staff": 14}
check("readme_counts", "Row counts match the pack README (farmers 40, staff 14)",
      [f"{t}.csv: README says {n} rows, the file has {len(T[t])}" for t, n in stated.items() if len(T[t]) != n])

# ---- 2. keys --------------------------------------------------------------------------------
KEYS = {"farmers": ("farmer_id",), "staff": ("staff_id",), "orders": ("order_id",), "loans": ("loan_id",),
        "ledger": ("txn_id",), "insurance_claims": ("claim_id",), "depots": ("depot_id",),
        "depot_inventory": ("depot_id", "item_id"), "cold_storage": ("facility_id",),
        "storage_bookings": ("booking_id",), "subsidy_applications": ("application_id",),
        "schemes": ("scheme_id",), "chemicals": ("chemical",), "dose_limits": ("chemical", "crop", "target"),
        "mandi_prices": ("date", "mandi", "commodity"), "msp_procurement": ("commodity", "season"),
        "glossary": ("term", "language")}
dups = []
for t, cols in KEYS.items():
    counts = Counter(tuple(r[c] for c in cols) for r in T[t])
    dups += [f"{t}.csv: {'/'.join(cols)} = {'/'.join(k)} appears {n} times" for k, n in counts.items() if n > 1]
check("keys", "No duplicate keys in any table", dups)

# ---- 3. references between tables -----------------------------------------------------------
ids = {t: {r[KEYS[t][0]] for r in T[t]} for t in ("farmers", "staff", "depots", "cold_storage", "schemes", "chemicals")}
refs = [("orders", "farmer_id", "farmers"), ("orders", "depot_id", "depots"), ("loans", "farmer_id", "farmers"),
        ("ledger", "farmer_id", "farmers"), ("insurance_claims", "farmer_id", "farmers"),
        ("storage_bookings", "farmer_id", "farmers"), ("storage_bookings", "facility_id", "cold_storage"),
        ("subsidy_applications", "farmer_id", "farmers"), ("subsidy_applications", "scheme_id", "schemes"),
        ("depot_inventory", "depot_id", "depots"), ("dose_limits", "chemical", "chemicals"),
        ("farmers", "field_officer_id", "staff")]
check("references", "Every ID that points at another table exists there (12 references)",
      [f"{t}.csv: {col} {r[col]} not in {to}.csv" for t, col, to in refs for r in T[t] if r[col] and r[col] not in ids[to]])

staff = {r["staff_id"]: r for r in T["staff"]}
check("officer_district", "Each farmer's field officer is a field officer for the farmer's own district",
      [f"{r['farmer_id']} ({r['district']}): field officer {r['field_officer_id']} is "
       f"{staff[r['field_officer_id']]['role']} for {staff[r['field_officer_id']]['district'] or 'no district'}"
       for r in T["farmers"] if r["field_officer_id"] in staff
       and (staff[r["field_officer_id"]]["role"] != "field_officer"
            or staff[r["field_officer_id"]]["district"] != r["district"])])

# ---- 4. orders ------------------------------------------------------------------------------
check("delivered_future", "No delivery dated after now",
      [f"{r['order_id']}: status {r['status']}, delivered_on {r['delivered_on']}"
       for r in T["orders"] if d(r["delivered_on"]) and d(r["delivered_on"]) > TODAY])
check("order_status", "Order status agrees with delivered_on (delivered <=> a delivery date)",
      [f"{r['order_id']}: status {r['status']}, delivered_on '{r['delivered_on']}'" for r in T["orders"]
       if (r["status"] == "delivered") != bool(r["delivered_on"].strip())])
check("order_dates", "No order expected before it was placed",
      [f"{r['order_id']}: ordered {r['ordered_on']}, expected {r['expected_delivery']}" for r in T["orders"]
       if d(r["expected_delivery"]) and d(r["ordered_on"]) and d(r["expected_delivery"]) < d(r["ordered_on"])])
late = [r for r in T["orders"] if r["status"] in ("placed", "packed", "dispatched")
        and d(r["expected_delivery"]) and d(r["expected_delivery"]) < TODAY]
check("orders_late", "No open order is past its expected delivery date",
      [f"{r['order_id']}: {r['status']}, expected {r['expected_delivery']}, "
       f"delay reason: {r['delay_reason'] or '(none given)'}" for r in late])

# ---- 5. mandi prices ------------------------------------------------------------------------
series = defaultdict(list)
for r in T["mandi_prices"]:
    series[(r["mandi"], r["commodity"])].append(r)
check("price_order", "min <= modal <= max on every price row",
      [f"{r['date']} {r['mandi']} {r['commodity']}: {r['min_price']}/{r['modal_price']}/{r['max_price']}"
       for r in T["mandi_prices"] if not num(r["min_price"]) <= num(r["modal_price"]) <= num(r["max_price"])])
check("price_sunday", "No price on a Sunday (the README says mandis are closed)",
      [f"{r['date']} {r['mandi']} {r['commodity']}" for r in T["mandi_prices"] if d(r["date"]).weekday() == 6])
gaps = []
for key, rows in series.items():
    days = sorted(d(r["date"]) for r in rows)
    want = [days[0] + timedelta(n) for n in range((days[-1] - days[0]).days + 1)]
    gaps += [f"{key[0]} {key[1]}: no row for {x} ({x:%a})" for x in want if x.weekday() != 6 and x not in days]
    if days[-1] < TODAY:
        gaps.append(f"{key[0]} {key[1]}: last row {days[-1]}, before today")
check("price_gaps", "Every mandi/crop series has a row for every working day up to today", gaps)

# ---- 6. ledger, loans, claims ---------------------------------------------------------------
broken = []
by_farmer = defaultdict(list)
for r in T["ledger"]:
    by_farmer[r["farmer_id"]].append(r)
for fid, rows in by_farmer.items():
    rows.sort(key=lambda r: (r["date"], r["txn_id"]))
    for prev, cur in zip(rows, rows[1:]):
        if abs(num(prev["member_account_balance_rs"]) + num(cur["amount_rs"]) - num(cur["member_account_balance_rs"])) > 0.5:
            broken.append(f"{fid} {cur['txn_id']}: {prev['member_account_balance_rs']} + {cur['amount_rs']} "
                          f"!= {cur['member_account_balance_rs']}")
check("ledger_balance", "Ledger running balance adds up for every farmer", broken)
check("ledger_future", "No ledger entry dated after now",
      [f"{r['txn_id']} {r['farmer_id']}: {r['date']}" for r in T["ledger"] if d(r["date"]) > TODAY])

loan_issues = []
for r in T["loans"]:
    due, days = d(r["next_due_date"]), int(num(r["days_overdue"]) or 0)
    if num(r["outstanding_rs"]) > num(r["sanctioned_limit_rs"]):
        loan_issues.append(f"{r['loan_id']}: outstanding {r['outstanding_rs']} above limit {r['sanctioned_limit_rs']}")
    if (r["status"] == "overdue") != (days > 0):
        loan_issues.append(f"{r['loan_id']}: status {r['status']} with days_overdue {days}")
    if r["status"] == "regular" and due and due < TODAY:
        loan_issues.append(f"{r['loan_id']}: regular, but next due date {due} has passed")
check("loans", "Loan status, days overdue, due date and limit agree", loan_issues)

farmer = {r["farmer_id"]: r for r in T["farmers"]}
claim_issues = []
for r in T["insurance_claims"]:
    crops = farmer.get(r["farmer_id"], {}).get("crops", "").split("|")
    if r["crop"] not in crops:
        claim_issues.append(f"{r['claim_id']}: crop {r['crop']} ({r['season']}) is not among "
                            f"{r['farmer_id']}'s recorded crops ({', '.join(crops)})")
    if r["status"] in ("approved", "paid") and not r["approved_amount_rs"]:
        claim_issues.append(f"{r['claim_id']}: {r['status']} with no approved amount")
    if r["status"] == "paid" and not r["paid_on"]:
        claim_issues.append(f"{r['claim_id']}: paid with no paid_on date")
    if r["status"] == "rejected" and not r["rejection_reason"]:
        claim_issues.append(f"{r['claim_id']}: rejected with no reason")
    if r["status"] in ("submitted", "under_survey") and r["approved_amount_rs"]:
        claim_issues.append(f"{r['claim_id']}: {r['status']} but already has an approved amount")
check("claims", "Claims: crop is one the farmer grows; amounts, dates and reasons match the status", claim_issues)

app_issues = [f"{r['application_id']}: {r['area_acres']} acres applied, {r['farmer_id']} has "
              f"{farmer[r['farmer_id']]['land_acres']}" for r in T["subsidy_applications"]
              if num(r["area_acres"]) > num(farmer[r["farmer_id"]]["land_acres"])]
check("applications", "No subsidy application for more land than the farmer has", app_issues)

# ---- 7. depots, cold storage ----------------------------------------------------------------
inv = []
for r in T["depot_inventory"]:
    qty = num(r["qty_available"])
    if qty == 0 and not r["next_restock_date"]:
        inv.append(f"{r['depot_id']} {r['item_name']}: out of stock, no restock date")
    if qty and qty > 0 and r["next_restock_date"]:
        inv.append(f"{r['depot_id']} {r['item_name']}: {qty:g} in stock but a restock date is set")
    if qty == 0 and d(r["next_restock_date"]) and d(r["next_restock_date"]) < TODAY:
        inv.append(f"{r['depot_id']} {r['item_name']}: restock date {r['next_restock_date']} has passed")
    if qty is not None and qty < 0:
        inv.append(f"{r['depot_id']} {r['item_name']}: negative stock {qty:g}")
check("inventory", "Depot stock: restock date set exactly when out of stock, and not in the past", inv)

served = {v.strip() for r in T["depots"] for v in r["villages_served"].split("|")}
check("depot_villages", "Every farmer's village is served by a depot",
      [f"{r['farmer_id']}: village {r['village']} ({r['district']})" for r in T["farmers"] if r["village"] not in served])

cs = []
for r in T["cold_storage"]:
    if not 0 <= num(r["free_quintal"]) <= num(r["capacity_quintal"]):
        cs.append(f"{r['facility_id']}: free {r['free_quintal']} of {r['capacity_quintal']}")
check("cold_storage", "Cold storage free space is between 0 and capacity", cs)
check("cold_storage_full", "Every cold store has free space",
      [f"{r['facility_id']} {r['name']} ({r['district']}): 0 quintals free" for r in T["cold_storage"]
       if num(r["free_quintal"]) == 0])

# ---- 8. safety reference tables -------------------------------------------------------------
status = {r["chemical"]: r["status"] for r in T["chemicals"]}
check("dose_for_unapproved", "No dose limit for a banned or restricted product",
      [f"{r['chemical']} on {r['crop']}: status {status.get(r['chemical'])}" for r in T["dose_limits"]
       if status.get(r["chemical"]) != "approved"])
pairs = defaultdict(list)
for r in T["dose_limits"]:
    pairs[(r["chemical"], r["crop"])].append(r)
LIMIT_COLS = ("max_dose_per_acre", "dose_unit", "water_litres_per_acre", "pre_harvest_interval_days",
              "max_sprays_per_season", "do_not_spray_if_rain_within_hours")
multi = [f"{c} on {crop}: {len(rows)} rows ({', '.join(r['target'] for r in rows)}); limits "
         + ("identical" if len({tuple(r[k] for k in LIMIT_COLS) for r in rows}) == 1 else "DIFFER")
         for (c, crop), rows in pairs.items() if len(rows) > 1]
check("dose_multi", "One dose row per product and crop", multi)
alias_owner = defaultdict(set)
for r in T["chemicals"]:
    for a in [r["chemical"]] + [x for x in r["aliases"].split("|") if x.strip()]:
        alias_owner[a.strip().lower()].add(r["chemical"])
check("aliases", "No alias names two different products",
      [f"'{a}' -> {', '.join(sorted(o))}" for a, o in alias_owner.items() if len(o) > 1])

# ---- 9. feeds -------------------------------------------------------------------------------
feed = json.loads((PACK / "feeds/prices_latest.json").read_text(encoding="utf-8"))
table_rows = {(r["date"], r["mandi"], r["commodity"]): r for r in T["mandi_prices"]}
latest = {k: max(rows, key=lambda r: r["date"]) for k, rows in series.items()}
feed_issues = []
for rec in feed["records"]:
    key = (rec["mandi"], rec["commodity"])
    same_day = table_rows.get((rec["date"], *key))
    if rec.get("stale_test") or d(rec["date"]) < TODAY:
        feed_issues.append(f"{key[0]} {key[1]}: feed record dated {rec['date']} (stale)")
    if same_day and int(num(same_day["modal_price"])) != int(rec["modal_price"]):
        feed_issues.append(f"{key[0]} {key[1]}: feed says modal {rec['modal_price']} on {rec['date']}, "
                           f"the table says {same_day['modal_price']} for that day "
                           f"(the table's {latest[key]['date']} row has {latest[key]['modal_price']})")
check("price_feed", "The price feed is fresh and agrees with the price table", feed_issues)

weather = []
for f in sorted((PACK / "feeds/weather").glob("*.json")):
    w = json.loads(f.read_text(encoding="utf-8"))
    days = w.get("daily") or w.get("forecast") or []
    hourly = [x["date"] for x in days if x.get("hourly_rain_probability_pct")]
    if hourly:
        weather.append(f"{f.stem}: 3-hourly rain blocks only for {', '.join(hourly)}; daily values elsewhere")
check("weather_hourly", "Weather feeds give the hours around a spray (the policy's 6-hour rain rule)",
      weather if weather else [])

# ---- 10. documents --------------------------------------------------------------------------
manifest = list(csv.DictReader(open(PACK / "knowledge/manifest.csv", encoding="utf-8-sig")))
doc_issues = [f"manifest lists {m['path']}, file missing" for m in manifest
              if not (PACK / "knowledge" / m["path"]).exists() and not (PACK / m["path"]).exists()]
listed = {Path(m["path"]).name for m in manifest}
doc_issues += [f"{p.relative_to(PACK)} is not in the manifest" for p in (PACK / "knowledge").rglob("*")
               if p.is_file() and p.name != "manifest.csv" and p.name not in listed]
check("manifest", "Every document is in the manifest and every manifest entry exists", doc_issues)
check("superseded", "No superseded document in the knowledge base",
      [f"{m['path']}: superseded by {m['superseded_by']}" for m in manifest if m.get("superseded_by")])
crops_with_guide = {m.get("crop", "") for m in manifest if m.get("domain") == "crop_health"}
grown = Counter(c for r in T["farmers"] for c in r["crops"].split("|"))
check("guide_coverage", "Every crop the members grow has a crop-health guide",
      [f"{c}: grown by {n} members, no crop-health guide" for c, n in sorted(grown.items())
       if c not in crops_with_guide])


# ---- report ---------------------------------------------------------------------------------

# How the system handles each problem. Written after reading the code path named; a check that
# finds something new gets "not handled yet" until someone decides.
HANDLING = {
    "readme_counts": "No effect. Ingestion counts the rows in each file and records the count in "
                     "`kv.ingest_log`; nothing relies on the README's number. (The README's 14 seems to "
                     "include the header line.)",
    "delivered_future": "Loaded as supplied (the data is not changed). The orders agent adds \"this delivery "
                        "date is after the data date\" to the answer ([orders.py](../kisanvaani/agents/orders.py), "
                        "the `future` text), so the farmer sees the date is doubtful.",
    "orders_late": "Not an error in the data, but the farmer must be told. The orders agent says the order is past "
                   "its expected date and to contact the field officer, citing the Input Ordering Policy §6 "
                   "Complaints ([orders.py](../kisanvaani/agents/orders.py), the `late` text). No delay reason is "
                   "invented when the row has none.",
    "cold_storage_full": "The supply chain agent names the full store and lists stores in the same district with "
                         "space for the same crop (Cold Storage Booking Policy rule 5); it never confirms a booking "
                         "(rule 7). The sell-or-store agent skips stores with no space and quotes the cheapest store "
                         "with space in the farmer's district (C01, ₹125, for F0014 in Niphad).",
    "dose_multi": "No conflict: both rows give the same limits. The safety layer uses the row whose pest the "
                  "question names, else the first row ([safety.py](../kisanvaani/safety.py), `_pick_row`); a dose is "
                  "checked against every row for that product and crop, so if two rows ever differed the lower "
                  "limit would apply.",
    "price_feed": "Prices are answered from the cooperative's `mandi_prices` table. When the live feed for the same "
                  "mandi and crop is stale, the market agent adds a caveat (feed date, age in days, \"check at the "
                  "mandi before you sell\") and cites the feed record ([market.py](../kisanvaani/agents/market.py), "
                  "`_stale_feed`; eval Q007). The feed's numbers are never presented as today's price.",
    "weather_hourly": "The spraying check uses the 3-hourly blocks where they exist (Nashik, 2 Dec) and the daily "
                      "rain probability elsewhere, so any day with ≥ 50% gets the warning "
                      "([weather.py](../kisanvaani/weather.py)). A day below 50% could still have a wetter 6-hour "
                      "window; this is listed as a known limitation.",
    "superseded": "The 2025 circular is OCR'd and indexed but marked `is_current=False` (from the manifest's "
                  "`superseded_by` and `schemes.csv`). Search never returns it unless asked explicitly; the schemes "
                  "agent quotes it only when the farmer asks about 2025, labelled as superseded.",
    "guide_coverage": "The pack has crop-health guides for cotton, paddy and soybean only. A pest or disease question "
                      "about any other crop is handed to an expert with a ticket instead of being answered "
                      "(eval Q039, turmeric); fertiliser questions for a crop with no guide (wheat) also go to an "
                      "expert. Prices, storage and finance for these crops are unaffected.",
}

# Problems found by reading, not by a check above.
MANUAL = [
    ("Hindi and Marathi PDFs: heading text has no spaces",
     "PyMuPDF extracts body text correctly, but headings come out joined (\"सोयाबीनफसलमार्गदर्शिका\") and some end "
     "with a repeated letter (\"गेरुआरोगग\"). pypdf was worse (garbled body text).",
     "Only the section labels in citations are affected; retrieval uses the body text and works across languages "
     "(Tamil question → Hindi soybean guide, eval Q032)."),
    ("Scanned 2025 circular: OCR errors",
     "After preprocessing (300 dpi, median filter, threshold 150, Tesseract `--psm 4`; mean word confidence 90.7%) "
     "a few words remain wrong: \"2025/DRIP/G7\" for \"/07\", \"anc\" for \"and\", \"Area firnit\" for \"Area limit\". "
     "Every rate and amount (45%, 35%, ₹55,000, 5 acres) reads correctly.",
     "The document is superseded (above), so these errors cannot reach a current answer."),
    ("Claim CL0006: wheat in \"kharif 2026\"",
     "F0006 does grow wheat (the claims check above passes), but wheat is usually a rabi crop. This is general "
     "agronomy, not something any table in the pack states.",
     "Shown exactly as recorded. The system has no crop calendar in its data, and answers may only use the pack's "
     "data, so it does not judge seasons."),
    ("No weight-loss figure for storing onions",
     "The onion guide (§4) says the cost of storing is rent × months + weight loss, but `cold_storage.csv` has no "
     "weight-loss column.",
     "The sell-or-store agent gives the rent from the table and leaves weight loss to the guide's own wording; no "
     "percentage is invented."),
    ("Product names and dose values are fictional",
     "`chemicals.csv` and `dose_limits.csv` say so in `dataset_note` (\"FICTIONAL product names for training only\", "
     "\"FICTIONAL values\").",
     "Treated as the authoritative list anyway, as the brief intends: products not in `chemicals` are blocked as "
     "unknown, and a product/crop pair not in `dose_limits` is never recommended."),
]


def write_report() -> None:
    lines = ["# Data quality report", "",
             f"Generated by `python scripts/data_quality.py` from the data pack as supplied (read-only; the "
             f"database is not used). \"Now\" is the pack's fixed clock, 1 Dec 2026 21:30 IST.", "",
             f"**{len(findings) + len(clean)} automated checks: {len(clean)} found nothing, "
             f"{len(findings)} found problems.** {len(MANUAL)} more problems were found by reading the documents "
             "and comparing them with the tables.", "",
             "Policy for every problem: **the data is loaded as supplied and never corrected silently.** Where a "
             "problem matters to a farmer, the answer says so, or the question goes to a person.", "",
             "## Problems found by the checks", ""]
    for n, f in enumerate(findings, 1):
        lines += [f"### {n}. {f['title']} — {len(f['rows'])} found", ""]
        lines += [f"- {row}" for row in f["rows"][:10]]
        if len(f["rows"]) > 10:
            lines.append(f"- … and {len(f['rows']) - 10} more")
        lines += ["", f"**How the system handles it:** {HANDLING.get(f['key'], 'Not handled yet.')}", ""]
    lines += ["## Problems found by reading", ""]
    for n, (title, what, how) in enumerate(MANUAL, len(findings) + 1):
        lines += [f"### {n}. {title}", "", what, "", f"**How the system handles it:** {how}", ""]
    lines += ["## Checks that found nothing", ""] + [f"- {c}" for c in clean] + [""]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    for f in findings:
        print(f"[{f['key']}] {f['title']}: {len(f['rows'])}")
    print(f"{len(findings)} checks found problems, {len(clean)} passed")
    missing = [f["key"] for f in findings if f["key"] not in HANDLING]
    if missing:
        print("no handling written for:", ", ".join(missing))
    write_report()
    print("wrote", REPORT)
    sys.exit(1 if missing else 0)  # a new kind of problem must be looked at before the report is final
