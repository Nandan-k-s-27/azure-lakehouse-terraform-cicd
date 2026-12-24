data "terraform_remote_state" "platform" {
  backend = "azurerm"

  config = {
    storage_account_name = var.state_account
    container_name       = "tfstate"
    key                  = "platform-${var.env}.tfstate"
    use_azuread_auth     = true
  }
}

locals {
  platform = data.terraform_remote_state.platform.outputs
}

# Every workspace in a region shares one metastore, so dev could otherwise open the prod catalog.
# ISOLATED binds each object to the workspace that created it.

resource "databricks_storage_credential" "lake" {
  name           = "lake-${var.env}"
  isolation_mode = "ISOLATION_MODE_ISOLATED"
  force_destroy  = var.allow_destroy

  azure_managed_identity {
    access_connector_id = local.platform.access_connector_id
  }
}

resource "databricks_external_location" "zone" {
  for_each        = toset(["landing", "bronze", "silver", "gold"])
  name            = "${each.key}-${var.env}"
  url             = "abfss://${each.key}@${local.platform.storage_account}.dfs.core.windows.net/"
  credential_name = databricks_storage_credential.lake.name
  isolation_mode  = "ISOLATION_MODE_ISOLATED"
  force_destroy   = var.allow_destroy
}

resource "databricks_catalog" "lakehouse" {
  name           = "lakehouse_${var.env}"
  storage_root   = "${databricks_external_location.zone["bronze"].url}catalog"
  isolation_mode = "ISOLATED"
  force_destroy  = var.allow_destroy
}

resource "databricks_schema" "layer" {
  for_each      = toset(["bronze", "silver", "gold"])
  catalog_name  = databricks_catalog.lakehouse.name
  name          = each.key
  storage_root  = "${databricks_external_location.zone[each.key].url}tables"
  force_destroy = var.allow_destroy
}
