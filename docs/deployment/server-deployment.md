# Self-Hosted LAN & Server Deployment Guide

- **Document ID:** `MIP-DEP-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Parameterized LAN Configuration

MIP never hardcodes server IP addresses in source code or `docker-compose.yml`. All network bindings are controlled via `.env`.

For example, when deploying to a private LAN Docker host (`<LAN_IP>`, shown below with RFC 5737 documentation address `192.0.2.10`):

### Option A: Direct LAN API Access (`http://192.0.2.10:8000`, Phase 1)
```dotenv
MIP_ENV=production
MIP_DEPLOYMENT_MODE=lan
MIP_AUTH_MODE=token
MIP_BIND_HOST=192.0.2.10
MIP_PUBLIC_URL=http://192.0.2.10:8000
MIP_API_AUTH_TOKEN=<strong-32+-char-random-token>
MIP_CORS_ORIGINS=["http://192.0.2.10:8000"]
POSTGRES_PASSWORD=<strong-unique-db-password>
```
- **Firewall (`ufw`):** Allow LAN subnet access to `:8000/tcp` (`sudo ufw allow from 192.0.2.0/24 to any port 8000 proto tcp`); keep `:5432` and `:5433` blocked.

### Option B: Behind a Local TLS Reverse Proxy (`https://192.0.2.10`, Recommended for Phase 7 Dashboard)
```dotenv
MIP_ENV=production
MIP_DEPLOYMENT_MODE=lan
MIP_AUTH_MODE=reverse_proxy
MIP_BIND_HOST=127.0.0.1            # Keep behind local TLS reverse proxy
MIP_PUBLIC_URL=https://192.0.2.10  # Or internal LAN DNS hostname
MIP_API_AUTH_TOKEN=<strong-32+-char-random-token>
MIP_TRUSTED_PROXY_CIDRS=["127.0.0.1/32"]
MIP_CORS_ORIGINS=["https://192.0.2.10"]
POSTGRES_PASSWORD=<strong-unique-db-password>
```

---

## 2. LAN Security & Reverse Proxy Hardening

1. **PostgreSQL Isolation:** Never map `5432:5432` to the host LAN interface. Keep `postgres` strictly on `mip_internal`.
2. **Consistent API & Dashboard Authentication ([ADR-013](../decisions/ADR-013-lan-authentication-model.md)):**
   - In `MIP_AUTH_MODE=reverse_proxy`, Caddy/Nginx terminates TLS and enforces BasicAuth/OIDC/Authelia for browser users on `:8501` while Streamlit authenticates its internal calls to FastAPI using `MIP_API_AUTH_TOKEN`. External API callers (e.g., Podlisto) must supply `Authorization: Bearer <MIP_API_AUTH_TOKEN>`.
   - In `MIP_AUTH_MODE=token`, FastAPI enforces `Bearer <MIP_API_AUTH_TOKEN>` and Streamlit presents a session login gate verifying the same token via `/api/v1/auth/verify`.
3. **TLS Reverse Proxy:** Run Caddy or Nginx on the host listening on `:443` (or `:8443`) and proxying to `127.0.0.1:8501` (Dashboard) and `127.0.0.1:8000` (API).
4. **Firewall Rules:** Allow LAN subnet access only to the reverse proxy port; block direct LAN access to `8000`, `8501`, and `5432`.
4. **Optional Automation Profile:** Only add `--profile automation` if you intentionally accept n8n's Sustainable Use License (SUL) for internal automation workflows.
5. **Manual Production Deployment (`./deploy.sh`):** Use `./deploy.sh` to validate `.env`, build images, back up PostgreSQL (`pg_dump -Fc`), confirm migrations, and selectively update `api`, `worker`, and `dashboard` without deleting `mip_pg_data`.
6. **Backups & Monitoring:** Configure a host `systemd` timer to run nightly `pg_dump -Fc` backups and prune archives older than 30 days.
