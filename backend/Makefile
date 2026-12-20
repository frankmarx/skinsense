.PHONY: update-test-database update-dev-database update-prod-database deploy-dev deploy-prod test-local test-local-stop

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

# Prompt for a migration message, then autogenerate + apply a migration
# against the TEST branch database (DB_URL from chalicelib/tests/.env.test).
update-test-database:
	@printf "Migration message: "; read -r MSG; \
	if [ -z "$$MSG" ]; then echo "Error: message is required"; exit 1; fi; \
	TEST_URL=$$(sed -n 's/^DB_URL=//p' chalicelib/tests/.env.test); \
	if [ -z "$$TEST_URL" ]; then echo "Error: DB_URL not set in chalicelib/tests/.env.test"; exit 1; fi; \
	HOST=$$(echo "$$TEST_URL" | sed -E 's#.*@([^/?]+).*#\1#'); \
	echo "Target: TEST branch ($$HOST)"; \
	DB_URL="$$TEST_URL" ./venv/bin/alembic revision --autogenerate -m "$$MSG" && \
	DB_URL="$$TEST_URL" ./venv/bin/alembic upgrade head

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

# Run the whole suite (except live API tests) against a throwaway local
# Postgres built from the migrations. No Neon branch, AWS or .env.test needed.
# Extra pytest args: make test-local ARGS='-k item_master'
test-local:
	@URL=$$(dev-scripts/local-test-db.sh start) && \
	TEST_DB_URL="$$URL" AWS_DEFAULT_REGION=$${AWS_DEFAULT_REGION:-us-east-1} \
	./venv/bin/python -m pytest chalicelib/tests -m "not live" $(ARGS)

test-local-stop:
	@dev-scripts/local-test-db.sh stop
