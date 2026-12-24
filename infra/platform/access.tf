# Every Azure role this platform hands out. People get none: they reach data through Unity Catalog.

resource "azurerm_role_assignment" "databricks_to_lake" {
  scope                = module.storage.account_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = module.databricks.access_connector_principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "adf_to_landing" {
  scope                = module.storage.container_ids["landing"]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = module.data_factory.identity.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "adf_to_key_vault" {
  scope                = module.key_vault.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = module.data_factory.identity.principal_id
  principal_type       = "ServicePrincipal"
}
