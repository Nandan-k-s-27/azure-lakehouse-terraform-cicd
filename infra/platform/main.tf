data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  upper   = false
  special = false
}

locals {
  name = "${var.project}-${var.env}-${random_string.suffix.result}"

  tags = {
    project     = var.project
    environment = var.env
    managed_by  = "terraform"
  }

  alerts = yamldecode(file("${path.module}/../../monitoring/alerts.yaml"))
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

module "storage" {
  source = "./modules/storage"

  name                = "st${replace(local.name, "-", "")}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

module "sql" {
  source = "./modules/sql"

  name                = "sql-${local.name}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  admin_group         = var.sql_admin_group
  tags                = local.tags
}

module "data_factory" {
  source = "./modules/data_factory"

  name                = local.name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

module "databricks" {
  source = "./modules/databricks"

  name                = local.name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

module "key_vault" {
  source = "./modules/key_vault"

  name                    = "kv-${local.name}"
  resource_group_name     = azurerm_resource_group.main.name
  location                = azurerm_resource_group.main.location
  tenant_id               = data.azurerm_client_config.current.tenant_id
  deployer_object_id      = data.azurerm_client_config.current.object_id
  allow_purge             = var.allow_purge
  source_password         = var.source_password
  source_password_version = var.source_password_version
  tags                    = local.tags
}

module "monitoring" {
  source = "./modules/monitoring"

  name                = local.name
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  subscription_id     = var.subscription_id
  alert_email         = var.alert_email
  monthly_budget      = var.monthly_budget
  # Databricks puts its virtual machines in a second resource group.
  budget_resource_groups = [azurerm_resource_group.main.name, module.databricks.managed_resource_group_name]
  tags                   = local.tags

  alerts = {
    for name, alert in local.alerts : name => merge(alert, {
      query   = file("${path.module}/../../monitoring/queries/${name}.kql")
      enabled = var.schedules_enabled || !alert.needs_schedule
    })
  }

  diagnostics = {
    data_factory = {
      resource_id = module.data_factory.id
      categories  = ["PipelineRuns", "ActivityRuns", "TriggerRuns"]
      table_mode  = "Dedicated" # One table per log type, such as ADFActivityRun.
    }
    databricks = {
      resource_id = module.databricks.workspace_id
      categories  = ["jobs", "unityCatalog"]
      table_mode  = null
    }
  }
}
