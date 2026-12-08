"""Fictional company records from three source systems, for the demo.

A knowledge graph built from several systems holds the same company several
times, each system writing it its own way. The demo data reproduces that:

- a CRM writes names and addresses in full;
- billing abbreviates and upper-cases them;
- web sign-ups have typos, lower case, and sometimes no address.

Planted alongside the duplicates, so every Workbench page has something to show:

- **Look-alikes** (:data:`LOOKALIKES`): different companies in the same city with
  similar names. Most pairs score as matches and merge, so the demo has
  wrong clusters for a steward to split.
- **Singletons** (:data:`SINGLETONS`): companies that appear once.

Every name, address, phone number and domain is invented. Phone numbers use the
reserved 555-01xx range.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, List, Tuple

SOURCES = ("crm", "billing", "web")


@dataclass(frozen=True)
class _Company:
    name: str
    street: str
    city: str
    state: str
    postcode: str
    phone: str  # ten digits
    domain: str
    sources: Tuple[str, ...]


COMPANIES: Tuple[_Company, ...] = (
    _Company("Harbor Logistics Group", "410 Pier Avenue", "Seattle",
             "WA", "98121", "2065550142", "harborlogistics.example", SOURCES),
    _Company("Harbor Freight Partners", "88 Elliott Way", "Seattle",
             "WA", "98119", "2065550177", "harborfp.example", SOURCES),
    _Company("Cedar Ridge Health", "1200 Cedar Ridge Road", "Portland",
             "OR", "97205", "5035550110", "cedarridgehealth.example", ("crm", "billing")),
    _Company("Bluefin Analytics", "77 Water Street", "Boston",
             "MA", "02109", "6175550188", "bluefin.example", SOURCES),
    _Company("Bluefield Analytics Consulting", "15 State Street", "Boston",
             "MA", "02109", "6175550131", "bluefieldac.example", ("crm",)),
    _Company("Northgate Supply Co", "2300 Industrial Parkway", "Columbus",
             "OH", "43219", "6145550123", "northgatesupply.example", SOURCES),
    _Company("Silverline Energy", "900 Commerce Street", "Houston",
             "TX", "77002", "7135550199", "silverline-energy.example", ("crm", "billing")),
    _Company("Silverline Energy Services", "4100 Westheimer Road", "Houston",
             "TX", "77027", "7135550155", "slenergyservices.example", ("crm",)),
    _Company("Granite Peak Insurance", "500 Summit Boulevard", "Denver",
             "CO", "80202", "3035550166", "granitepeak.example", SOURCES),
    _Company("Meridian Foods", "3100 Market Street", "San Francisco",
             "CA", "94114", "4155550134", "meridianfoods.example", ("crm", "billing")),
    _Company("Ironwood Manufacturing", "65 Foundry Lane", "Pittsburgh",
             "PA", "15222", "4125550145", "ironwoodmfg.example", SOURCES),
    _Company("Lakeshore Credit Union", "220 Lakeshore Drive", "Chicago",
             "IL", "60611", "3125550178", "lakeshorecu.example", ("crm", "billing")),
    _Company("Lakeside Credit Partners", "1 North Wacker Drive", "Chicago",
             "IL", "60606", "3125550120", "lakesidecp.example", ("crm",)),
    _Company("Summit Ridge Software", "48 Innovation Way", "Austin",
             "TX", "78701", "5125550192", "summitridge.example", SOURCES),
    _Company("Copperleaf Dental", "730 Elm Street", "Denver",
             "CO", "80206", "3035550111", "copperleafdental.example", ("crm", "billing")),
    _Company("Brightwater Utilities", "1500 River Road", "Portland",
             "OR", "97214", "5035550120", "brightwater.example", ("crm", "billing")),
    _Company("Oakmont Legal Services", "19 Courthouse Square", "Columbus",
             "OH", "43215", "6145550187", "oakmontlegal.example", ("crm",)),
    _Company("Pinecrest Hotels", "600 Bayfront Drive", "San Francisco",
             "CA", "94111", "4155550162", "pinecresthotels.example", SOURCES),
)

#: Different companies that look alike: same city, similar names.
LOOKALIKES: Tuple[Tuple[str, str], ...] = (
    ("Harbor Logistics Group", "Harbor Freight Partners"),
    ("Bluefin Analytics", "Bluefield Analytics Consulting"),
    ("Silverline Energy", "Silverline Energy Services"),
    ("Lakeshore Credit Union", "Lakeside Credit Partners"),
)

#: Companies that appear once, from web sign-ups: (name, city, state, phone).
SINGLETONS: Tuple[Tuple[str, str, str, str], ...] = (
    ("Tidewater Books", "Seattle", "WA", "2065550101"),
    ("Redfern Cycling", "Portland", "OR", "5035550102"),
    ("Kestrel Aviation", "Houston", "TX", "7135550103"),
    ("Marigold Florists", "Austin", "TX", "5125550104"),
)

_NAME_ABBREVIATIONS = {
    "Group": "Grp", "Co": "Co.", "Services": "Svcs", "Manufacturing": "Mfg",
    "Insurance": "Ins.", "Software": "Software Inc", "Partners": "Ptnrs",
    "Analytics": "Analytics LLC",
}
_STREET_ABBREVIATIONS = {
    "Avenue": "Ave", "Street": "St", "Road": "Rd", "Boulevard": "Blvd", "Drive": "Dr",
    "Parkway": "Pkwy", "Lane": "Ln", "Way": "Wy", "Square": "Sq",
}


def _abbreviate(text: str, table: Dict[str, str]) -> str:
    return " ".join(table.get(word, word) for word in text.split())


def _typo(text: str, rng: random.Random) -> str:
    """Swap two adjacent letters inside a word, as a hurried typist would."""
    spots = [i for i in range(1, len(text) - 1) if text[i].isalpha() and text[i + 1].isalpha()]
    i = rng.choice(spots)
    return text[:i] + text[i + 1] + text[i] + text[i + 2:]


def _phone(digits: str, style: str) -> str:
    if style == "crm":
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    if style == "billing":
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return f"+1 {digits[:3]} {digits[3:6]} {digits[6:]}"


def _date(rng: random.Random) -> str:
    return f"2026-{rng.randint(1, 11):02d}-{rng.randint(1, 28):02d}"


def _as_seen_by(company: _Company, source: str, index: int, rng: random.Random) -> Dict[str, str]:
    record = {
        "source": source,
        "source_id": f"{source.upper()}-{1000 + index}",
        "city": company.city,
        "state": company.state,
        "updated_at": _date(rng),
    }
    if source == "crm":
        record.update(
            name=company.name, address=company.street, postcode=company.postcode,
            phone=_phone(company.phone, source), email=f"info@{company.domain}",
        )
    elif source == "billing":
        record.update(
            name=_abbreviate(company.name, _NAME_ABBREVIATIONS).upper(),
            address=_abbreviate(company.street, _STREET_ABBREVIATIONS).upper(),
            postcode=company.postcode, phone=_phone(company.phone, source),
            email=f"accounts@{company.domain}",
        )
    else:
        record.update(
            name=_typo(company.name, rng) if index % 2 else company.name.lower(),
            phone=_phone(company.phone, source), email=f"hello@{company.domain}",
            website=f"https://www.{company.domain}",
        )
        if index % 3:
            record["address"] = _abbreviate(company.street, _STREET_ABBREVIATIONS)
    return record


def _build(seed: int) -> List[Tuple[Dict[str, str], str]]:
    rng = random.Random(seed)
    rows: List[Tuple[Dict[str, str], str]] = []
    for c_index, company in enumerate(COMPANIES):
        for s_index, source in enumerate(company.sources):
            rows.append((_as_seen_by(company, source, c_index * 3 + s_index, rng), company.name))
    for i, (name, city, state, phone) in enumerate(SINGLETONS):
        record = {
            "source": "web", "source_id": f"WEB-{2000 + i}", "name": name, "city": city,
            "state": state, "phone": _phone(phone, "web"),
            "email": f"hello@{name.split()[0].lower()}.example", "updated_at": _date(rng),
        }
        rows.append((record, name))
    rng.shuffle(rows)
    for key, (record, _) in enumerate(rows, 1):
        record["_key"] = str(key)
    return rows


def demo_records(seed: int = 7) -> List[Dict[str, str]]:
    """The demo's source records. The same seed always gives the same records."""
    return [record for record, _ in _build(seed)]


def demo_ground_truth(seed: int = 7) -> Dict[str, str]:
    """Which company each record describes, by record ``_key``.

    Kept out of the records themselves, so the pipeline never sees it.
    """
    return {record["_key"]: company for record, company in _build(seed)}
