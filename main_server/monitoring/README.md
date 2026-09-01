# Bugsy Monitoring

This monitoring stack adds Prometheus, Grafana, Node Exporter, cAdvisor,
Postgres Exporter, Redis Exporter, App-State Redis Exporter, and NVIDIA DCGM
Exporter.

## Start Monitoring

From `main_server`:

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

For production compose:

```bash
docker compose -f docker-compose.prod.yml -f docker-compose.monitoring.yml up -d
```

## Grafana

Open:

```text
http://SERVER_IP:3000
```

Default login, unless overridden:

```text
admin / admin
```

Set these in `.env` to change the Grafana admin credentials:

```env
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=change-me
```

Grafana automatically provisions Prometheus as the default datasource:

```text
http://prometheus:9090
```

## Prometheus Targets

Prometheus is internal-only by default. To inspect targets without exposing it
publicly, run:

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://127.0.0.1:9090/api/v1/targets
```

Or temporarily uncomment the localhost-only Prometheus port in
`docker-compose.monitoring.yml`, then open:

```text
http://SERVER_IP:9090/targets
```

The monitored targets are:

- `prometheus:9090`
- `node-exporter:9100`
- `cadvisor:8080`
- `postgres-exporter:9187`
- `redis-exporter:9121`
- `app-state-redis-exporter:9121`
- `hindsight:8888/metrics`
- `app:8091/metrics`
- `memory_dispatcher:9101/metrics`
- `dcgm-exporter:9400`

## Verify Exporters

From the `main_server` directory:

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://node-exporter:9100/metrics
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://cadvisor:8080/metrics
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://postgres-exporter:9187/metrics
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://redis-exporter:9121/metrics
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://app-state-redis-exporter:9121/metrics
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml exec prometheus wget -qO- http://dcgm-exporter:9400/metrics
```

## Recommended Dashboard Imports

- Node Exporter Full: `1860`
- NVIDIA DCGM Exporter: `12239`
- PostgreSQL Exporter: `9628`
- Docker/cAdvisor: choose a compatible cAdvisor dashboard

## Assumptions

- The compose stack runs from `main_server`.
- The Docker network is the existing external `bugsy_net`.
- Postgres service name is `db`.
- Durable Redis container hostname is `bugsy_app_redis`.
- Fast runtime Redis container hostname is `bugsy_app_state_redis`.
- Grafana is the only monitoring service exposed publicly by default.
