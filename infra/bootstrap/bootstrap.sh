#!/usr/bin/env bash
# The only manual step. Creates what the delivery pipeline needs before it can run for the first time.
# Safe to run again: everything is looked up first, and created only when it is missing.
#
#   az login
#   databricks auth login --host https://accounts.azuredatabricks.net --account-id <id> --profile lakehouse-account
#   cp infra/bootstrap/bootstrap.env.example infra/bootstrap/bootstrap.env    # and fill it in
#   infra/bootstrap/bootstrap.sh
#
# You need: Owner on the subscription, the right to create app registrations and groups in Entra ID,
# administrator of the Azure DevOps project, and Databricks account admin.
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Keeps Git Bash on Windows from rewriting ids that start with a slash.

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
source "$here/bootstrap.env"
: "${SUBSCRIPTION_ID:?}" "${LOCATION:?}" "${ALERT_EMAIL:?}" "${MONTHLY_BUDGET:?}" "${ADO_ORG:?}" "${ADO_PROJECT:?}"
: "${ADO_REPOSITORY:?}" "${DATABRICKS_ACCOUNT_ID:?}"

readonly NAME=lakehouse
readonly CONNECTION=azure-lakehouse   # Named in pipelines/azure-pipelines.yml.
readonly PIPELINE=azure-lakehouse     # Part of the identity the smoke test logs in with.
readonly ADO_URL=https://dev.azure.com/$ADO_ORG
readonly ADO_RESOURCE=499b84ac-1321-427f-aa17-267ca6975798 # Azure DevOps itself, the same in every tenant.
readonly SUBSCRIPTION=/subscriptions/$SUBSCRIPTION_ID

for tool in az databricks jq; do
  command -v "$tool" >/dev/null || { echo "Install $tool first." >&2; exit 1; }
done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
step() { printf '\n== %s\n' "$*"; }
# az and databricks are Windows programs under Git Bash, so hand them a path they understand.
file() { if command -v cygpath >/dev/null; then cygpath -m "$work/$1"; else echo "$work/$1"; fi; }
ado() { # ado <method> <path> [body-file]
  az rest --only-show-errors --resource "$ADO_RESOURCE" --method "$1" --url "$ADO_URL/$2" ${3:+--body "@$(file "$3")"} \
    --headers Content-Type=application/json
}
# Windows tools print carriage returns, which would end up inside ids.
clean() { tr -d '\r'; }

az account set --subscription "$SUBSCRIPTION_ID"
az config set extension.use_dynamic_install=yes_without_prompt --only-show-errors
tenant=$(az account show --query tenantId -o tsv | clean)

# ---------------------------------------------------------------------------------------------------------
step "Budget, before anything can cost money"
jq -n --argjson amount "$MONTHLY_BUDGET" --arg email "$ALERT_EMAIL" --arg start "$(date -u +%Y-%m-01T00:00:00Z)" '
  def at($p): { enabled: true, operator: "GreaterThanOrEqualTo", threshold: $p, contactEmails: [$email] };
  { properties: { category: "Cost", amount: $amount, timeGrain: "Monthly", timePeriod: { startDate: $start },
                  notifications: { half: at(50), most: at(80), all: at(100) } } }' >"$work/budget.json"
budget="https://management.azure.com$SUBSCRIPTION/providers/Microsoft.Consumption/budgets/lakehouse-total?api-version=2023-05-01"
az rest --method get --url "$budget" --output none 2>/dev/null ||
  az rest --method put --url "$budget" --body "@$(file budget.json)" --output none

# ---------------------------------------------------------------------------------------------------------
step "Deploy identity"
app_id=$(az ad app list --display-name "sp-$NAME-deploy" --query '[0].appId' -o tsv | clean)
[[ -n $app_id ]] || app_id=$(az ad app create --display-name "sp-$NAME-deploy" --query appId -o tsv | clean)
deploy_object_id=$(az ad sp list --filter "appId eq '$app_id'" --query '[0].id' -o tsv | clean)
[[ -n $deploy_object_id ]] || deploy_object_id=$(az ad sp create --id "$app_id" --query id -o tsv | clean)

