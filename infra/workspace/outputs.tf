output "catalog" {
  value = databricks_catalog.lakehouse.name
}

output "landing_url" {
  value = databricks_external_location.zone["landing"].url
}

output "warehouse_id" {
  value = databricks_sql_endpoint.main.id
}
