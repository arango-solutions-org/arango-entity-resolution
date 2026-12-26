"""Which streets address blocking treats as one, on a real server.

Both faults this pins lived in how AQL reads the query, so a fake database could
not show them: lower-case letters were deleted, and so were spaces.
"""

from __future__ import annotations

import uuid

import pytest

from entity_resolution.services.address_er_service import AddressERService

STREETS = {
    "title": "100 Main Street",
    "lower": "100 main street",
    "spaced": " 100  MAIN\tSTREET. ",
    "maple": "100 Maple Square",
    "one": "1 23RD ST",
    "twelve": "12 3RD ST",
    "sussex": "5 Sussex Ross",
    "uex": "5 uex Ro",
}


@pytest.fixture
def addresses(db_connection):
    name = f"addr_{uuid.uuid4().hex[:8]}"
    db_connection.create_collection(name).insert_many([
        {"_key": key, "street": street, "city": "Boston", "state": "MA", "postal_code": "02101"}
        for key, street in STREETS.items()
    ])
    yield name
    db_connection.delete_collection(name)


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["single_query", "shard_parallel"])
def test_only_spellings_of_one_street_share_a_block(db_connection, addresses, mode):
    service = AddressERService(
        db=db_connection,
        collection=addresses,
        field_mapping={f: f for f in ("street", "city", "state", "postal_code")},
        config={"blocking_mode": mode},
    )
    blocks, matched, _ = service._find_duplicate_addresses(max_block_size=100)

    assert {key: sorted(ids) for key, ids in blocks.items()} == {
        "100 MAIN STREET|BOSTON|MA|02101": [f"{addresses}/{k}" for k in ("lower", "spaced", "title")],
    }
    assert matched == 3
