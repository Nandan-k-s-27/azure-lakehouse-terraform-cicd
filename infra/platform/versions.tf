terraform {
  required_version = "~> 1.17"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    azapi = {
      source  = "azure/azapi"
      version = "~> 2.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # The storage account name and state key come from -backend-config.
  backend "azurerm" {
    container_name   = "tfstate"
    use_azuread_auth = true
  }
}

provider "azurerm" {
  subscription_id     = var.subscription_id
  storage_use_azuread = true

  # Version 5 registers no resource providers unless you list them.
  resource_providers_to_register = [
    "Microsoft.Storage",
    "Microsoft.DataFactory",
    "Microsoft.Databricks",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Sql",
    "Microsoft.OperationalInsights",
    "Microsoft.Insights",
    "Microsoft.Consumption",
  ]

  features {
    # This stack owns everything in its resource group, including what Azure adds by itself.
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
}

provider "azapi" {
  subscription_id = var.subscription_id
}
