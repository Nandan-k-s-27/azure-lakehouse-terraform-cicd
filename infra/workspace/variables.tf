variable "env" {
  description = "Environment name."
  type        = string

  validation {
    condition     = contains(["dev", "prod"], var.env)
    error_message = "The environment must be dev or prod."
  }
}

variable "state_account" {
  description = "Storage account that holds the state of the platform stack."
  type        = string
}

variable "job_principal" {
  description = "Application id of the service principal that runs the jobs."
  type        = string
}

variable "smoke_principal" {
  description = "Application id of the service principal that proves readers are kept out. Member of lakehouse-readers."
  type        = string
}

variable "allow_destroy" {
  description = "Let destroy remove schemas that still contain tables."
  type        = bool
}
