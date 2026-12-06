# Lifecycle Standards Mapping

- **Document ID:** `MIP-LCM-002`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Scope Disclaimer

> [!IMPORTANT]
> MIP is an open-source portfolio and self-hosted software project. **MIP does NOT claim formal certification or legal compliance** with ISO/IEC/IEEE 12207, ISO/IEC/IEEE 15288, ISO/IEC 27001, or OWASP ASVS. Instead, MIP adopts pragmatic, high-leverage engineering practices inspired by these standards.

---

## 2. Pragmatic Standards Mapping

| Standard | Principle / Area | Practically Adopted in MIP | Explicitly Out of Scope |
| :--- | :--- | :--- | :--- |
| **ISO/IEC/IEEE 12207** (Software Life Cycle) | Requirements, design, verification, configuration management, retirement | Versioned FR/NFR specs, ADRs, Git/SemVer configuration control, CI test gates, documented deprecation policy | Formal aerospace/enterprise sign-off boards and paper audit binders |
| **ISO/IEC/IEEE 15288** (System Life Cycle) | Stakeholder needs, system boundaries, lifecycle integration (SW + Data + AI) | Persona/journey modeling, C4 boundaries, unified SW/Data/AI lifecycle specs, risk register | Formal hardware/systems engineering V-model procurement gates |
| **ISO/IEC 27001** (InfoSec Principles) | Asset/risk identification, least privilege, secret hygiene, logging, backups | STRIDE threat model, risk register, `.env`/secret isolation, PostgreSQL network isolation, `audit_events`, backup runbooks | Third-party ISMS external audits, HR/physical office controls |
| **OWASP ASVS** (AppSec Verification) | Input validation, auth, SSRF prevention, parameterized queries, dependency hygiene | Pydantic v2 validation, bearer/reverse-proxy auth on LAN, SSRF egress allowlist/blocking, SQLAlchemy parameterization, `pip-audit`/CodeQL | Formal penetration testing certification |
