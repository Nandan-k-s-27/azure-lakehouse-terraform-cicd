output "workspace_id" {
  value = azurerm_databricks_workspace.main.id
}

output "workspace_url" {
  value = "https://${azurerm_databricks_workspace.main.workspace_url}"
}

output "managed_resource_group_name" {
  value = azurerm_databricks_workspace.main.managed_resource_group_name
}

output "access_connector_id" {
  value = azurerm_databricks_access_connector.lake.id
}

output "access_connector_principal_id" {
  value = azurerm_databricks_access_connector.lake.identity[0].principal_id
}
