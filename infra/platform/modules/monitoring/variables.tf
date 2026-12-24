variable "name" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "tags" {
  type = map(string)
}

variable "subscription_id" {
  type = string
}

variable "alert_email" {
  type = string
}

variable "monthly_budget" {
  type = number
}

variable "budget_resource_groups" {
  type = list(string)
}

variable "alerts" {
  description = "Alerts that fire when their query returns any row."
  type = map(object({
    description = string
    severity    = number
    frequency   = string
    window      = string
    query       = string
    enabled     = bool
  }))
}

variable "diagnostics" {
  description = "Resources that send logs to the workspace."
  type = map(object({
    resource_id = string
    categories  = list(string)
    table_mode  = optional(string)
  }))
}
