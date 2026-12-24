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

variable "admin_group" {
  type = object({
    name      = string
    object_id = string
  })
}
