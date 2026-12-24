# User-assigned, because Terraform can read its client id. Azure SQL needs that id to create the
# database user. See docs/adr/0003-user-assigned-identity.md.
resource "azurerm_user_assigned_identity" "adf" {
  name                = "id-adf-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

# Only the empty factory. Pipelines are JSON in adf/, and the delivery pipeline publishes them.
resource "azurerm_data_factory" "main" {
  name                = "adf-${var.name}"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.adf.id]
  }
}
