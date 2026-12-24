#!/usr/bin/env bash
# Turns outputs.json into the parameter file of the generated Data Factory template.
#
#   adf-parameters.sh <outputs.json> <template-dir> <schedules: true|false>
set -euo pipefail

outputs=$1 template=$2 schedules=$3

jq --slurpfile o "$outputs" '
  $o[0] as $o
  | .parameters |= with_entries(.value.value =
      if   .key == "factoryName"             then $o.data_factory.name
      elif (.key | endswith("_server"))      then $o.sql_server
      elif (.key | endswith("_database"))    then $o.sql_database
      elif (.key | endswith("_baseUrl"))     then $o.key_vault_uri
      elif (.key | endswith("_url"))         then "https://\($o.storage_account).dfs.core.windows.net"
      elif (.key | endswith("_resourceId"))  then $o.data_factory.identity_id
      else error("No value for the Data Factory parameter \(.key)") end)
' "$template/ARMTemplateParametersForFactory.json" >"$template/parameters.json"

# The deployment script starts every trigger that the template calls Started.
if [[ $schedules != true ]]; then
  jq '(.resources[] | select(.type | endswith("/triggers")) | .properties.runtimeState) = "Stopped"' \
    "$template/ARMTemplateForFactory.json" >"$template/stopped.json"
  mv "$template/stopped.json" "$template/ARMTemplateForFactory.json"
fi
