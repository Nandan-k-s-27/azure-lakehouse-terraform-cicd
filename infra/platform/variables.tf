variable "subscription_id" {
  description = "Subscription to deploy into."
  type        = string
}

variable "project" {
  description = "Short name used in every resource name."
  type        = string
  default     = "shoplake"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,7}$", var.project))
    error_message = "Use 3 to 8 lowercase letters and digits, starting with a letter. Storage and Key Vault names are short."
  }
}

variable "env" {
  description = "Environment name."
  type        = string

  validation {
    condition     = contains(["dev", "prod"], var.env)
    error_message = "The environment must be dev or prod."
  }
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "centralindia"
}

variable "sql_admin_group" {
  description = "Entra group that administers the SQL server. The bootstrap script creates it."
  type = object({
    name      = string
    object_id = string
  })
}

variable "alert_email" {
  description = "Address that receives alerts and budget warnings."
  type        = string
}

variable "monthly_budget" {
  description = "Monthly budget for this environment, in the billing currency of the subscription."
  type        = number
}

variable "schedules_enabled" {
  description = "Whether Data Factory triggers run here. Without them, the alert that expects regular runs stays off."
  type        = bool
}

variable "allow_purge" {
  description = "Let destroy remove Key Vault for good. Turn off where the vault holds real secrets."
  type        = bool
}

variable "source_password" {
  description = "Optional password for a source that cannot use a managed identity. Never written to plan or state."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true
}

variable "source_password_version" {
  description = "Set to 1 to store source_password, and raise it to replace the stored value. 0 stores nothing."
  type        = number
  default     = 0
}
