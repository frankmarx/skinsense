"""
Tests for the route access policy: every route is registered with the
authorizer its ROUTE_ACCESS level needs, and user routes reject requests
without a signed-in user's claims.
"""
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from chalice import Chalice

from chalicelib.routes import access
from chalicelib.routes.route_registry import register_all_routes
from chalicelib.routes.skin_data import get_item_master_handler, lookup_items_handler


def _items_app(context, query_params=None):
    request = SimpleNamespace(context=context, query_params=query_params)
    return SimpleNamespace(current_request=request)


@pytest.fixture
def cognito_env(monkeypatch):
    monkeypatch.setenv('COGNITO_USER_POOL_ID', 'us-east-1_testpool')
    monkeypatch.setenv('AWS_ACCOUNT_ID', '123456789012')


def test_only_config_is_public():
    public = sorted(route for route, level in access.ROUTE_ACCESS.items() if level == 'public')
    assert public == ['GET /config']


def test_every_registered_route_has_the_authorizer_its_level_needs(cognito_env):
    app = Chalice(app_name='route-access-test')
    register_all_routes(app)  # runs validate_route_access

    for path, methods in app.routes.items():
        for method, entry in methods.items():
            level = access.ROUTE_ACCESS[f"{method} {path}"]
            assert (entry.authorizer is not None) == (level in access.AUTHENTICATED_LEVELS), (method, path)


def test_validation_fails_for_a_user_route_without_an_authorizer():
    app = Chalice(app_name='route-access-test')

    @app.route('/open', methods=['GET'])
    def open_route():
        return {}

    with patch.dict(access.ROUTE_ACCESS, {'GET /open': 'user'}, clear=True):
        with pytest.raises(RuntimeError, match="authorizer doesn't match"):
            access.validate_route_access(app)


def test_validation_fails_for_a_public_route_with_an_authorizer(cognito_env):
    app = Chalice(app_name='route-access-test')
    authorizer = access.build_cognito_authorizer()

    @app.route('/closed', methods=['GET'], authorizer=authorizer)
    def closed_route():
        return {}

    with patch.dict(access.ROUTE_ACCESS, {'GET /closed': 'public'}, clear=True):
        with pytest.raises(RuntimeError, match="authorizer doesn't match"):
            access.validate_route_access(app)


@pytest.mark.parametrize('context', [None, {}, {'authorizer': {'claims': {}}}])
def test_items_rejects_requests_without_a_signed_in_user(context):
    response = get_item_master_handler(_items_app(context))
    assert response.status_code == 401


def test_items_lets_a_signed_in_user_through():
    # An invalid limit is rejected before any database access, so a 400
    # (not a 401) shows the request got past the sign-in check.
    context = {'authorizer': {'claims': {'sub': 'user-123'}}}
    response = get_item_master_handler(_items_app(context, {'limit': 'x'}))
    assert response.status_code == 400


@pytest.mark.parametrize('context', [None, {}, {'authorizer': {'claims': {}}}])
def test_lookup_rejects_requests_without_a_signed_in_user(context):
    request = SimpleNamespace(context=context, raw_body=b'{}', json_body={})
    response = lookup_items_handler(SimpleNamespace(current_request=request))
    assert response.status_code == 401


def test_lookup_lets_a_signed_in_user_through():
    # A body without names is rejected before any database access, so a 400
    # (not a 401) shows the request got past the sign-in check.
    context = {'authorizer': {'claims': {'sub': 'user-123'}}}
    request = SimpleNamespace(context=context, raw_body=b'{}', json_body={})
    response = lookup_items_handler(SimpleNamespace(current_request=request))
    assert response.status_code == 400