sql_group="sql-admins-$NAME"
sql_group_id=$(az ad group list --display-name "$sql_group" --query '[0].id' -o tsv | clean)
[[ -n $sql_group_id ]] ||
  sql_group_id=$(az ad group create --display-name "$sql_group" --mail-nickname "$sql_group" --query id -o tsv | clean)
me=$(az ad signed-in-user show --query id -o tsv | clean)
for member in "$deploy_object_id" "$me"; do
  [[ $(az ad group member check --group "$sql_group_id" --member-id "$member" --query value -o tsv | clean) == true ]] ||
    az ad group member add --group "$sql_group_id" --member-id "$member"
done

# It may hand out only the three roles that infra/platform assigns, so it cannot make itself Owner.
roles="ba92f5b4-2d11-453d-a403-e96b0029c9fe, 4633458b-17de-408a-b874-0445c86b69e6, b86a8fe4-44ce-4948-aee5-eccb2c155cd7"
only() { echo "@$1[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {$roles}"; }
condition="((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR ($(only Request)))
 AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR ($(only Resource)))"

has_role() { # has_role <role> <scope>
  # A failed lookup prints nothing. That must not count as having the role.
  [[ $(az role assignment list --assignee "$deploy_object_id" --role "$1" --scope "$2" --query 'length(@)' -o tsv | clean) == [1-9]* ]]
}
assign() { # assign <role> <scope> [more arguments]
  local role=$1 scope=$2
  shift 2
  has_role "$role" "$scope" || az role assignment create --assignee-object-id "$deploy_object_id" \
    --assignee-principal-type ServicePrincipal --role "$role" --scope "$scope" --output none "$@"
}
assign Contributor "$SUBSCRIPTION"
assign "Role Based Access Control Administrator" "$SUBSCRIPTION" --condition "$condition" --condition-version 2.0

# ---------------------------------------------------------------------------------------------------------
step "Terraform state"
az provider register --namespace Microsoft.Storage --wait
az group create --name "rg-$NAME-state" --location "$LOCATION" --output none
state_account=$(az storage account list --resource-group "rg-$NAME-state" --query '[0].name' -o tsv | clean)
if [[ -z $state_account ]]; then
  state_account="st${NAME}state$(printf '%s' "$SUBSCRIPTION_ID" | sha256sum | cut -c1-6)"
  az storage account create --name "$state_account" --resource-group "rg-$NAME-state" --location "$LOCATION" \
    --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 --https-only true \
    --allow-blob-public-access false --allow-shared-key-access false --output none
fi
az storage account blob-service-properties update --account-name "$state_account" --resource-group "rg-$NAME-state" \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 30 --output none
az storage container-rm create --storage-account "$state_account" --resource-group "rg-$NAME-state" --name tfstate \
  --public-access off --output none
assign "Storage Blob Data Contributor" "$SUBSCRIPTION/resourceGroups/rg-$NAME-state/providers/Microsoft.Storage/storageAccounts/$state_account"

# ---------------------------------------------------------------------------------------------------------
step "Azure DevOps service connection, with no secret"
az devops configure --defaults organization="$ADO_URL" project="$ADO_PROJECT"
project_id=$(az devops project show --project "$ADO_PROJECT" --query id -o tsv | clean)

connection_id=$(az devops service-endpoint list --query "[?name=='$CONNECTION'].id | [0]" -o tsv | clean)
if [[ -z $connection_id ]]; then
  jq -n --arg name "$CONNECTION" --arg sub "$SUBSCRIPTION_ID" --arg tenant "$tenant" --arg app "$app_id" \
    --arg project_id "$project_id" --arg project "$ADO_PROJECT" '
    { name: $name, type: "AzureRM", url: "https://management.azure.com/", isShared: false, isReady: true,
      data: { subscriptionId: $sub, subscriptionName: "lakehouse", environment: "AzureCloud",
              scopeLevel: "Subscription", creationMode: "Manual" },
      authorization: { scheme: "WorkloadIdentityFederation", parameters: { tenantid: $tenant, serviceprincipalid: $app } },
      serviceEndpointProjectReferences: [{ name: $name, projectReference: { id: $project_id, name: $project } }] }' \
    >"$work/connection.json"
  connection_id=$(az devops service-endpoint create --service-endpoint-configuration "$(file connection.json)" \
    --query id -o tsv | clean)
