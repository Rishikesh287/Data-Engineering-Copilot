-- Synthetic SQL for advisory review only
SELECT DISTINCT *
FROM lakehouse.silver.customer
WHERE upper(country) = 'IN'
UNION
SELECT *
FROM lakehouse.silver.customer_archive
ORDER BY customer_id;
