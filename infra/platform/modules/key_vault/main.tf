# For sources that only accept a password. Everything else uses a managed identity.
resource "azurerm_key_vault" "main" {
  name                       = var.name
  resource_group_name        = var.resource_group_name
  location                   = var.location
  tenant_id                  = var.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = !var.allow_purge
  soft_delete_retention_days = 7
  tags                       = var.tags
}

resource "azurerm_role_assignment" "deployer" {
  count                = var.source_password_version > 0 ? 1 : 0
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = var.deployer_object_id
}

resource "azurerm_key_vault_secret" "source_password" {
  count            = var.source_password_version > 0 ? 1 : 0
  name             = "source-password"
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = var.source_password # Write-only: never stored in plan or state.
  value_wo_version = var.source_password_version
  content_type     = "password"

  depends_on = [azurerm_role_assignment.deployer]
}
