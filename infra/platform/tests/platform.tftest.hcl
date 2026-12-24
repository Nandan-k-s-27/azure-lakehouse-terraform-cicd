# Runs without a cloud. Module resources are tested through the module itself.
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000002"
      object_id = "00000000-0000-0000-0000-000000000003"
    }
  }
}
mock_provider "azapi" {}

variables {
  subscription_id     = "00000000-0000-0000-0000-000000000000"
  project             = "demo"
  env                 = "dev"
  sql_admin_group     = { name = "admins", object_id = "00000000-0000-0000-0000-000000000001" }
  alert_email         = "alerts@example.com"
  monthly_budget      = 10
  schedules_enabled   = false
  allow_purge         = true
  name                = "demo"
  resource_group_name = "rg-demo"
  location            = "centralindia"
  tags                = {}
}

run "whole_stack_plans" {
  command = plan

  assert {
    condition     = azurerm_role_assignment.adf_to_landing.role_definition_name == "Storage Blob Data Contributor"
    error_message = "Data Factory must be able to write to landing."
  }
}

run "lake_is_locked_down" {
  command = plan
  module {
    source = "./modules/storage"
  }

  assert {
    condition     = azurerm_storage_account.lake.shared_access_key_enabled == false
    error_message = "The lake must not accept account keys."
  }

  assert {
    condition     = azurerm_storage_account.lake.is_hns_enabled
    error_message = "The lake needs a hierarchical namespace."
  }

  assert {
    condition     = azurerm_storage_account.lake.allow_nested_items_to_be_public == false
    error_message = "The lake must not allow public containers."
  }
}

run "sql_has_no_password_and_no_bill" {
  command = plan
  module {
    source = "./modules/sql"
  }
  variables {
    admin_group = var.sql_admin_group
  }

  assert {
    condition     = azurerm_mssql_server.main.azuread_administrator[0].azuread_authentication_only
    error_message = "SQL logins must stay off."
  }

  assert {
    condition     = azapi_resource.database.body.properties.useFreeLimit && azapi_resource.database.body.properties.freeLimitExhaustionBehavior == "AutoPause"
    error_message = "The database must pause at the free limit, not bill."
  }
}

run "bad_project_name_is_refused" {
  command = plan
  variables {
    project = "Much-Too-Long"
  }
  expect_failures = [var.project]
}
