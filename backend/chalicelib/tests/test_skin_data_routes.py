"""
Tests for the skin data routes. The lookup tests that read item_master
seed and assert only on rows they own (no table creation or truncation).

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_skin_data_routes.py -v
"""
import json
import uuid
from types import SimpleNamespace

import pytest

from chalicelib.models import ItemMaster
from chalicelib.routes.skin_data import MAX_LOOKUP_NAMES, lookup_items_handler

SIGNED_IN = {'authorizer': {'claims': {'sub': 'user-123'}}}


def _lookup(body):
    """Calls the lookup handler as a signed-in user with ``body`` (any JSON value)."""
    raw = json.dumps(body).encode()
    request = SimpleNamespace(context=SIGNED_IN, raw_body=raw, json_body=body)
    return lookup_items_handler(SimpleNamespace(current_request=request))


@pytest.mark.parametrize('body', [
    [],
    {},
    {'names': 'AK-47 | Redline (Field-Tested)'},
    {'names': ['']},
    {'names': [1]},
    {'names': [f'Item {i}' for i in range(MAX_LOOKUP_NAMES + 1)]},
])
def test_lookup_rejects_bad_bodies(body):
    assert _lookup(body).status_code == 400


def test_lookup_with_no_names_returns_nothing():
    response = _lookup({'names': []})
    assert response.status_code == 200
    assert response.body == {'items': []}


def test_lookup_returns_only_the_named_items(db_session):
    suffix = uuid.uuid4().hex[:8]
    wanted = f"AK-47 | Lookup Test {suffix} (Field-Tested)"
    other = f"AK-47 | Lookup Other {suffix} (Field-Tested)"
    rows = [
        ItemMaster(
            item_id=uuid.uuid4(), full_name=name, item_type="Rifle",
            base_item="AK-47", wear="Field-Tested",
            ins_op_id=uuid.uuid4(), upd_op_id=uuid.uuid4(),
        )
        for name in (wanted, other)
    ]
    db_session.add_all(rows)
    db_session.commit()
    try:
        missing = f"AK-47 | Lookup Missing {suffix} (Field-Tested)"
        response = _lookup({'names': [wanted, wanted, missing]})
        assert response.status_code == 200
        items = response.body['items']
        assert [item['full_name'] for item in items] == [wanted]
        assert items[0]['item_id'] == str(rows[0].item_id)
    finally:
        for row in rows:
            db_session.delete(row)
        db_session.commit()
