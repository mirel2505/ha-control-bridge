# Installation and connection / Instalare și conectare

Bridge 0.6.0 · Experimental public app · HA Control backend 3.3.0

<img src="images/setup.svg" alt="Four illustrated setup stages" width="100%">

## English

### 1. Requirements

- Home Assistant OS or Supervisor-compatible installation; manifest architectures: amd64 and aarch64.
- An administrator account for local Ingress and authorization.
- For remote access, an independently configured trusted HTTPS endpoint. Managed Tailscale Funnel is optional, not enabled by installation.
- An authorized HA Control panel/plugin is required to use Bridge with ChatGPT. The current ChatGPT plugin is private; no public install link is available.

### 2. Install

[![Add repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge)

Open Settings → Apps (App Store; wording varies by HA version). Add the repository above, select HA Control Bridge, install, start and open Web UI. Check Core status in the local panel. Existing users should select Update and retain all working settings.

### 3. Configure Tailscale (optional)

Use your own Tailscale account. Enable HTTPS and authorize Funnel under your tailnet policy for a dedicated node. In the [Tailscale console](https://login.tailscale.com/admin/settings/keys), generate a short-lived auth key for enrollment. Use Bridge's local token generator to create a separate remote bearer token; the generator does not itself persist or activate it. Enter the key and grant explicit consent in the guided setup. The wizard saves its own options and requests a Bridge-only restart. Verify the resulting HTTPS /mcp endpoint from a separate network. A successful Funnel command does not prove connectivity.

Remote access must use authentication; never expose raw HTTP, port 8099 (local admin Ingress), or the entire HA UI. Custom HTTPS and Cloudflare configurations are supported as externally managed transport options; their interoperability is not universally validated.

### 4. Pair with HA Control

In local Ingress, open **Connect to ChatGPT**, export the private connection bundle after consent, then import it in your own authorized HA Control panel. The bundle contains a persistent bearer token: never paste it into chat, GitHub or screenshots; clear clipboard. Test both connections separately if you use the direct HA MCP connection as well. The optional diagnostic entity fields can remain empty.

### 5. Permissions and use

Read-only is the safe starting mode. Choose selected or eligible full read access; allow YAML reads only as needed. For writes, enable relevant Bridge scopes and HA Control access mode, then review and approve each exact plan locally. Outside the managed workspace, existing YAML write paths must be individually authorized. Never authorize a plan whose effects you do not understand. Never retry a write with an uncertain result until actual state is reconciled.

## Română

### 1. Cerințe

Home Assistant OS sau o instalare compatibilă cu Supervisor, cont administrator pentru Ingress și o conexiune HTTPS proprie dacă dorești acces remote. Manifestul Bridge declară arhitecturile amd64 și aarch64. Pentru conectarea din ChatGPT este necesar un panou HA Control autorizat; pluginul actual este privat, fără link public de instalare.

### 2. Instalare

[Adaugă repository în Home Assistant](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmirel2505%2Fha-control-bridge). Alternativ, în Settings → Apps → App Store adaugă manual `https://github.com/mirel2505/ha-control-bridge` în lista de repository-uri. Instalează HA Control Bridge, pornește și deschide Web UI. Verifică starea conexiunii Core. Dacă ai deja aplicația, folosește Update, păstrând setările și credențialele.

### 3. Configurarea Tailscale (opțional)

Folosește propriul cont Tailscale. Activează HTTPS și permite Funnel în politica tailnet pentru nodul dedicat. Creează în [panoul Tailscale](https://login.tailscale.com/admin/settings/keys) o cheie de înrolare cu durată scurtă. Generează separat tokenul remote Bridge din panoul local; generatorul nu îl salvează sau activează automat. Configurează asistentul, autorizează explicit accesul și repornirea exclusivă a Bridge. Verifică endpointul HTTPS /mcp dintr-o rețea independentă.

Nu expune HTTP brut, interfața locală de administrare (portul 8099) sau întreaga interfață Home Assistant. Custom HTTPS și Cloudflare sunt opțiuni cu proxy configurat extern; compatibilitatea nu este garantată pentru orice mediu.

### 4. Asociere cu HA Control

În Ingress, secțiunea **Connect to ChatGPT**, exportă pachetul privat de conectare după consimțământ și importă-l în panoul HA Control autorizat. Pachetul conține un token persistent: nu îl partaja, nu îl posta în chat sau GitHub și golește clipboardul. Testează conexiunile separat. Entitățile de diagnostic din HA Control pot rămâne neconfigurate.

### 5. Permisiuni și utilizare

Pornește în citire. Configurează domeniul de citire și fișierele YAML eligibile. Activează scrierea doar dacă ai nevoie, atât în HA Control cât și în Bridge, pentru domeniul respectiv. Aprobă local fiecare operație exactă. În afara directorului gestionat, autorizează individual căile YAML existente. Dacă rezultatul unei operații este incert, verifică starea reală înainte de orice reluare.

## Update / Actualizare

Keep your existing identity, credentials and options. No automatic migration to managed Tailscale is required. Native Configuration remains supported; do not edit it concurrently with local permission forms. For local-only operation disable remote access and restart Bridge. / Păstrează identitatea, credențialele și opțiunile; nu este necesară migrarea automată la Tailscale. Pentru acces exclusiv local dezactivează remote și repornește Bridge.

[Features](features.md) · [FAQ](faq.md) · [Transport reference](transports.md) · [Home Assistant Ingress](https://developers.home-assistant.io/docs/apps/presentation/) · [Tailscale Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel).
