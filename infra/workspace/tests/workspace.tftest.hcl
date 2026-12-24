mock_provider "databricks" {}

override_data {
  target = data.terraform_remote_state.platform
  values = {
    outputs = {
      databricks_host     = "https://adb-0000000000000000.0.azuredatabricks.net"
      storage_account     = "stdemo"
      access_connector_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Databricks/accessConnectors/dbac"
    }
  }
}

variables {
  env             = "dev"
  state_account   = "ststate"
  job_principal   = "11111111-1111-1111-1111-111111111111"
  smoke_principal = "22222222-2222-2222-2222-222222222222"
  allow_destroy   = true
}

run "each_layer_opens_to_the_right_people" {
  command = apply

  assert {
    condition     = toset([for g in databricks_grants.layer["bronze"].grant : g.principal]) == toset(["lakehouse-engineers", var.job_principal])
    error_message = "Bronze is for engineers and the job only."
  }

  assert {
    condition     = toset([for g in databricks_grants.layer["silver"].grant : g.principal]) == toset(["lakehouse-engineers", "lakehouse-analysts", var.job_principal])
    error_message = "Silver is closed to readers."
  }

  assert {
    condition = alltrue([
      for layer in databricks_grants.layer : alltrue([
        for g in layer.grant : !contains(g.privileges, "MODIFY") if contains(["lakehouse-analysts", "lakehouse-readers"], g.principal)
      ])
    ])
    error_message = "Analysts and readers never write."
  }

  assert {
    condition     = length(databricks_grants.catalog.grant) == length(local.access)
    error_message = "Everyone with a schema grant also needs USE_CATALOG."
  }

  assert {
    condition     = [for g in databricks_grants.landing.grant : g.principal] == [var.job_principal]
    error_message = "Only the job reads raw files."
  }
}

run "environments_are_isolated" {
  command = apply

  assert {
    condition     = databricks_catalog.lakehouse.isolation_mode == "ISOLATED"
    error_message = "Another workspace on the same metastore could open this catalog."
  }
}

run "the_warehouse_stops_by_itself" {
  command = apply

  assert {
    condition     = databricks_sql_endpoint.main.auto_stop_mins > 0 && databricks_sql_endpoint.main.auto_stop_mins <= 10
    error_message = "A warehouse that never stops is the usual surprise bill."
  }
}
