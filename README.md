# HA Control · Home Assistant + ChatGPT

<img src="docs/images/overview.svg" alt="HA Control architecture: ChatGPT, authenticated HA Control panel and Home Assistant Bridge with separate local approval" width="100%">

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20the%20project-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/rmirel2505o)

**Bridge 0.6.0 · HA Control 3.3.0 · Public Beta documentation**

[English](#english) · [Română](#română) · [Install / Instalare](docs/setup.md) · [Features](docs/features.md) · [FAQ](docs/faq.md) · [Security](SECURITY.md) · [Changelog](ha_control_bridge/CHANGELOG.md)

> **Availability:** Bridge 0.6.0 is installable from this repository. HA Control 3.3.0 and the ChatGPT plugin are running in an existing private deployment; the public HA Control source package and public plugin listing are not yet available. Installing Bridge alone does not grant access from ChatGPT. This is an independent experimental community project, not an official Home Assistant or OpenAI product.

## English

### Your home. Your data. Your approval.

HA Control is designed to let ChatGPT help you understand and administer Home Assistant through two authenticated connections: the Home Assistant MCP route and the optional HA Control Bridge. Bridge provides scoped inventory, diagnostics, supported YAML and configuration management, and owner-approved operations. No specific sensor or thermostat is required for connection diagnostics.

| Explore | Manage with approval |
| --- | --- |
| Entity states, history, energy and statistics | Supported entity service actions |
| Devices, rooms, floors and integrations | Structured configuration changes |
| Automations, scripts, scenes, dashboards | Authorized YAML and managed files |
| Logs, repairs, system health and backups | Supported app and system operations |

<img src="docs/images/access.svg" alt="Illustration of read-only access versus owner-approved changes" width="100%">

### Install Bridge

1. Use Home Assistant OS or a compatible Supervisor installation. The app manifest lists amd64 and aarch64.
2. Click [Add repository to Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge), or add `https://github.com/mirel2505/ha-control-bridge` manually in the Apps repository manager.
3. Select **HA Control Bridge**, install, start and open its local Web UI. Confirm Core connectivity. Remote access and write permissions are off by default.
4. Configure your own authenticated HTTPS transport. For managed Tailscale, authorize Funnel, use a short-lived enrollment key and generate a dedicated Bridge token.
5. Export the private connection bundle in local Ingress and import it into your own authorized HA Control panel when available. Run the connection test. Enable write permissions only if you need them.

<img src="docs/images/setup.svg" alt="Illustration of the four setup stages: install, connect, pair and choose permissions" width="100%">

[Detailed English and Romanian guide](docs/setup.md) · [Troubleshooting](docs/faq.md)

## Română

### Casa ta. Datele tale. Aprobarea ta.

HA Control este proiectat pentru monitorizarea și administrarea Home Assistant prin ChatGPT, cu acces în citire și operații de scriere aprobate. Bridge oferă acces la inventar, diagnostic, configurații și fișiere autorizate. Nu este necesar niciun senzor sau termostat specific pentru conectare.

**Disponibilitate:** Bridge 0.6.0 poate fi instalat din acest repository. HA Control 3.3.0 și pluginul ChatGPT funcționează într-o implementare privată existentă; pachetul sursă public și listarea publică a pluginului nu sunt încă disponibile. Instalarea Bridge singură nu oferă acces din ChatGPT.

### Instalare rapidă

1. Folosește Home Assistant OS sau o instalare compatibilă cu Supervisor. Manifestul declară amd64 și aarch64.
2. Apasă [Adaugă repository în Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge) sau introdu manual adresa acestui repository în managerul de aplicații.
3. Instalează HA Control Bridge, pornește aplicația și deschide interfața locală. Verifică legătura Core.
4. Configurează transportul HTTPS propriu, de exemplu Tailscale Funnel, și generează un token Bridge separat. Accesul remote și scrierea sunt dezactivate implicit.
5. Exportă pachetul privat de conectare din Ingress și importă-l în panoul HA Control autorizat, când acesta este disponibil. Testează conexiunea, apoi activează numai permisiunile de care ai nevoie.

[Ghid complet de instalare](docs/setup.md#română) · [Funcții și limite](docs/features.md#română) · [Întrebări frecvente](docs/faq.md#română)

## Compatibility and status / Compatibilitate și stare

| Component | Status |
| --- | --- |
| HA Control backend | 3.3.0 — verified in private deployment |
| ChatGPT plugin | 3.3.1 registry label — private |
| Bridge | 0.6.0 — available from this repository |
| HAOS / Core / Supervisor | Isolated tests: 18.4 / 2026.12.1 / 2026.12.0 |
| Architectures | amd64, aarch64 declared; not every device tested |
| Independent security audit | Not completed |
| File Editor stop | Known unverified result; do not assume completion |

Private live verification confirmed both connections and the optional diagnostic setup. This does not establish compatibility with every installation. Public Beta documentation is not a claim that the private plugin is available publicly or that all security gates are fulfilled. Illustrations are explanatory diagrams, not live screenshots. The app's manifest retains its experimental stage.

## Security and privacy / Securitate și confidențialitate

No personal HA credentials, tokens, private URLs or database contents are included in these documentation examples. Create your own credentials and keep them private. Full Read and Full Access describe supported, filtered capabilities, not unrestricted shell, secrets, or arbitrary filesystem access. Each write requires applicable opt-in scopes and local approval. Hosted database recovery and Home Assistant backups are separate. See [security policy](SECURITY.md) and [privacy information](docs/privacy.md).

## Documentation / Documentație

| Guide | Description |
| --- | --- |
| [Setup](docs/setup.md) | English / Romanian installation, pairing and update |
| [Features](docs/features.md) | Capabilities, scopes and limitations |
| [FAQ](docs/faq.md) | Troubleshooting and recovery |
| [Architecture](docs/architecture.md) | Transport and trust boundaries |
| [Transports](docs/transports.md) | Tailscale and trusted HTTPS proxies |
| [App documentation](ha_control_bridge/DOCS.md) | Local app reference |
| [Changelog](ha_control_bridge/CHANGELOG.md) | Version history |
| [Release notes 0.6.0](docs/releases/0.6.0.md) | Evidence and known limits |
| [Security](SECURITY.md) · [Privacy](docs/privacy.md) | Responsible reporting and data handling |

## Support / Susținere

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/rmirel2505o)

If this project helps you, you can optionally support its development. Donations do not unlock access or features. / Dacă proiectul îți este util, poți susține dezvoltarea. Donațiile sunt opționale și nu deblochează acces sau funcții.

[Report a non-sensitive issue](https://github.com/mirel2505/ha-control-bridge/issues). Never attach tokens, connection bundles, real entity inventories, private endpoints or unredacted logs. For security reports use the private method described in [SECURITY.md](SECURITY.md).

## Source and distribution / Sursă și distribuție

This repository distributes the Bridge app. A separate clean HA Control source release and a public plugin installation link will be linked here only when available. No general open-source license has been selected; do not infer redistribution rights from public repository visibility. Existing third-party licenses remain applicable.