fi
az devops service-endpoint update --id "$connection_id" --enable-for-all true --output none

# Azure DevOps decides the issuer and subject, so read them back and trust exactly those.
if [[ $(az ad app federated-credential list --id "$app_id" --query "length([?name=='azure-devops'])" -o tsv | clean) == 0 ]]; then
  az devops service-endpoint show --id "$connection_id" --query authorization.parameters -o json |
    jq '{ name: "azure-devops", issuer: .workloadIdentityFederationIssuer, subject: .workloadIdentityFederationSubject,
          audiences: ["api://AzureADTokenExchange"] }' >"$work/credential.json"
  az ad app federated-credential create --id "$app_id" --parameters "@$(file credential.json)" --output none
fi

# ---------------------------------------------------------------------------------------------------------
step "Databricks groups and service principals"
dbx() { databricks account "$@" --profile lakehouse-account --output json; }

group_id() { dbx groups list --filter "displayName eq \"$1\"" | jq -r '.[0].id // empty' | clean; }
for group in lakehouse-engineers lakehouse-analysts lakehouse-readers; do
  [[ -n $(group_id "$group") ]] || dbx groups create --display-name "$group" >/dev/null
done

principal() { # principal <display-name> [application-id] -> "<id> <application-id>"
  local found
  found=$(dbx service-principals list --filter "displayName eq \"$1\"" | jq -c '.[0] // empty')
  [[ -n $found ]] || found=$(dbx service-principals create --display-name "$1" ${2:+--application-id "$2"} --active)
  jq -r '"\(.id) \(.applicationId)"' <<<"$found" | clean
}
read -r deploy_dbx_id _ < <(principal "$NAME-deploy" "$app_id")
read -r _ job_app_id < <(principal "$NAME-job")
read -r smoke_dbx_id smoke_app_id < <(principal "$NAME-smoke")

join_group() { # join_group <principal-id> <group>
  dbx groups patch "$(group_id "$2")" --json "$(jq -n --arg id "$1" '
    { schemas: ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
      Operations: [{ op: "add", path: "members", value: [{ value: $id }] }] }')" >/dev/null
}
join_group "$deploy_dbx_id" lakehouse-engineers # To read what the job wrote, in the smoke test.
join_group "$smoke_dbx_id" lakehouse-readers

# Who may deploy a job that runs as the job principal. This is a new principal, so there are no other rules to keep.
rules="accounts/$DATABRICKS_ACCOUNT_ID/servicePrincipals/$job_app_id/ruleSets/default"
etag=$(dbx access-control get-rule-set "$rules" "" | jq -r .etag | clean)
dbx access-control update-rule-set --json "$(jq -n --arg name "$rules" --arg etag "$etag" --arg deploy "$app_id" '
  { name: $name, rule_set: { name: $name, etag: $etag, grant_rules: [
    { role: "roles/servicePrincipal.user", principals: ["servicePrincipals/\($deploy)", "groups/lakehouse-engineers"] }] } }')" >/dev/null

# The smoke test logs in as a reader with the token Azure DevOps gives this one pipeline.
org_id=$(az rest --resource "$ADO_RESOURCE" --method get --url "$ADO_URL/_apis/connectionData" --query instanceId -o tsv | clean)
if [[ $(dbx service-principal-federation-policy list "$smoke_dbx_id" | jq length) == 0 ]]; then
  dbx service-principal-federation-policy create "$smoke_dbx_id" --json "$(jq -n --arg org "$org_id" \
    --arg subject "p://$ADO_ORG/$ADO_PROJECT/$PIPELINE" '
    { oidc_policy: { issuer: "https://vstoken.dev.azure.com/\($org)", audiences: ["api://AzureADTokenExchange"],
                     subject: $subject } }')" >/dev/null
fi

