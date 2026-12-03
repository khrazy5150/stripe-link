#!/usr/bin/env bash
set -euo pipefail

# Uploads deploy/cloudflare-custom-domain-worker.js as a Cloudflare Worker and binds it to a
# zone-wide route so it fronts BOTH tenant custom domains and the free platform-host stores
# ({label}.jbay.uk in prod, {label}.jbay.be in test). Run this once after the stripe-link stack
# is deployed, and again whenever the worker script changes.
#
# TWO ZONES: the same script serves both platform-hosting zones. Run it once per zone, passing
# that zone's id, e.g.:
#     CLOUDFLARE_ZONE_ID=<jbay.uk zone id> STACK_NAME=jb-stripe-link-stack-prod ENVIRONMENT=prod ./deploy/setup-cloudflare-custom-domain-worker.sh
#     CLOUDFLARE_ZONE_ID=<jbay.be zone id> STACK_NAME=jb-stripe-link-stack-dev  ENVIRONMENT=dev  ./deploy/setup-cloudflare-custom-domain-worker.sh
# The default `*/*` route matches every hostname in the zone; the worker passes RESERVED_HOSTS
# (apex, www, domains.) straight through and resolves everything else as a Site store. Prereq for
# the .be zone: move jbay.be onto the same Cloudflare account and clean up leftover stripe-cart
# subdomains (or add them to RESERVED_HOSTS). See plans/PLATFORM_HOSTNAME_SERVING.md.
#
# Requires: aws CLI (to read the API token secret + stack output), jq, curl.
# Requires: CLOUDFLARE_API_TOKEN_SECRET_ID pointing at the secret created by template.yaml
# (default matches the CloudflareApiTokenSecret resource name) already populated with a
# real Cloudflare API token (Zone:SSL and Certificates:Edit, Zone:Custom Hostname:Edit,
# Account:Workers Scripts:Edit, Zone:Workers Routes:Edit scopes).

STACK_NAME="${STACK_NAME:-jb-stripe-link-stack-dev}"
REGION="${AWS_REGION:-us-west-2}"
PROJECT_PREFIX="${PROJECT_PREFIX:-jb}"
ENVIRONMENT="${ENVIRONMENT:-dev}"
SECRET_ID="${CLOUDFLARE_API_TOKEN_SECRET_ID:-${PROJECT_PREFIX}-cloudflare-api-token-${ENVIRONMENT}}"
ZONE_ID="${CLOUDFLARE_ZONE_ID:?Set CLOUDFLARE_ZONE_ID to the Cloudflare zone used for custom domains}"
SCRIPT_NAME="${CLOUDFLARE_WORKER_SCRIPT_NAME:-${PROJECT_PREFIX}-custom-domain-router-${ENVIRONMENT}}"
SCRIPT_FILE="${CLOUDFLARE_WORKER_SCRIPT_FILE:-$(dirname "$0")/cloudflare-custom-domain-worker.js}"
ROUTE_PATTERN="${CLOUDFLARE_WORKER_ROUTE_PATTERN:-*/*}"

if [[ ! -f "$SCRIPT_FILE" ]]; then
  echo "Worker script not found: $SCRIPT_FILE" >&2
  exit 1
fi

echo "Looking up API base URL from stack $STACK_NAME..."
api_base_url="$(aws cloudformation describe-stacks \
  --region "$REGION" \
  --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='CustomApiUrl' || OutputKey=='ApiUrl'] | [0].OutputValue" \
  --output text)"

if [[ -z "$api_base_url" || "$api_base_url" == "None" ]]; then
  echo "Could not determine the stack's API base URL from CloudFormation outputs." >&2
  exit 1
fi
echo "Using API base URL: $api_base_url"

api_token="$(aws ssm get-parameter \
  --region "$REGION" \
  --name "/$SECRET_ID" \
  --with-decryption \
  --query Parameter.Value \
  --output text)"

if [[ -z "$api_token" || "$api_token" == "PLACEHOLDER-SET-VIA-put-secret-value" ]]; then
  echo "Cloudflare API token secret ($SECRET_ID) is not populated yet." >&2
  echo "Set it with: aws ssm put-parameter --region $REGION --name /$SECRET_ID --type SecureString --overwrite --value 'YOUR_TOKEN'" >&2
  exit 1
fi

account_id="$(curl -sS \
  -H "Authorization: Bearer $api_token" \
  -H "Content-Type: application/json" \
  "https://api.cloudflare.com/client/v4/zones/$ZONE_ID" \
  | jq -r '.result.account.id // empty')"

if [[ -z "$account_id" ]]; then
  echo "Unable to determine Cloudflare account id from zone $ZONE_ID" >&2
  exit 1
fi

worker_tmp="$(mktemp)"
trap 'rm -f "$worker_tmp"' EXIT
# The creator apex differs per environment (jbay.page vs test.jbay.page), so the apex guard is templated
# like the API base rather than hardcoded — a dev worker must not treat the prod apex as its own front door.
creator_host="${CREATOR_HOST:-$([[ "$ENVIRONMENT" == "prod" ]] && echo "jbay.page" || echo "test.jbay.page")}"
sed -e "s#https://REPLACE_WITH_PUBLIC_API_BASE_URL#${api_base_url}#" \
    -e "s#REPLACE_WITH_CREATOR_HOST#${creator_host}#" "$SCRIPT_FILE" > "$worker_tmp"

echo "Uploading Cloudflare Worker $SCRIPT_NAME..."
upload_response="$(curl -sS -X PUT \
  -H "Authorization: Bearer $api_token" \
  -H "Content-Type: application/javascript" \
  --data-binary "@$worker_tmp" \
  "https://api.cloudflare.com/client/v4/accounts/$account_id/workers/scripts/$SCRIPT_NAME")"
jq . <<<"$upload_response"
if [[ "$(jq -r '.success' <<<"$upload_response")" != "true" ]]; then
  echo "Cloudflare Worker upload failed" >&2
  exit 1
fi

echo "Ensuring Worker route $ROUTE_PATTERN..."
routes_json="$(curl -sS \
  -H "Authorization: Bearer $api_token" \
  -H "Content-Type: application/json" \
  "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/workers/routes")"

existing_route_id="$(jq -r --arg pattern "$ROUTE_PATTERN" --arg script "$SCRIPT_NAME" \
  '.result[]? | select(.pattern == $pattern and .script == $script) | .id' <<<"$routes_json" | head -n 1)"

if [[ -n "$existing_route_id" ]]; then
  echo "Worker route already exists: $existing_route_id"
else
  route_response="$(curl -sS -X POST \
    -H "Authorization: Bearer $api_token" \
    -H "Content-Type: application/json" \
    --data "$(jq -nc --arg pattern "$ROUTE_PATTERN" --arg script "$SCRIPT_NAME" '{pattern:$pattern, script:$script}')" \
    "https://api.cloudflare.com/client/v4/zones/$ZONE_ID/workers/routes")"
  jq . <<<"$route_response"
  if [[ "$(jq -r '.success' <<<"$route_response")" != "true" ]]; then
    echo "Cloudflare Worker route creation failed" >&2
    exit 1
  fi
fi

echo "Done. Tenants can CNAME their custom subdomain to the CustomDomainTargetHost, and free"
echo "platform-host stores on this zone now resolve through the worker (noindex-stamped)."
echo "Next: flip the app switch with  PLATFORM_SERVING_ENABLED=true ./deploy/deploy.sh ${ENVIRONMENT}  and re-publish a Site's pages."
