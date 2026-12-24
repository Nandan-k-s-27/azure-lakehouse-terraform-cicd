terraform {
  required_version = "~> 1.17"

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.149"
    }
  }

  # The storage account name and state key come from -backend-config.
  backend "azurerm" {
    container_name   = "tfstate"
    use_azuread_auth = true
  }
}

# A separate stack, because this provider cannot log in to a workspace that does not exist yet.
provider "databricks" {
  host = local.platform.databricks_host
}
