# Deployment Architecture

- **Document ID:** `MIP-ARCH-006`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Deployment Topology Diagram

```mermaid
flowchart TB
    subgraph client_zone["Client Access (Localhost or Configurable LAN)"]
        browser["User Browser"]
        ext_api["External Consumer (e.g., Podlisto)"]
    end

    subgraph host_node["Docker Host (Local Machine or Configurable LAN Server)"]
        proxy["Optional TLS Reverse Proxy (Caddy / Nginx on LAN)"]

        subgraph edge_net["Docker Network: mip_edge"]
            dashboard["mip-dashboard (Streamlit :8501)"]
            api["mip-api (FastAPI :8000)"]
            n8n["Optional: mip-n8n (:5678, --profile automation)"]
        end

        subgraph internal_net["Docker Network: mip_internal (internal: true — No Internet Egress)"]
            pg[("mip-postgres (PostgreSQL 16 + pgvector :5432)")]
        end

        subgraph egress_net["Docker Network: mip_egress (Outbound Bridge — Zero Host Ports)"]
            worker["mip-worker (Ingestion, Analytics, LangGraph)"]
        end

        subgraph volumes["Persistent Docker Volumes"]
            vol_pg["pg_data (Database & Vector Indexes)"]
            vol_rep["mip_reports (Exported Artifacts)"]
            vol_mod["mip_models (Cached Local Embeddings)"]
        end
    end

    browser -->|"HTTPS (LAN) or HTTP (localhost)"| proxy
    proxy --> dashboard
    ext_api -->|"HTTPS + Bearer Token"| proxy
    proxy --> api

    dashboard -->|"HTTP + Bearer Token"| api
    n8n -.->|"HTTP + Bearer Token"| api

    api --> pg
    worker -->|"mip_internal"| pg
    pg --- vol_pg
    worker --- vol_rep
    worker --- vol_mod
```

---

## 2. Deployment Modes & Security Boundaries

1. **Localhost Mode (Default):**
   - `MIP_DEPLOYMENT_MODE=localhost`, `MIP_AUTH_MODE=none`, and `MIP_BIND_HOST=127.0.0.1` so `api` (`8000`) and `dashboard` (`8501`) are reachable only from the local machine.
   - `mip-postgres` (`5432`) has **no host port mapping** and sits solely on `mip_internal` (`internal: true`), reachable exclusively by `api` and `worker`.
   - `mip-worker` attaches to both `mip_internal` (DB access) and `mip_egress` (outbound HTTPS to public/optional providers, with zero published host ports).
2. **Configurable LAN Server Mode:**
   - Operators set `MIP_DEPLOYMENT_MODE=lan`, `MIP_AUTH_MODE=token` (or `reverse_proxy`), `MIP_PUBLIC_URL`, and `MIP_API_AUTH_TOKEN` via `.env` (for example, setting `MIP_PUBLIC_URL=https://192.0.2.10` or `https://<LAN_IP>` on a private LAN server—never hardcoded in source or Compose defaults).
   - A fail-fast startup guard refuses to boot if `MIP_DEPLOYMENT_MODE=lan` (or non-localhost `MIP_PUBLIC_URL`/`MIP_BIND_HOST`) is paired with `MIP_AUTH_MODE=none`.
   - A TLS reverse proxy (Caddy/Nginx) terminates HTTPS in front of `dashboard` and `api`. PostgreSQL remains unexposed to the LAN.
3. **Optional Automation Profile:**
   - `mip-n8n` starts only when `--profile automation` is explicitly passed, keeping its Sustainable Use License (SUL) boundary cleanly separated from MIP's Apache-2.0 core.
