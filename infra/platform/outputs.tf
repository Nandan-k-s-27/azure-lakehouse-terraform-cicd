output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "storage_account" {
  value = module.storage.account_name
}

output "sql_server" {
  value = module.sql.server_fqdn
}

output "sql_database" {
  value = module.sql.database_name
}

output "data_factory" {
  value = {
    id                 = module.data_factory.id
    name               = module.data_factory.name
    identity_name      = module.data_factory.identity.name
    identity_id        = module.data_factory.identity.id
    identity_client_id = module.data_factory.identity.client_id
  }
}

output "key_vault_uri" {
  value = module.key_vault.uri
}

output "databricks_host" {
  value = module.databricks.workspace_url
}

output "access_connector_id" {
  value = module.databricks.access_connector_id
}
