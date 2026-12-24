# 5. Gold is rebuilt on every run

**Decision.** Each run replaces the Gold tables in full from Silver.

**Why.** It is always correct. A customer that arrives after its order, or an order that leaves quarantine, changes
facts that were already written. An incremental build needs extra logic to find those, and a rebuild does not. At
this size it takes seconds, and `CREATE OR REPLACE TABLE` swaps the table in one step, so readers never see a gap.

**When to change it.** When the rebuild becomes a visible part of the bill or the run time. Then merge `fact_sales`
by `_updated_at` from Silver, and keep a weekly rebuild as a safety net.
