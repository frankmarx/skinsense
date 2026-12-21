from chalicelib.routes.access import (
    ROUTE_ACCESS,
    build_cognito_authorizer,
    validate_route_access,
)
from chalicelib.routes.account import get_me_handler, update_settings_handler
from chalicelib.routes.admin import (
    get_logs_handler,
    get_manager_logs_handler,
    trigger_sync_handler,
)
from chalicelib.routes.auth import get_auth_config_handler
from chalicelib.routes.skin_data import (
    get_item_master_handler,
    lookup_items_handler,
)


def register_all_routes(app):
    """
    Registers every route with its access policy applied.

    Admin and user routes (see ROUTE_ACCESS in chalicelib.routes.access)
    carry the Cognito user pool authorizer, so API Gateway returns 401 for
    a missing/invalid token. Admin handlers additionally enforce the
    'admin' group (403) via require_admin_group; user handlers check for a
    signed-in user via require_signed_in. Only GET /config is public: the
    login page needs it before anyone is signed in. ``validate_route_access``
    then fails loudly if any route lacks a declared level or the authorizer
    its level needs.
    """
    cognito_authorizer = build_cognito_authorizer()

    @app.route('/events/sync', methods=['POST'], cors=True, authorizer=cognito_authorizer)
    def trigger_sync():
        return trigger_sync_handler(app)

    @app.route('/logs', methods=['GET'], cors=True, authorizer=cognito_authorizer)
    def get_logs():
        return get_logs_handler(app)

    @app.route('/logs/managers/{manager_id}', methods=['GET'], cors=True, authorizer=cognito_authorizer)
    def get_manager_logs(manager_id):
        return get_manager_logs_handler(app, manager_id)

    @app.route('/config', methods=['GET'], cors=True)
    def get_config():
        return get_auth_config_handler()

    @app.route('/me', methods=['GET'], cors=True, authorizer=cognito_authorizer)
    def get_me():
        return get_me_handler(app)

    @app.route('/me/settings', methods=['PATCH'], cors=True, authorizer=cognito_authorizer)
    def update_settings():
        return update_settings_handler(app)

    @app.route('/skin-data/items', methods=['GET'], cors=True, authorizer=cognito_authorizer)
    def get_items():
        return get_item_master_handler(app)

    @app.route('/skin-data/items/lookup', methods=['POST'], cors=True, authorizer=cognito_authorizer)
    def lookup_items():
        return lookup_items_handler(app)

    validate_route_access(app)
