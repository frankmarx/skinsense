from chalice import Response
from chalicelib.routes.skin_data import PUBLIC_CACHE_CONTROL
from chalicelib.utils.config import get_cognito_client_id, get_cognito_user_pool_id

def get_auth_config_handler():
    """
    Public endpoint returning the frontend auth config (Cognito IDs are
    public identifiers). Cacheable for one minute like other public GETs.
    """
    return Response(
        body={
            "cognito_client_id": get_cognito_client_id(),
            "cognito_user_pool_id": get_cognito_user_pool_id(),
        },
        status_code=200,
        headers={
            "Content-Type": "application/json",
            "Cache-Control": PUBLIC_CACHE_CONTROL,
        }
    )
