# Security Policy

## Reporting a Vulnerability

Please report security vulnerabilities responsibly by opening a private GitHub Security Advisory on `https://github.com/maurcabezas/mip/security/advisories` rather than a public issue.

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.1.x` (Phase 1+ pre-release) | Active development |

## Deployment Security Baseline (ADR-013)

- **Localhost-only by default:** `MIP_DEPLOYMENT_MODE=localhost`, `MIP_BIND_HOST=127.0.0.1`, `MIP_AUTH_MODE=none`.
- **LAN deployments:** Must set `MIP_DEPLOYMENT_MODE=lan` and `MIP_AUTH_MODE=token` or `reverse_proxy` with a strong `MIP_API_AUTH_TOKEN` (`>= 32` characters in production).
- **Reverse Proxy:** Configure `MIP_TRUSTED_PROXY_CIDRS` strictly to your proxy's IP/CIDR (wildcard `0.0.0.0/0` is rejected) and optionally `MIP_PROXY_SHARED_SECRET`.
- **PostgreSQL:** Never expose port `5432` to the LAN; keep `postgres` isolated on `mip_internal`.
- **Secrets:** Store credentials in `.env` (gitignored) or Docker secrets (`*_FILE`), never in version control.
