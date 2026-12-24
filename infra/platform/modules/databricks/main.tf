resource "azurerm_databricks_workspace" "main" {
  name                        = "dbw-${var.name}"
  resource_group_name         = var.resource_group_name
  location                    = var.location
  sku                         = "premium" # Unity Catalog needs it.
  managed_resource_group_name = "rg-${var.name}-databricks"
  tags                        = var.tags
}

# The managed identity Unity Catalog uses to reach storage.
resource "azurerm_databricks_access_connector" "lake" {
  name                = "dbac-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  identity {
    type = "SystemAssigned"
  }
}
