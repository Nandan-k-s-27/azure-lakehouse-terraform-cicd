output "account_id" {
  value = azurerm_storage_account.lake.id
}

output "account_name" {
  value = azurerm_storage_account.lake.name
}

output "container_ids" {
  value = { for zone, container in azurerm_storage_container.zone : zone => container.id }
}
