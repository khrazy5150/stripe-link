"""The platform config's public READ. There is deliberately no write.

`PUT /app-config/{config_key}` used to save the whole document for any signed-in tenant: no admin check, and
no caller (the dashboard only reads; deploy scripts and operators write DynamoDB directly). Once the document
held the support inbox and the sender addresses, that meant any tenant could redirect Junior Bay's support
mail to themselves. Removed 2026-12-06. Edit the table directly (docs/APP_CONFIG.md); a future admin screen
belongs in admin-site, behind an admin check, not here.
"""
from stripe_link.common import error_response, json_response, path_params, query_params
from stripe_link.repositories.documents import app_config_repository


def handler(event, context, repository=None):
    repository = repository or app_config_repository()
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    if method == "GET":
        return get_app_config(event, repository)
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def get_app_config(event, repository):
    config_key = str(path_params(event).get("config_key") or query_params(event).get("config_key") or "").strip()
    environment = str(query_params(event).get("environment") or "").strip()
    if not environment:
        environment = "global" if config_key == "app_config" else "dev"
    if not config_key:
        return error_response("config_key is required.", code="missing_config_key")
    config = repository.get(config_key, environment)
    if not config:
        return error_response("App config not found.", status_code=404, code="not_found")
    return json_response({"app_config": config})

