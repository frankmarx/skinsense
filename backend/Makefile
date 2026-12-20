.PHONY: replay-silver new-migration update-dev-database update-prod-database deploy-dev deploy-prod test-local test-local-stop

# Deploy a stage, then re-apply what Chalice doesn't manage:
# - API Gateway stage throttling (a chalice delete + redeploy drops it);
# - CORS headers on API Gateway's own 4XX/5XX responses (e.g. the Cognito
#   authorizer's 401), so the browser sees their status codes. Chalice
#   re-imports the API on every deploy, which resets these.
deploy-dev:
	chalice deploy --stage dev
	./venv/bin/python dev-scripts/apply-api-throttling.py --stage dev
	./venv/bin/python dev-scripts/apply-gateway-responses.py --stage dev

deploy-prod:
	chalice deploy --stage prod
	./venv/bin/python dev-scripts/apply-api-throttling.py --stage prod
	./venv/bin/python dev-scripts/apply-gateway-responses.py --stage prod

# Prompt for a message, then autogenerate a migration by comparing the
# models with the local test Postgres, rebuilt first from the migrations
# already in migrations/versions. Touches no Neon database: apply the result
# with update-dev-database. To redo a draft, delete its file and run this again.
new-migration:
	@printf "Migration message: "; read -r MSG; \
	if [ -z "$$MSG" ]; then echo "Error: message is required"; exit 1; fi; \
	dev-scripts/local-test-db.sh reset >/dev/null && \
	URL=$$(dev-scripts/local-test-db.sh start) && \
	DB_URL="$$URL" ./venv/bin/alembic revision --autogenerate -m "$$MSG"

# Apply the newest migration revision to the DEV database (URL from the dev
# secret via chalicelib.utils.config.get_db_url; a DB_URL in .env overrides
# it). Asks for confirmation first. Applies existing migrations only; it
# never generates one.
update-dev-database: export SECRETS_SECRET_NAME = skinsense/dev/config
update-dev-database:
	@DEV_HOST=$$(./venv/bin/python -c "from chalicelib.utils.config import get_db_url; print(get_db_url().split('@')[1])"); \
	echo "Target: DEV ($$DEV_HOST)"; \
	printf "Apply the newest migration to dev? [y/N]: "; read -r CONFIRM; \
	if [ "$$CONFIRM" != "y" ] && [ "$$CONFIRM" != "Y" ]; then echo "Aborted."; exit 1; fi; \
	./venv/bin/alembic upgrade head && \
	./venv/bin/alembic current

# Apply the newest migration revision to the PRODUCTION database
# (URL resolved from the production secret via
# chalicelib.utils.config.get_db_url; a DB_URL in .env overrides it).
# Asks for confirmation first.
update-prod-database: export SECRETS_SECRET_NAME = skinsense/production/config
update-prod-database:
	@PROD_HOST=$$(./venv/bin/python -c "from chalicelib.utils.config import get_db_url; print(get_db_url().split('@')[1])"); \
	echo "Target: PRODUCTION ($$PROD_HOST)"; \
	printf "Apply the newest migration to production? [y/N]: "; read -r CONFIRM; \
	if [ "$$CONFIRM" != "y" ] && [ "$$CONFIRM" != "Y" ]; then echo "Aborted."; exit 1; fi; \
	./venv/bin/alembic upgrade head && \
	./venv/bin/alembic current

# Re-run one job's silver_transform from a bronze object in S3, without
# the queue or a deploy (dev-scripts/replay_silver.py). ENV is local, dev or
# prod; OP is the job's bronze_load operation ID; PARAMS is optional
# ("--param key=value ...").
# make replay-silver ENV=local JOB=skinport_item_master OP=<op_id>
replay-silver:
	@if [ -z "$(ENV)" ] || [ -z "$(JOB)" ] || [ -z "$(OP)" ]; then \
		echo "Usage: make replay-silver ENV=local|dev|prod JOB=<job> OP=<bronze op_id> [PARAMS='--param k=v']"; exit 1; fi
	@./venv/bin/python dev-scripts/replay_silver.py --env $(ENV) --job $(JOB) --op-id $(OP) $(PARAMS)

# Run the whole suite (except live API tests) against a throwaway local
# Postgres built from the migrations. No Neon or AWS needed.
# Extra pytest args: make test-local ARGS='-k item_master'
test-local:
	@URL=$$(dev-scripts/local-test-db.sh start) && \
	TEST_DB_URL="$$URL" AWS_DEFAULT_REGION=$${AWS_DEFAULT_REGION:-us-east-1} \
	./venv/bin/python -m pytest chalicelib/tests -m "not live" $(ARGS)

test-local-stop:
	@dev-scripts/local-test-db.sh stop
