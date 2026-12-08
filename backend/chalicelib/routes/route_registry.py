from chalicelib.routes.access import (
    ROUTE_ACCESS,
    build_admin_authorizer,
    validate_route_access,
)
from chalicelib.routes.admin import trigger_sync_handler, get_logs_handler
from chalicelib.routes.auth import get_auth_config_handler
from chalicelib.routes.skin_data import get_item_master_handler


def register_all_routes(app):
    """
    Registers every route with its access policy applied.

    Admin routes (see ROUTE_ACCESS in chalicelib.routes.access) carry the
    Cognito user pool authorizer, so API Gateway returns 401 for a
    missing/invalid token; their handlers additionally enforce the 'admin'
    group (403) via require_admin_group. ``validate_route_access`` then
    fails loudly if any route lacks a declared level.
    """
    admin_authorizer = build_admin_authorizer()

    @app.route('/events/sync', methods=['POST'], cors=True, authorizer=admin_authorizer)
    def trigger_sync():
        return trigger_sync_handler(app)

    @app.route('/logs', methods=['GET'], cors=True, authorizer=admin_authorizer)
    def get_logs():
        return get_logs_handler(app)

    @app.route('/config', methods=['GET'], cors=True)
    def get_config():
        return get_auth_config_handler()

    @app.route('/skin-data/items', methods=['GET'], cors=True)
    def get_items():
        return get_item_master_handler(app)

    validate_route_access(app)
