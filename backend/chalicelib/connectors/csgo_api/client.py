"""
Client for the CSGO-API skin catalog (https://github.com/ByMykel/CSGO-API):
the game's item data (items_game.txt plus translations) published as static
JSON on GitHub. No key, no rate limit beyond GitHub's raw file serving.
Docs: docs/integrations/csgo_api.md.
"""
from typing import List

import requests

from chalicelib.connectors import REQUEST_TIMEOUT

CSGO_API_BASE_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en"
CSGO_API_SKINS_URL = f"{CSGO_API_BASE_URL}/skins.json"


def get_skins() -> List[dict]:
    """
    Fetches every weapon, knife and glove skin (~2.2k records, ~5 MB).
    One record per skin and paint: a Doppler-style finish appears once per
    phase, each with its own ``paint_index``. Returns the parsed JSON
    unmodified.

    Raises:
        requests.HTTPError: On a non-2xx response.
        requests.RequestException: On connection failures.
    """
    response = requests.get(CSGO_API_SKINS_URL, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()
