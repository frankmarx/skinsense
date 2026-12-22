"""
Tests for GET /me, PATCH /me/settings and the account upsert. Each test uses its own random
Cognito sub and deletes the rows it created (no table creation or
truncation).

Run just this suite:
    make test-local ARGS='-k account'
"""
import uuid
from types import SimpleNamespace

import pytest

from chalicelib.models import Account
from chalicelib.routes.account import get_me_handler, update_settings_handler


def _get_me(claims):
    request = SimpleNamespace(context={'authorizer': {'claims': claims}})
    return get_me_handler(SimpleNamespace(current_request=request))


def _patch_settings(claims, body):
    request = SimpleNamespace(context={'authorizer': {'claims': claims}}, json_body=body)
    return update_settings_handler(SimpleNamespace(current_request=request))


@pytest.fixture
def sub(db_session):
    """A fresh Cognito sub; its account row is deleted after the test."""
    value = f'test-{uuid.uuid4()}'
    yield value
    db_session.query(Account).filter(Account.cognito_sub == value).delete()
    db_session.commit()


def test_me_without_claims_is_401():
    assert _get_me({}).status_code == 401


def test_me_without_email_is_400():
    assert _get_me({'sub': 'no-email-user'}).status_code == 400


def test_me_creates_the_account_on_first_call(db_session, sub):
    response = _get_me({'sub': sub, 'email': ' New.User@Example.com ', 'name': 'New User'})
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    assert response.body['email'] == 'new.user@example.com'
    assert response.body['name'] == 'New User'
    assert response.body['is_admin'] is False

    row = db_session.query(Account).filter(Account.cognito_sub == sub).one()
    assert str(row.account_id) == response.body['account_id']


def test_me_refreshes_the_profile_and_keeps_the_id(db_session, sub):
    first = _get_me({'sub': sub, 'email': 'a@example.com', 'name': 'Before'}).body
    again = _get_me({'sub': sub, 'email': 'a@example.com', 'name': 'Before'}).body
    row = db_session.query(Account).filter(Account.cognito_sub == sub).one()
    unchanged_at = row.updated_at

    changed = _get_me({'sub': sub, 'email': 'b@example.com', 'name': 'After'}).body
    db_session.expire_all()
    row = db_session.query(Account).filter(Account.cognito_sub == sub).one()

    assert first['account_id'] == again['account_id'] == changed['account_id']
    assert (row.email, row.name) == ('b@example.com', 'After')
    assert row.updated_at > unchanged_at
    assert row.created_at == unchanged_at  # the same-values call didn't touch it


def test_me_reports_admin_group(sub):
    claims = {'sub': sub, 'email': 'admin@example.com', 'cognito:groups': 'devs,admin'}
    assert _get_me(claims).body['is_admin'] is True


def test_settings_without_claims_is_401():
    assert _patch_settings({}, {'night_mode': True}).status_code == 401


@pytest.mark.parametrize('body', [
    None, [], {}, {'night_mode': 'yes'}, {'night_mode': None},
    {'email': True}, {'night_mode': True, 'email': 'x@example.com'},
])
def test_settings_rejects_a_bad_body(body):
    assert _patch_settings({'sub': 'bad-body-user'}, body).status_code == 400


def test_settings_without_an_account_is_404(sub):
    assert _patch_settings({'sub': sub}, {'night_mode': False}).status_code == 404


def test_settings_default_on_and_survive_the_next_visit(db_session, sub):
    claims = {'sub': sub, 'email': 'a@example.com', 'name': 'Before'}
    assert _get_me(claims).body['settings'] == {'night_mode': True, 'show_breakdown': True}
    updated_at = db_session.query(Account).filter(Account.cognito_sub == sub).one().updated_at

    night_off = {'night_mode': False, 'show_breakdown': True}
    saved = _patch_settings(claims, {'night_mode': False})
    assert (saved.status_code, saved.body) == (200, night_off)
    assert _get_me(claims).body['settings'] == night_off

    # Changing one setting leaves the other alone.
    both_off = {'night_mode': False, 'show_breakdown': False}
    assert _patch_settings(claims, {'show_breakdown': False}).body == both_off

    db_session.expire_all()
    row = db_session.query(Account).filter(Account.cognito_sub == sub).one()
    assert row.updated_at == updated_at  # settings are not a profile change
    assert _get_me({**claims, 'name': 'After'}).body['settings'] == both_off
