"""Tests for the datasource registry (chalicelib.datasources)."""
import re

from chalicelib.datasources import DATASOURCES
from chalicelib.orchestration.definitions import JOB_DEFINITIONS


def test_ids_and_slugs_are_unique():
    ids = [ds.datasource_id for ds in DATASOURCES.values()]
    assert len(ids) == len(set(ids))
    assert all(slug == ds.slug for slug, ds in DATASOURCES.items())


def test_slugs_are_snake_case():
    assert all(re.fullmatch(r'[a-z][a-z0-9_]*', slug) for slug in DATASOURCES)


def test_every_job_names_a_registered_datasource():
    for job_name, definition in JOB_DEFINITIONS.items():
        assert definition.etl_cls.datasource in DATASOURCES.values(), job_name
