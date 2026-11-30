# ecommerce-lakehouse-pipeline

Data platform for the ISW-623 Advanced Databases final project (Group 12, case: e-commerce marketplace).

Pipeline: sources -> Apache NiFi -> MinIO data lake -> quality checks -> PostgreSQL star schema -> Airflow -> OLAP cube -> Metabase.

