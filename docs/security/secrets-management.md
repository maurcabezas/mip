# Secrets Management

- **Document ID:** `MIP-SEC-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Secret Storage Strategy

- **Local Development:** Secrets are supplied via a gitignored `.env` file copied from a committed `.env.example` containing only placeholder keys.
- **Self-Hosted / LAN Server:** Operators may use `.env` with `chmod 600` ownership or Docker Compose `secrets:` mounted under `/run/secrets/<name>` (supported via `*_FILE` environment variable convention, e.g., `POSTGRES_PASSWORD_FILE`).
- **Database Isolation:** API keys for Gemini, OpenAI, Etsy, Pinterest, and Reddit live in environment/secret files—**not** in `provider_configs.config_json` in plaintext. If OAuth refresh tokens are ever persisted at rest in Phase 8, they must use envelope encryption (`MIP_ENCRYPTION_KEY`) via `cryptography.fernet`.

---

## 2. Hygiene, Rotation & Enforcement

1. **Pre-Commit & CI Scanning:** `gitleaks` runs in CI (and recommended pre-commit) to block accidental credential commits.
2. **Zero-Secret Logging:** Structured logger redacts all keys matching `*(KEY|SECRET|TOKEN|PASSWORD|DSN)*`.
3. **Rotation:** Rotating `MIP_API_AUTH_TOKEN`, `POSTGRES_PASSWORD`, or external LLM/API keys requires updating the secret store and restarting `api`/`worker` with zero code changes.
