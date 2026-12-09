# HA Control Bridge

<img src="ha_control_bridge/icon.png" alt="HA Control Bridge icon" width="128" />

> **Development candidate 0.6.0 / HA Control 3.3.0 — not released.** Main remains the current published version. This branch is not an instruction to install an unapproved update. / Candidat de dezvoltare, nepublicat. Ramura main rămâne versiunea publicată.

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge)

## English

### Your home. Your data. Your approval.

HA Control Bridge connects Home Assistant to HA Control using a separately authenticated MCP endpoint. Start with read-only access. The owner can explicitly enable supported writes; each exact operation requires local approval. Full Read and Full Access describe supported, filtered capabilities, not unrestricted shell, secrets, arbitrary API calls or filesystem access.

### Install

- [Add repository to Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge). In the App Store select HA Control Bridge, install, start and open its local Web UI. The remote listener and writes are off by default. Existing installations should use the normal update; keep their credentials and options.
- For first-time guided remote setup, use your own Tailscale account. Enable HTTPS and authorize Funnel under your tailnet policy. [Tailscale admin console](https://login.tailscale.com/admin/settings/keys): create a short-lived auth key for the dedicated node. Generate the separate Bridge remote token in the local panel, keep it private, enter the key and grant explicit consent to publish the token-protected MCP route. Read access is selected for eligible data; Enable Write is optional and initially off. Follow the local status until an endpoint is shown; the Funnel command alone is not proof of connectivity.
- Open the authenticated HA Control panel supplied with your authorized plugin. In the local Bridge panel, export the connection bundle only after consent and paste it into your own HA Control panel. Run the connection test. The bundle contains a persistent bearer token: never share it or include it in screenshots; clear clipboard. The separate pairing step remains necessary. The personal plugin is not a public catalog listing; a public install link will be added only if approved and verified.
- To allow changes, enable the relevant local Bridge scope and Site access mode. Review every proposed change in local Ingress before execution. Existing YAML outside the managed workspace requires an exact local file allowlist; no wildcard writes. On a connection failure, check both statuses; do not rotate a working token or replay an uncertain write. Use manual reconciliation.

### Capabilities and limits

Filtered inventory, current states, supported history/statistics and diagnostics; typed entity changes; validated structured configuration edits and restores; managed YAML lifecycle and explicitly scoped existing YAML edits; supported backup and system operations. Availability depends on installed versions, owner scopes and Home Assistant APIs. Some operations require manual verification after restart/restore. Protected backup restoration is local. No arbitrary commands, secret access, unsupported schemas or automatic approval. A Supervisor error is not successful completion.

### Validation, updates and troubleshooting

Tested in disposable Core and HAOS with exact candidate source, including fresh install, upgrade, option preservation, Ingress, synthetic write and full restore readback. External transport/hosted identity and physical-device tests are separate from isolated QA. Confirm compatibility and unresolved limitations in release notes before installing. Never expose the raw HTTP backend directly; use the approved managed transport or a trusted HTTPS proxy. Back up HA and keep a separate hosting recovery point before upgrade. Retain the same application identity and connection; follow local restart instructions. If an operation is uncertain, check the actual state before acknowledging; never automatically resend it.

## Română

### Casa ta. Datele tale. Aprobarea ta.

HA Control Bridge conectează Home Assistant la HA Control printr-un endpoint MCP autentificat separat. Accesul pornește doar în citire. Proprietarul poate activa explicit scrierea pentru operațiile suportate; fiecare modificare necesită aprobare locală exactă. Full Read și Full Access reprezintă funcțiile eligibile, filtrate, nu acces nelimitat la comenzi, secrete, API sau fișiere.

### Instalare

- [Adaugă repository-ul în Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge). În App Store selectează HA Control Bridge, instalează, pornește și deschide interfața locală. Listenerul remote și scrierea sunt dezactivate implicit. Pentru instalări existente folosește actualizarea normală și păstrează credențialele și setările.
- Pentru configurarea inițială ghidată, folosește contul propriu Tailscale. Activează HTTPS și permite Funnel în politica tailnet. În [panoul Tailscale](https://login.tailscale.com/admin/settings/keys) creează o cheie de autentificare cu durată scurtă pentru nodul dedicat. Generează tokenul Bridge în panoul local și păstrează-l privat; introdu cheia și autorizează explicit publicarea endpointului MCP protejat. Citirea eligibilă este selectată implicit; Enable Write este opțional și inițial oprit. Urmărește statusul local; succesul comenzii Funnel nu confirmă singur conexiunea externă.
- Deschide panoul HA Control autentificat asociat pluginului autorizat. Exportă pachetul de conectare din Bridge numai cu acord local și lipește-l în propriul panou HA Control. Testează conexiunea. Pachetul conține un token persistent: nu îl partaja, nu îl fotografia și golește clipboardul. Asocierea separată rămâne necesară. Pluginul personal nu este public în catalog; linkul public se adaugă numai după aprobare și verificare.
- Pentru scriere activează permisiunea relevantă în Bridge și modul de acces din Site. Verifică fiecare plan și aprobă-l local în Ingress. Fișierele YAML existente în afara spațiului gestionat necesită o listă explicită de căi; wildcard la scriere nu este suportat. Dacă apare o problemă de conectare, verifică ambele stări; nu reseta automat credențialele și nu repeta scrieri incerte.

### Funcții și limite

Inventar filtrat, stări curente, istoric/statistici și diagnostic eligibile; modificări tipizate de entități; configurare structurată și restaurare pentru subseturi validate; administrare YAML gestionată și editare explicit autorizată; operații suportate de backup și sistem. Disponibilitatea depinde de versiuni, permisiuni și API-urile Home Assistant. Restartul și restaurarea pot necesita verificare manuală; backupurile protejate se restaurează local. Nu oferă comenzi arbitrare, secrete sau aprobări automate. Starea error din Supervisor nu este succes.

### Validare, actualizare și depanare

Candidatul a fost verificat în Core/HAOS izolat, inclusiv instalare nouă, actualizare, păstrarea opțiunilor, Ingress, modificare sintetică și restaurare cu recitire. Validarea transportului extern, identității găzduite și dispozitivelor fizice este separată. Consultă notele de lansare pentru compatibilitate și limitări. Nu expune direct backendul HTTP; folosește transportul aprobat sau proxy HTTPS de încredere. Păstrează backup HA și punct separat de recuperare pentru hosting. Nu schimba identitatea aplicației sau conexiunea fără motiv. Dacă rezultatul unei operații este incert, verifică starea efectivă înainte de confirmare; nu retrimite automat.

## Support / Susținere

Independent community project / proiect independent al comunității. [Buy Me a Coffee](https://buymeacoffee.com/rmirel2505o). Contributions are optional and do not unlock access or features / contribuțiile sunt opționale și nu deblochează funcții sau acces.

## Documentation / Documentație

[Changelog](ha_control_bridge/CHANGELOG.md) · [Setup](docs/setup.md) · [App documentation](ha_control_bridge/DOCS.md) · [Security](SECURITY.md) · [Architecture](docs/architecture.md) · [Transports](docs/transports.md).

### Candidate compatibility / Compatibilitate candidat

| Verified in isolated environment / Verificat în mediu izolat | Result / Rezultat |
| --- | --- |
| HAOS 18.4, Core 2026.12.1, Supervisor 2026.12.0: install and upgrade, options | PASS |
| Full HA restore: registry marker and Bridge options readback | PASS |
| Actual Site–Bridge MCP, synthetic helper, restart and revocation | PASS |
| Admin-only Ingress, non-admin WS and HTTP denial | PASS |
| Official File Editor stop | Unresolved Supervisor error; do not treat as success |
| Hosted identity, external TLS/Funnel, physical devices | Not yet verified for candidate |

The tests do not constitute an independent security audit. Backup of the hosted database is a separate release requirement. Screenshots and public plugin listing are not yet available for this candidate.
