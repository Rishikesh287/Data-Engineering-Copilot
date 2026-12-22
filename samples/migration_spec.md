# Retail customer migration — synthetic example
Source system: ERP customer master.
Target table: lakehouse.gold.customer.
Business key: customer_id. It must be unique and non-null.
In version 2, customer_name is trimmed and converted to uppercase; country is required. The customer_status field is newly introduced.
Customers with null customer_id must be quarantined before gold publication.
The daily ingestion window is 02:00 UTC. Reconcile source and target using customer_id after applying approved filters. Credit limit is DECIMAL(18,2).
All generated quality checks need independent human approval before any execution.
