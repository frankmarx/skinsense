from chalice import Response
from chalicelib.utils.config import get_cognito_client_id, get_cognito_user_pool_id

# Public GET responses are cacheable for one minute.
PUBLIC_CACHE_CONTROL = 'public, max-age=60'


def get_auth_config_handler():
    """
    Public endpoint returning the frontend auth config (Cognito IDs are
    public identifiers). The only public route: the login page needs it
    before anyone is signed in. Cacheable for one minute like other public GETs.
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
