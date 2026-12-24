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

variable "tenant_id" {
  type = string
}

variable "deployer_object_id" {
  type = string
}

variable "allow_purge" {
  type = bool
}

variable "source_password" {
  type      = string
  sensitive = true
  ephemeral = true
}

variable "source_password_version" {
  type = number
}
