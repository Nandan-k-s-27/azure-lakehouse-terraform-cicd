# 4. Public endpoints in the demo, private ones in production

**Decision.** Storage, SQL, Key Vault and Databricks keep public endpoints. Every one of them accepts only Entra
ID tokens: storage keys and SQL logins are switched off. There are no private endpoints and no hub network.

**Why.** Private endpoints are billed for every hour they exist, and a hub needs a firewall or gateway that costs
more than the rest of this platform. Hosted build agents could not reach private resources either.

**The production answer.**

- A hub with a firewall and private DNS zones, and one spoke per environment.
- Databricks with VNet injection and no public IP addresses; serverless compute through a network connectivity
  configuration.
- Private endpoints for `dfs`, `blob`, `sqlServer` and `vault`, and public access switched off.
- Data Factory with a managed virtual network and managed private endpoints.
- Self-hosted agents, or Managed DevOps Pools, inside the hub.

**Risk accepted.** The SQL firewall rule "allow Azure services" lets any Azure address try to connect. It still
needs a token from a listed identity. The data is generated.
