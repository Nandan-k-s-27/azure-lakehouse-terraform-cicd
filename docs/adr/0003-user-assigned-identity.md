# 3. A user-assigned identity for Data Factory

**Decision.** Data Factory uses a user-assigned managed identity, not its system-assigned one.

**Why.** Azure SQL must create a database user for the identity. `CREATE USER ... FROM EXTERNAL PROVIDER` makes
the SQL server look the name up in Microsoft Graph, which needs a directory role that a tenant administrator has
to grant. Creating the user from its client id (`WITH SID = ..., TYPE = E`) needs no lookup. Terraform can read
the client id of a user-assigned identity, but not of a system-assigned one.

**Cost.** One more resource, and a credential object in the Data Factory JSON. If the identity is recreated its id
changes, so `control/deploy.py` replaces the database user when the id differs.
