# Who can do what, in one place. A layer that is not listed is a layer that principal cannot open.
locals {
  access = {
    lakehouse-engineers = { bronze = "write", silver = "write", gold = "write" }
    lakehouse-analysts  = { silver = "read", gold = "read" }
    lakehouse-readers   = { gold = "read" }
    (var.job_principal) = { bronze = "write", silver = "write", gold = "write" }
  }

  privileges = {
    read  = ["USE_SCHEMA", "SELECT"]
    write = ["USE_SCHEMA", "SELECT", "MODIFY", "CREATE_TABLE"]
  }

  groups = [for principal in keys(local.access) : principal if principal != var.job_principal]
}

# The bootstrap script creates the groups and service principals once, at account level, because dev
# and prod share them. This only lets them into the workspace.

resource "databricks_permission_assignment" "group" {
  for_each    = toset(local.groups)
  group_name  = each.key
  permissions = ["USER"]
}

resource "databricks_permission_assignment" "service_principal" {
  for_each               = { job = var.job_principal, smoke = var.smoke_principal }
  service_principal_name = each.value
  permissions            = ["USER"]
}

# A grant on a schema does nothing without USE_CATALOG on the catalog above it.
resource "databricks_grants" "catalog" {
  catalog = databricks_catalog.lakehouse.name

  dynamic "grant" {
    for_each = local.access
    content {
      principal  = grant.key
      privileges = ["USE_CATALOG"]
    }
  }

  depends_on = [databricks_permission_assignment.group, databricks_permission_assignment.service_principal]
}

resource "databricks_grants" "layer" {
  for_each = databricks_schema.layer
  schema   = each.value.id

  dynamic "grant" {
    for_each = { for principal, layers in local.access : principal => layers[each.key] if contains(keys(layers), each.key) }
    content {
      principal  = grant.key
      privileges = local.privileges[grant.value]
    }
  }

  depends_on = [databricks_permission_assignment.group, databricks_permission_assignment.service_principal]
}

# Only the jobs read raw files.
resource "databricks_grants" "landing" {
  external_location = databricks_external_location.zone["landing"].id

  grant {
    principal  = var.job_principal
    privileges = ["READ_FILES"]
  }

  depends_on = [databricks_permission_assignment.service_principal]
}
