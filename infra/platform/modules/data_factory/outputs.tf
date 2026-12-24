output "id" {
  value = azurerm_data_factory.main.id
}

output "name" {
  value = azurerm_data_factory.main.name
}

output "identity" {
  value = azurerm_user_assigned_identity.adf
}
