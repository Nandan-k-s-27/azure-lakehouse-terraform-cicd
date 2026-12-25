#!/usr/bin/env bash
# The only way this repository runs Terraform against Azure, in the pipeline and by hand.
#
#   terraform.sh plan    <env> <plan-dir>     save a plan for both stacks
#   terraform.sh apply   <env> <plan-dir>     apply exactly those plans, then write outputs.json
#   terraform.sh destroy <env>                remove everything except the state
#
# Needs STATE_ACCOUNT and the TF_VAR_* values in docs/runbook.md, and either ARM_* or `az login`.
set -euo pipefail

action=${1:-} env=${2:-} plans=${3:-}
case $action:$env:${plans:+dir} in
  plan:dev:dir | plan:prod:dir | apply:dev:dir | apply:prod:dir | destroy:dev:* | destroy:prod:*) ;;
  *)
    echo "Usage: terraform.sh plan|apply dev|prod <plan-dir>, or terraform.sh destroy dev|prod" >&2
    exit 2
    ;;
esac

root=$(cd "$(dirname "$0")/../.." && pwd)
export TF_IN_AUTOMATION=1 TF_INPUT=0
export TF_VAR_state_account=$STATE_ACCOUNT
wait=-lock-timeout=10m # Another run, such as the nightly destroy, may hold the state.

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
    rm -f "$plans"/*.tfplan # A plan left by an earlier run must not be mistaken for this one.
    init platform
    tf platform plan "$wait" -var-file="env/$env.tfvars" -out="$plans/platform.tfplan"
    outputs platform >"$plans/platform-before.json"

    # The workspace stack logs in to the workspace, so on the very first run there is nothing to plan against.
    if [[ $(jq 'has("databricks_host")' "$plans/platform-before.json") == true ]]; then
      init workspace
      tf workspace plan "$wait" -var-file="env/$env.tfvars" -out="$plans/workspace.tfplan"
    else
      echo "First run: the workspace stack is planned after the workspace exists."
    fi
    ;;

  apply)
    plans=$(cd "$plans" && pwd)
    init platform
    tf platform apply "$wait" "$plans/platform.tfplan"
    outputs platform >"$plans/platform-after.json"

    init workspace
    if [[ -f $plans/workspace.tfplan ]]; then
      # The workspace plan was made from the old outputs. If they changed, nobody has reviewed what comes next.
      if ! diff "$plans/platform-before.json" "$plans/platform-after.json"; then
        echo "The platform outputs changed. Run the pipeline again to review a new workspace plan." >&2
        exit 1
      fi
    else
      tf workspace plan "$wait" -var-file="env/$env.tfvars" -out="$plans/workspace.tfplan"
    fi
    tf workspace apply "$wait" "$plans/workspace.tfplan"
    outputs workspace | jq -s '.[0] * .[1]' "$plans/platform-after.json" - >"$plans/outputs.json"
    ;;

  destroy)
    init platform
    # Not inside the test below, where a failure would read as "there is no workspace" and leave its state behind.
    platform=$(outputs platform)
    if [[ $(jq 'has("databricks_host")' <<<"$platform") == true ]]; then
      init workspace
      tf workspace destroy "$wait" -auto-approve -var-file="env/$env.tfvars"
    fi
    tf platform destroy "$wait" -auto-approve -var-file="env/$env.tfvars"
    ;;
esac
