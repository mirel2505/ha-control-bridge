# Features and permissions / Funcții și permisiuni

HA Control 3.3.0 exposes 38 plugin tools in the verified private session. Bridge 0.6.0 reports 22 upstream MCP tools. These counts describe the verified versions, not a guarantee of tool exposure or permissions in every ChatGPT session.

| Capability | Scope |
| --- | --- |
| Read | Eligible states, entity inventory, attributes, logs, configuration projections, registries, statistics, history, Core/Supervisor and supported health data |
| Entity control | 27 typed service actions, validated against actual entity state and limits |
| Structured configuration | 12 domains including automation, script, scene, dashboard, registries, integration and app settings; each domain has its own supported operations |
| YAML | Filtered or exact authorized reads; validated replacement and restoration; managed workspace lifecycle: create, edit, delete, rename, copy and directory operations |
| System | Full backup, eligible Core restart, app start/stop/restart, integration reload and supported unencrypted full restore with recovery backup |
| Recovery | Exact approved plan, validation, backup, readback and manual reconciliation where needed |

## English

The two connection paths are independent. Bridge-only routing is supported for eligible operations when explicitly configured; it does not silently substitute another installation. Read scope all means eligible, filtered data; it does not imply access to secrets, arbitrary API calls or every registry entry. Dashboard changes concern supported existing storage dashboards; registry changes concern existing metadata. App options are restricted to supported scalar log-level fields for authorized apps. Raw YAML outside the permitted subset and unrestricted templates are not supported. Writes require owner approval and applicable local opt-ins. System actions can interrupt service; do not use them as routine connectivity tests.

## Română

Conexiunile HA MCP și Bridge sunt independente. Bridge poate fi folosită drept rută principală pentru operațiile eligibile atunci când este configurată explicit. Full Read nu înseamnă acces la secrete sau toate datele brute. Full Access include cele 27 de acțiuni tipizate asupra entităților, 12 domenii de configurare (cu operații diferite în funcție de domeniu), gestionarea YAML autorizată și operații de sistem suportate. Modificările dashboard vizează dashboard-uri storage existente, metadatele registrelor sunt limitate la subsetul validat, iar opțiunile aplicațiilor au schemă limitată și necesită autorizare. Scrierile se aprobă local. Rezultatele incerte după restart sau restaurare se verifică manual, fără retrimiterea automată a cererii.

<img src="images/access.svg" alt="Read and approved change workflow" width="100%">

[Security](../SECURITY.md) · [Setup](setup.md) · [Known limitations](releases/0.6.0.md).
