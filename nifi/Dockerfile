# NiFi 1.x served over plain HTTP, plus the PostgreSQL JDBC driver for the
# DBCPConnectionPool controller service.
FROM apache/nifi:1.28.1

ARG POSTGRES_JDBC_VERSION=42.7.4

USER root
RUN mkdir -p /opt/nifi/drivers \
    && curl -fsSL -o /opt/nifi/drivers/postgresql.jar \
       "https://repo1.maven.org/maven2/org/postgresql/postgresql/${POSTGRES_JDBC_VERSION}/postgresql-${POSTGRES_JDBC_VERSION}.jar" \
    && chmod 644 /opt/nifi/drivers/postgresql.jar \
    && chown -R nifi:nifi /opt/nifi/drivers
USER nifi
