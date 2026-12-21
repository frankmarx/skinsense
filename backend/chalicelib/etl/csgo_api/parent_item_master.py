"""
Skin catalog into ``parent_item_master`` and ``parent_item_paint``: the
game's own IDs for every weapon, knife and glove skin, from CSGO-API's
skins.json (docs/integrations/csgo_api.md). Run manually after a CS2
update adds skins; not on a schedule. Bronze, lineage and stage order:
docs/flows/pipeline-run.md.

Each record is one skin and paint. Its name ("★ Karambit | Doppler") is
parsed like a market_hash_name (chalicelib.etl.shared.market_hash_name)
into base_item and finish, the same key item_master uses to find its
parent, so catalog parents and item_master skins meet on one row:

- one parent per (base_item, finish), upserted with ``def_index``
  (``weapon.weapon_id``); a new parent's name is built like
  link_parent_items builds it ("AK-47 | Redline", "Karambit");
- one paint row per record: (parent, ``paint_index``, ``phase``). A
  Doppler-style finish has several (one per phase); a vanilla knife has no
  paint_index and gets 0.

Parents for skins nobody lists yet are created too, so the catalog is
complete before item_master is. Nothing is deleted: a skin missing from a
later file keeps its rows.
"""
import logging
import uuid

from sqlalchemy import text

from chalicelib.connectors.csgo_api.client import get_skins
from chalicelib.connectors.csgo_api.schemas import Skin
from chalicelib.datasources import CSGO_API
from chalicelib.db import db_transaction
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.etl.shared.market_hash_name import NO_FINISH, parse_market_hash_name
from chalicelib.etl.shared.upsert import conditional_upsert
from chalicelib.models import ParentItemMaster, ParentItemPaint

logger = logging.getLogger('chalice')

# paint_index stored for a skin with no finish (vanilla knives).
NO_PAINT_INDEX = 0

# Parents in this load with no item_master rows yet.
_COUNT_UNLISTED = text("""
    SELECT count(*) FROM skinsense.parent_item_master p
    WHERE p.parent_item_id = ANY(CAST(:ids AS uuid[]))
      AND NOT EXISTS (
          SELECT 1 FROM skinsense.item_master im WHERE im.parent_item_id = p.parent_item_id
      )
""")

# Parents that item_master created but the catalog does not list.
_COUNT_UNCATALOGED = text("""
    SELECT count(*) FROM skinsense.parent_item_master WHERE def_index IS NULL
""")


class CsgoApiParentItemMasterETL(FeedETL):
    """CSGO-API skins.json -> bronze -> parent_item_master + parent_item_paint."""

    datasource = CSGO_API
    feed = 'parent_item_master'

    def extract(self) -> list[dict]:
        """Fetches skins.json. Returns the raw records exactly as served."""
        self.log("Extracting skins from CSGO-API skins.json")
        raw_skins = get_skins()
        self.log(f"Extracted {len(raw_skins)} skin record(s)")
        return raw_skins

    @db_transaction
    def silver_transform(self, op_id: str, db=None) -> int:
        """
        Upserts one parent per skin and one paint row per record in this
        operation's bronze object (see the module docstring). A parent's
        def_index and a paint row's phase are updated when they change;
        the parent's name is written on insert only.

        Bad rows are counted and noted on the operation as ``bad_rows=<n>
        (invalid=…, def_index_conflict=…, duplicate=…)``: records that fail
        the ``Skin`` schema; records whose def_index differs from an
        earlier record of the same skin; repeats of a (skin, paint_index)
        already read. All three are skipped.

        Returns:
            int: parent and paint rows inserted or updated.
        """
        op_uuid = uuid.UUID(str(op_id))
        records = self.read_bronze(op_id)

        invalid = conflict = duplicate = 0
        parents: dict[tuple[str, str], int] = {}
        paints: dict[tuple[str, str, int], str | None] = {}
        for record in records:
            try:
                skin = Skin(**record)
            except Exception as e:
                invalid += 1
                logger.warning("Skipping malformed CSGO-API skin record (operation %s): %s", op_id, e)
                continue
            base_item, finish, _, _, _ = parse_market_hash_name(skin.name)
            key = (base_item, finish)
            def_index = parents.setdefault(key, skin.weapon.weapon_id)
            if def_index != skin.weapon.weapon_id:
                conflict += 1
                logger.warning("Skipping %r: def_index %s, but an earlier record of this skin has %s.",
                               skin.name, skin.weapon.weapon_id, def_index)
                continue
            paint_index = NO_PAINT_INDEX if skin.paint_index is None else skin.paint_index
            if (*key, paint_index) in paints:
                duplicate += 1
                continue
            paints[(*key, paint_index)] = skin.phase

        logger.info(f"Read {len(records):,} records from bronze data; "
                    f"{len(parents):,} skins with {len(paints):,} paints.")

        parent_counts = conditional_upsert(
            db, ParentItemMaster,
            [
                {
                    'parent_item_id': uuid.uuid4(),
                    'name': base_item if finish == NO_FINISH else f"{base_item} | {finish}",
                    'base_item': base_item,
                    'finish': finish,
                    'def_index': def_index,
                    'ins_op_id': op_uuid,
                    'upd_op_id': op_uuid,
                }
                for (base_item, finish), def_index in parents.items()
            ],
            conflict_columns=['base_item', 'finish'],
            data_columns=['def_index'],
            step="Parent Item Upsert",
        )

        parent_ids = self._parent_ids(db, list(parents))
        paint_counts = conditional_upsert(
            db, ParentItemPaint,
            [
                {
                    'parent_item_id': parent_ids[(base_item, finish)],
                    'paint_index': paint_index,
                    'phase': phase,
                    'ins_op_id': op_uuid,
                    'upd_op_id': op_uuid,
                }
                for (base_item, finish, paint_index), phase in paints.items()
            ],
            conflict_columns=['parent_item_id', 'paint_index'],
            data_columns=['phase'],
            step="Parent Item Paint Upsert",
        )

        unlisted = db.execute(_COUNT_UNLISTED, {'ids': [str(i) for i in parent_ids.values()]}).scalar()
        uncataloged = db.execute(_COUNT_UNCATALOGED).scalar()
        logger.info(f"{unlisted:,} catalog skins have no items in item_master yet.")
        logger.info(f"{uncataloged:,} parents from item_master are not in the catalog.")

        self.note_bad_rows(invalid + conflict + duplicate,
                           {'invalid': invalid, 'def_index_conflict': conflict, 'duplicate': duplicate})
        return (parent_counts['inserted'] + parent_counts['updated']
                + paint_counts['inserted'] + paint_counts['updated'])

    @staticmethod
    def _parent_ids(db, keys: list[tuple[str, str]]) -> dict[tuple[str, str], uuid.UUID]:
        """parent_item_id for each (base_item, finish), all of which exist."""
        rows = db.execute(
            text("""
                SELECT p.base_item, p.finish, p.parent_item_id
                FROM skinsense.parent_item_master p
                JOIN unnest(CAST(:base_items AS text[]), CAST(:finishes AS text[])) AS k(base_item, finish)
                  ON p.base_item = k.base_item AND p.finish = k.finish
            """),
            {'base_items': [k[0] for k in keys], 'finishes': [k[1] for k in keys]},
        )
        return {(base_item, finish): parent_item_id for base_item, finish, parent_item_id in rows}
