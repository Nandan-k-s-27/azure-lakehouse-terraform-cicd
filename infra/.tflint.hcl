plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

plugin "azurerm" {
  enabled = true
  version = "0.33.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}

# The platform is meant to be destroyed when nobody is using it.
rule "azurerm_resources_missing_prevent_destroy" {
  enabled = false
}
