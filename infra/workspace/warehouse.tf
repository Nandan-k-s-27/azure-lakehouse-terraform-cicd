# What Power BI, analysts and the smoke test query. Serverless starts in seconds, so it can stop early.
resource "databricks_sql_endpoint" "main" {
  name                      = "lakehouse-${var.env}"
  cluster_size              = "2X-Small"
  max_num_clusters          = 1
  auto_stop_mins            = 5
  warehouse_type            = "PRO"
  enable_serverless_compute = true
}

# Being able to use the warehouse shows nobody any data. The schema grants decide that.
resource "databricks_permissions" "warehouse" {
  sql_endpoint_id = databricks_sql_endpoint.main.id

  dynamic "access_control" {
    for_each = toset(local.groups)
    content {
      group_name       = access_control.key
      permission_level = "CAN_USE"
    }
  }

  depends_on = [databricks_permission_assignment.group]
}
