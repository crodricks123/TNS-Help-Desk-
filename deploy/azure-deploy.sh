#!/usr/bin/env bash
# Creates the Azure resources and deploys Issue Desk.
# Needs the Azure CLI (az) signed in: az login
#
#   RESOURCE_GROUP=rg-issuedesk APP_NAME=issuedesk-yourorg ALLOWED_EMAIL_DOMAIN=yourorg.org \
#   ADMIN_EMAILS=admin@yourorg.org SMTP_USER=... SMTP_PASSWORD=... \
#   ./deploy/azure-deploy.sh
#
# APP_NAME and DB_SERVER_NAME must be globally unique. Not yet run against a real subscription.
set -euo pipefail

: "${RESOURCE_GROUP:?Set RESOURCE_GROUP}"
: "${APP_NAME:?Set APP_NAME}"
: "${ALLOWED_EMAIL_DOMAIN:?Set ALLOWED_EMAIL_DOMAIN, for example yourorg.org}"
: "${ADMIN_EMAILS:?Set ADMIN_EMAILS, comma separated}"
: "${SMTP_USER:?Set SMTP_USER for password reset email}"
: "${SMTP_PASSWORD:?Set SMTP_PASSWORD to the Google app password}"

LOCATION="${LOCATION:-centralindia}"
PLAN_NAME="${PLAN_NAME:-${APP_NAME}-plan}"
DB_SERVER_NAME="${DB_SERVER_NAME:-${APP_NAME}-db}"
DB_NAME="${DB_NAME:-issuedesk}"
DB_ADMIN="${DB_ADMIN:-issueadmin}"
DB_PASSWORD="${DB_PASSWORD:-$(openssl rand -hex 16)Aa1}"

echo "1/7 Resource group"
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

echo "2/7 PostgreSQL Flexible Server (takes a few minutes)"
az postgres flexible-server create \
  --resource-group "$RESOURCE_GROUP" --name "$DB_SERVER_NAME" --location "$LOCATION" \
  --admin-user "$DB_ADMIN" --admin-password "$DB_PASSWORD" \
  --sku-name Standard_B1ms --tier Burstable --version 16 --storage-size 32 \
  --public-access Enabled --yes --output none
az postgres flexible-server db create \
  --resource-group "$RESOURCE_GROUP" --server-name "$DB_SERVER_NAME" --database-name "$DB_NAME" --output none

echo "3/7 App Service plan and web app"
az appservice plan create --name "$PLAN_NAME" --resource-group "$RESOURCE_GROUP" \
  --is-linux --sku B1 --output none
az webapp create --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" \
  --plan "$PLAN_NAME" --runtime "PYTHON:3.12" --output none

echo "3a/7 Restrict PostgreSQL access to this App Service"
APP_OUTBOUND_IPS="$(az webapp show --resource-group "$RESOURCE_GROUP" --name "$APP_NAME" \
  --query possibleOutboundIpAddresses --output tsv)"
if [[ -z "$APP_OUTBOUND_IPS" || "$APP_OUTBOUND_IPS" == "None" ]]; then
  echo "Could not determine App Service outbound IPs; refusing to continue with an unrestricted database." >&2
  exit 1
fi
IFS=',' read -r -a OUTBOUND_IPS <<< "$APP_OUTBOUND_IPS"
for index in "${!OUTBOUND_IPS[@]}"; do
  ip="${OUTBOUND_IPS[$index]}"
  ip="${ip//[[:space:]]/}"
  if [[ ! "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
    echo "Invalid App Service outbound IP returned by Azure: $ip" >&2
    exit 1
  fi
  az postgres flexible-server firewall-rule create \
    --resource-group "$RESOURCE_GROUP" --server-name "$DB_SERVER_NAME" \
    --name "appservice-${index}" --start-ip-address "$ip" --end-ip-address "$ip" --output none
done

az webapp config set --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" \
  --startup-file "gunicorn -k uvicorn.workers.UvicornWorker -w 2 -b 0.0.0.0:8000 app.main:app" --output none

echo "4/7 Configure app-managed authentication"
# Disable App Service Easy Auth so the application login and password reset routes are reachable.
az webapp auth update --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" --enabled false --output none
TMP_DIR="$(mktemp -d)"
TMP_ZIP=""
cleanup() {
  rm -f "$TMP_ZIP"
  rmdir "$TMP_DIR" 2>/dev/null || true
}
trap cleanup EXIT
echo "5/7 Application settings"
DATABASE_URL="postgresql+psycopg://${DB_ADMIN}:${DB_PASSWORD}@${DB_SERVER_NAME}.postgres.database.azure.com:5432/${DB_NAME}?sslmode=require"
az webapp config appsettings set --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" --output none --settings \
  AUTH_MODE=password \
  APP_ENV=production \
  ALLOWED_EMAIL_DOMAIN="$ALLOWED_EMAIL_DOMAIN" \
  ADMIN_EMAILS="$ADMIN_EMAILS" \
  APP_URL="https://${APP_NAME}.azurewebsites.net" \
  SMTP_HOST="${SMTP_HOST:-smtp.gmail.com}" \
  SMTP_PORT="${SMTP_PORT:-587}" \
  SMTP_USER="$SMTP_USER" \
  SMTP_PASSWORD="$SMTP_PASSWORD" \
  MAIL_SENDER="${MAIL_SENDER:-$SMTP_USER}" \
  RUN_BACKGROUND_WORKERS=0 \
  DB_POOL_SIZE=5 \
  DB_MAX_OVERFLOW=2 \
  CAPR_MODE=sequential \
  SLA_TARGETS_APPROVED=0 \
  AUTO_CLOSE_ENABLED=0 \
  DATABASE_URL="$DATABASE_URL" \
  SCM_DO_BUILD_DURING_DEPLOYMENT=true

echo "6/7 Package and deploy"
TMP_ZIP="${TMP_DIR}/issuedesk.zip"
zip -qr "$TMP_ZIP" app requirements.txt -x "*/__pycache__/*"
az webapp deploy --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" --src-path "$TMP_ZIP" --type zip --output none

echo "7/7 Done"
cat <<EOF

App address:   https://${APP_NAME}.azurewebsites.net
Database:      ${DB_SERVER_NAME}.postgres.database.azure.com (user ${DB_ADMIN})

Still to do by hand (see README, section "Azure setup"):
  - Optional: configure a separate Google Workspace notification mailbox. SMTP reset delivery is configured by the supplied SMTP environment variables.
  - Optional: custom domain such as issues.${ALLOWED_EMAIL_DOMAIN}.
EOF
