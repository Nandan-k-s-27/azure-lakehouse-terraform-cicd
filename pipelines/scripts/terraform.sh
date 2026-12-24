#!/usr/bin/env bash
# The only way this repository runs Terraform against Azure, in the pipeline and by hand.
#
#   terraform.sh plan    <env> <plan-dir>     save a plan for both stacks
#   terraform.sh apply   <env> <plan-dir>     apply exactly those plans, then write outputs.json
#   terraform.sh destroy <env>                remove everything except the state
#
# Needs STATE_ACCOUNT and the TF_VAR_* values in docs/runbook.md, and either ARM_* or `az login`.
set -euo pipefail

action=$1 env=$2 plans=${3:-}
root=$(cd "$(dirname "$0")/../.." && pwd)
export TF_IN_AUTOMATION=1 TF_INPUT=0
export TF_VAR_state_account=$STATE_ACCOUNT

tf() { # tf <stack> <arguments...>
  local stack=$1
  shift
  terraform -chdir="$root/infra/$stack" "$@"
}

init() {
  tf "$1" init -reconfigure -lockfile=readonly \
    -backend-config="storage_account_name=$STATE_ACCOUNT" -backend-config="key=$1-$env.tfstate" >&2
}

outputs() { tf "$1" output -json | jq -S 'map_values(.value)'; }

case $action in
  plan)
    mkdir -p "$plans" && plans=$(cd "$plans" && pwd)
    init platform
    tf platform plan -var-file="env/$env.tfvars" -out="$plans/platform.tfplan"
    outputs platform >"$plans/platform-before.json"

    # The workspace stack logs in to the workspace, so on the very first run there is nothing to plan against.
    if [[ $(jq 'has("databricks_host")' "$plans/platform-before.json") == true ]]; then
      init workspace
      tf workspace plan -var-file="env/$env.tfvars" -out="$plans/workspace.tfplan"
    else
      echo "First run: the workspace stack is planned after the workspace exists."
    fi
    ;;

  apply)
    plans=$(cd "$plans" && pwd)
    init platform
    tf platform apply "$plans/platform.tfplan"
    outputs platform >"$plans/platform-after.json"

    init workspace
    if [[ -f $plans/workspace.tfplan ]]; then
      # The workspace plan was made from the old outputs. If they changed, nobody has reviewed what comes next.
      if ! diff "$plans/platform-before.json" "$plans/platform-after.json"; then
        echo "The platform outputs changed. Run the pipeline again to review a new workspace plan." >&2
        exit 1
      fi
    else
      tf workspace plan -var-file="env/$env.tfvars" -out="$plans/workspace.tfplan"
    fi
    tf workspace apply "$plans/workspace.tfplan"
    outputs workspace | jq -s '.[0] * .[1]' "$plans/platform-after.json" - >"$plans/outputs.json"
    ;;

  destroy)
    init platform
    if [[ $(outputs platform | jq 'has("databricks_host")') == true ]]; then
      init workspace
      tf workspace destroy -auto-approve -var-file="env/$env.tfvars"
    fi
    tf platform destroy -auto-approve -var-file="env/$env.tfvars"
    ;;

  *)
    echo "Unknown action: $action" >&2
    exit 2
    ;;
esac
