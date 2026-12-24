resource "azurerm_mssql_server" "main" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  version             = "12.0"
  minimum_tls_version = "1.2"
  tags                = var.tags

  # Entra only, so there is no SQL password to store.
  azuread_administrator {
    login_username              = var.admin_group.name
    object_id                   = var.admin_group.object_id
    azuread_authentication_only = true
  }
}

# This special range means "any Azure address". Data Factory and hosted build agents need it, because
# the demo has no private network. See docs/adr/0004-public-endpoints.md.
resource "azurerm_mssql_firewall_rule" "azure_services" {
  name             = "allow-azure-services"
  server_id        = azurerm_mssql_server.main.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

# azurerm has no setting for the free monthly allowance, so azapi creates the database.
resource "azapi_resource" "database" {
  type      = "Microsoft.Sql/servers/databases@2023-08-01"
  name      = "lakehouse"
  parent_id = azurerm_mssql_server.main.id
  location  = var.location
  tags      = var.tags

  body = {
    sku = {
      name     = "GP_S_Gen5"
      tier     = "GeneralPurpose"
      family   = "Gen5"
      capacity = 2
    }
    properties = {
      createMode                       = "Default"
      maxSizeBytes                     = 34359738368
      requestedBackupStorageRedundancy = "Local"
      useFreeLimit                     = true
      freeLimitExhaustionBehavior      = "AutoPause" # Stops at the limit instead of billing.
    }
  }
}
