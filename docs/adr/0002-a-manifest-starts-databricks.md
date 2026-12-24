# 2. A manifest starts the Databricks job

**Decision.** Data Factory writes `landing/manifests/<run_id>.json` as its last step. A file arrival trigger on
that folder starts the Databricks job. Data Factory does not call Databricks.

**Why.**

- The manifest lists only the objects that finished, so nobody reads half a copy.
- It carries the control row with it: keys, watermark column and expected schema. Databricks needs no
  connection to the control database.
- Data Factory needs no permission in the workspace, and either side can be replaced alone.
- The job compares all manifests with its own log. If a run is missed or killed, the next one catches up.

**Cost.** The trigger checks about once a minute, so there is a short delay. A failure in Databricks is not
visible in Data Factory; the job sends its own notification.
