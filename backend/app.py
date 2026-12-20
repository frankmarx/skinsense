import sys
import os
import logging
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from chalice import Chalice, CORSConfig
from dotenv import load_dotenv
import os

# 1. Load .env immediately
load_dotenv(os.path.join(os.path.dirname(__file__), '.env'), override=True)

# 2. Now import everything else. The app never creates or alters tables:
# the schema comes only from Alembic migrations (docs/development.md).
from chalicelib.orchestration.enqueue import register_schedules
from chalicelib.routes.route_registry import register_all_routes
from chalicelib.utils.config import (
    ALLOWED_ORIGIN_PLACEHOLDER,
    get_allowed_origin,
)

app = Chalice(app_name='skinsense-backend')

# Chalice only configures the app logger ('skinsense-backend', level ERROR);
# event handlers log to the 'chalice' logger, so configure it explicitly
# for INFO logs to reach CloudWatch
_chalice_logger = logging.getLogger('chalice')
_chalice_logger.setLevel(logging.INFO)
_chalice_logger.propagate = False
if not _chalice_logger.handlers:
    _chalice_logger.addHandler(logging.StreamHandler(sys.stdout))

# Per-stage CORS origin (ALLOWED_ORIGIN in .chalice/config.json): the single
# origin the API accepts browser requests from. No credentials — admin auth
# uses the Authorization header, not cookies.
_allowed_origin = get_allowed_origin()
if _allowed_origin == ALLOWED_ORIGIN_PLACEHOLDER:
    _chalice_logger.warning(
        "ALLOWED_ORIGIN is still the placeholder %r — every browser request "
        "to this API will fail CORS until it is set to the frontend's origin "
        "in .chalice/config.json for this stage. See README.md (Deployment).",
        ALLOWED_ORIGIN_PLACEHOLDER,
    )
app.api.cors = CORSConfig(
    allow_origin=_allowed_origin,
    allow_headers=['Content-Type', 'Authorization'],
)

# Register one EventBridge schedule per SCHEDULES entry. Each handler must be
# a module-level name here: Chalice's Lambda handler string is
# 'app.<function name>' (e.g. app.scheduler_once_daily).
globals().update(register_schedules(app))

from chalicelib.utils.config import get_sqs_queue_name
from chalicelib.orchestration.sqs_consumption import sqs_consumer_logic

@app.on_sqs_message(queue=get_sqs_queue_name(), batch_size=1, name='sqs-consumer')
def sqs_consumer(event):
    return sqs_consumer_logic(event)

# Register all routes
register_all_routes(app)