# ---------------------------------------------------------------------------------------------------------
step "Azure DevOps variables, environments and pipelines"
variables=(
  "SERVICE_CONNECTION_ID=$connection_id" "DEPLOY_CLIENT_ID=$app_id" "TENANT_ID=$tenant" "SUBSCRIPTION_ID=$SUBSCRIPTION_ID"
  "STATE_ACCOUNT=$state_account" "SQL_ADMIN_GROUP=$sql_group" "SQL_ADMIN_GROUP_ID=$sql_group_id"
  "ALERT_EMAIL=$ALERT_EMAIL" "JOB_PRINCIPAL=$job_app_id" "SMOKE_PRINCIPAL=$smoke_app_id"
)
old_group=$(az pipelines variable-group list --group-name "$NAME" --query '[0].id' -o tsv | clean)
[[ -z $old_group ]] || az pipelines variable-group delete --group-id "$old_group" --yes
az pipelines variable-group create --name "$NAME" --authorize true --variables "${variables[@]}" --output none

for env in dev prod; do
  environment=$(ado get "$ADO_PROJECT/_apis/distributedtask/environments?name=$NAME-$env&api-version=7.1" | jq -r '.value[0].id // empty' | clean)
  if [[ -z $environment ]]; then
    jq -n --arg name "$NAME-$env" '{ name: $name }' >"$work/environment.json"
    environment=$(ado post "$ADO_PROJECT/_apis/distributedtask/environments?api-version=7.1" environment.json | jq -r .id | clean)
  fi
  echo '{ "allPipelines": { "authorized": true } }' >"$work/authorize.json"
  ado patch "$ADO_PROJECT/_apis/pipelines/pipelinepermissions/environment/$environment?api-version=7.1-preview.1" authorize.json >/dev/null

  # Looked up by itself, so a run that stopped after creating the environment cannot leave prod without an approval.
  if [[ $env == prod ]]; then
    checks=$(ado get "$ADO_PROJECT/_apis/pipelines/checks/configurations?resourceType=environment&resourceId=$environment&api-version=7.1-preview.1")
    approvals=$(jq '[.value[] | select(.type.name == "Approval")] | length' <<<"$checks" | clean)
    if [[ $approvals == 0 ]]; then
      approver=$(az rest --resource "$ADO_RESOURCE" --method get --url "$ADO_URL/_apis/connectionData" --query authenticatedUser.id -o tsv | clean)
      # The type id is the built-in "Approval" check.
      jq -n --arg approver "$approver" --arg environment "$environment" '
        { type: { id: "8C6F20A7-A545-4486-9777-F762FAFE0D4D", name: "Approval" }, timeout: 1440,
          resource: { type: "environment", id: $environment },
          settings: { approvers: [{ id: $approver }], minRequiredApprovers: 1, executionOrder: 1, blockedApprovers: [],
                      requesterCannotBeApprover: false, instructions: "Read the plan in the Plan prod stage first." } }' \
        >"$work/approval.json"
      ado post "$ADO_PROJECT/_apis/pipelines/checks/configurations?api-version=7.1-preview.1" approval.json >/dev/null
    fi
  fi
done

create_pipeline() { # create_pipeline <name> <yaml>
  [[ -n $(az pipelines list --name "$1" --query '[0].id' -o tsv | clean) ]] ||
    az pipelines create --name "$1" --yml-path "$2" --repository "$ADO_REPOSITORY" --repository-type tfsgit \
      --branch main --skip-first-run true --output none
}
create_pipeline "$PIPELINE" pipelines/azure-pipelines.yml
create_pipeline "$PIPELINE-destroy-dev" pipelines/destroy-dev.yml

step "Done"
cat <<DONE
Two things only the website can do, once per organisation:
  1. Install the Terraform extension: https://marketplace.visualstudio.com/items?itemName=ms-devlabs.custom-terraform-tasks
  2. Request the free hosted agent if this organisation is new: https://aka.ms/azpipelines-parallelism-request

Then start the first run:
  az pipelines run --name $PIPELINE --organization $ADO_URL --project "$ADO_PROJECT"
DONE
