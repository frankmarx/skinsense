"""
Tests for the CSGO-API skin catalog job (csgo_api_parent_item_master),
run end to end through the SQS consumer with the API mocked.
"""
import uuid
from unittest.mock import patch

from chalicelib.storage.bronze_s3 import get_bronze
from chalicelib.tests.pipeline_test_utils import run_test_job


def _raw_skin(name: str, def_index: int, paint_index: int | None, phase: str | None = None) -> dict:
    """A skins.json record as served (paint_index is a string; extra fields ignored)."""
    return {
        "id": f"skin-{uuid.uuid4().hex[:12]}",
        "name": name,
        "weapon": {"id": "weapon_x", "weapon_id": def_index, "name": name.split(" | ")[0]},
        "pattern": {"id": "x", "name": name.split(" | ")[-1]},
        "min_float": 0.0,
        "max_float": 1.0,
        "paint_index": None if paint_index is None else str(paint_index),
        "phase": phase,
        "wears": [],
    }


def test_job_csgo_api_parent_item_master(db_session, mock_s3):
    """
    Bronze keeps the payload verbatim. Silver writes one parent per skin
    with its def_index (a Doppler's phases share one parent, a vanilla knife
    gets paint_index 0), adopts an existing parent that item_master created
    (sets its def_index, keeps its id and name), skips malformed, conflicting
    and duplicate records, and changes nothing on an identical rerun except
    a changed phase.
    """
    from chalicelib.models import ItemMaster, ParentItemMaster, ParentItemPaint

    suffix = uuid.uuid4().hex[:8]
    rifle, knife, doppler = f"AK-47 CAT {suffix}", f"Karambit CAT {suffix}", f"Doppler CAT {suffix}"
    existing_id = uuid.uuid4()
    op = uuid.uuid4()
    db_session.add(ParentItemMaster(parent_item_id=existing_id, name=f"{rifle} | Redline",
                                    base_item=rifle, finish="Redline", ins_op_id=op, upd_op_id=op))
    db_session.add(ItemMaster(item_id=uuid.uuid4(), full_name=f"{rifle} | Redline (Field-Tested)",
                              base_item=rifle, finish="Redline", wear="Field-Tested",
                              parent_item_id=existing_id, ins_op_id=op, upd_op_id=op))
    db_session.commit()

    payload = [
        _raw_skin(f"{rifle} | Redline", 7, 282),
        _raw_skin(f"★ {knife} | {doppler}", 507, 418, "Phase 1"),
        _raw_skin(f"★ {knife} | {doppler}", 507, 415, "Ruby"),
        _raw_skin(f"★ {knife}", 507, None),
        _raw_skin(f"★ {knife} | {doppler}", 508, 416, "Sapphire"),   # def_index conflict
        _raw_skin(f"★ {knife} | {doppler}", 507, 415, "Ruby"),       # duplicate
        {"name": f"{rifle} | Broken"},                                 # invalid
    ]
    bases = [rifle, knife]

    try:
        with patch('chalicelib.etl.csgo_api.parent_item_master.get_skins', return_value=payload):
            result, ops = run_test_job('csgo_api_parent_item_master')

        assert result['status'] == 'success', result['error_message']
        # 1 parent updated (def_index) + 2 inserted, 4 paint rows inserted.
        assert [(op.stage, op.status, op.record_count) for op in ops] == [
            ('extract', 'Completed', 7),
            ('bronze_load', 'Completed', 7),
            ('silver_transform', 'Completed', 7),
        ]
        assert ops[2].error_message == 'bad_rows=3 (def_index_conflict=1, duplicate=1, invalid=1)'
        bronze_op_id = ops[1].op_id
        assert get_bronze(f"s3://{mock_s3}/csgo_api/parent_item_master/{bronze_op_id}.json.gz") == payload

        parents = {
            (p.base_item, p.finish): p
            for p in db_session.query(ParentItemMaster).filter(ParentItemMaster.base_item.in_(bases))
        }
        assert {k: (p.name, p.def_index) for k, p in parents.items()} == {
            (rifle, "Redline"): (f"{rifle} | Redline", 7),
            (knife, doppler): (f"{knife} | {doppler}", 507),
            (knife, "Default"): (knife, 507),
        }
        assert parents[(rifle, "Redline")].parent_item_id == existing_id
        assert parents[(rifle, "Redline")].upd_op_id == bronze_op_id
        assert parents[(knife, doppler)].ins_op_id == bronze_op_id

        paints = {
            (r.parent_item_id, r.paint_index): r.phase
            for r in db_session.query(ParentItemPaint).filter(
                ParentItemPaint.parent_item_id.in_([p.parent_item_id for p in parents.values()]))
        }
        assert paints == {
            (existing_id, 282): None,
            (parents[(knife, doppler)].parent_item_id, 418): "Phase 1",
            (parents[(knife, doppler)].parent_item_id, 415): "Ruby",
            (parents[(knife, "Default")].parent_item_id, 0): None,
        }

        # Identical rerun: nothing changes. Then a renamed phase updates one row.
        with patch('chalicelib.etl.csgo_api.parent_item_master.get_skins', return_value=payload):
            rerun, _ = run_test_job('csgo_api_parent_item_master')
        assert rerun['stages']['silver_transform'] == 0
        payload[1]["phase"] = "Phase 1 renamed"
        with patch('chalicelib.etl.csgo_api.parent_item_master.get_skins', return_value=payload):
            changed, _ = run_test_job('csgo_api_parent_item_master')
        assert changed['stages']['silver_transform'] == 1
    finally:
        db_session.rollback()
        db_session.query(ItemMaster).filter(ItemMaster.base_item.in_(bases)).delete(synchronize_session=False)
        # Paint rows go with their parent (ON DELETE CASCADE).
        db_session.query(ParentItemMaster).filter(ParentItemMaster.base_item.in_(bases)).delete(
            synchronize_session=False)
        db_session.commit()
