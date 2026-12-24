# 1. Two Terraform stacks

**Decision.** `infra/platform` creates the Azure resources. `infra/workspace` creates what lives inside the
Databricks workspace: Unity Catalog objects, grants and the SQL warehouse. Each has its own state.

**Why.** The Databricks provider has to log in to a workspace, and Terraform configures providers before it
creates anything. In one stack, the first run fails. The split also limits damage: a mistake in a grant cannot
touch the storage account.

**Cost.** The workspace stack is planned against the outputs of the platform stack. On the first run there are
none, so its plan is made after the approval. On later runs both plans are saved and reviewed together. If a
platform change alters an output, `pipelines/scripts/terraform.sh` stops and asks for a new run instead of
applying a workspace plan that nobody has seen.
