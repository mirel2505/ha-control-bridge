"""Local read-only Bridge and Ingress handler."""
import html
import json
import os
import re
import secrets
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, parse_qs
from collections import Counter

VERSION = "0.7.5"
REMOTE_STATUS = {"status": "Starting", "endpoint": ""}
BASE = "http://supervisor/core/api/"
INGRESS_IP = "172.30.32.2"
MAX_BYTES = 8 * 1024 * 1024
ENTITY = re.compile(r"(?:sensor|binary_sensor|climate)\.[a-z0-9_]{1,150}\Z")
ALL_ENTITY = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]{1,150}\Z")
TEMPLATE = Path(__file__).with_name("index.html").read_text(encoding="utf-8")


class BridgeError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_core(path, token=None, opener=None):
    if path not in ("", "config", "states", "services") and not (
        path.startswith("states/") and ALL_ENTITY.fullmatch(path[7:])
    ):
        raise BridgeError("OPERATION_NOT_ALLOWED")
    token = os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:
        raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    req = Request(BASE + path, method="GET",
                  headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    try:
        with opener.open(req, timeout=8) as response:
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise BridgeError("RESPONSE_TOO_LARGE")
            return json.loads(raw)
    except HTTPError as e:
        raise BridgeError({401: "AUTHENTICATION_FAILED", 403: "PERMISSION_DENIED",
                           404: "NOT_FOUND"}.get(e.code, "UPSTREAM_HTTP_" + str(e.code))) from None
    except (URLError, TimeoutError, OSError):
        raise BridgeError("UPSTREAM_UNREACHABLE") from None
    except (ValueError, UnicodeError):
        raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None


def connection(read=read_core):
    result = {"bridge_version": VERSION, "mode": "local_only",
              "remote_enabled": False, "writes_enabled": False}
    try:
        data = read("config")
        if not isinstance(data, dict) or not isinstance(data.get("version"), str):
            raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        result.update(connected=True, core_version=data["version"])
    except BridgeError as e:
        result.update(connected=False, error=str(e))
    return result


def inventory(read=read_core):
    rows = read("states")
    if not isinstance(rows, list):
        raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    counts = Counter()
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("entity_id"), str):
            counts[row["entity_id"].partition(".")[0]] += 1
    return {"total": sum(counts.values()), "domains": dict(sorted(counts.items()))}


def entity_state(entity_id, read=read_core):
    if not ENTITY.fullmatch(entity_id):
        raise BridgeError("INVALID_ENTITY_ID")
    row = read("states/" + entity_id)
    if not isinstance(row, dict) or row.get("entity_id") != entity_id:
        raise BridgeError("INVALID_UPSTREAM_RESPONSE")
    attrs = row.get("attributes")
    attrs = attrs if isinstance(attrs, dict) else {}
    return {"entity_id": entity_id, "state": row.get("state"),
            "last_changed": row.get("last_changed"), "last_updated": row.get("last_updated"),
            "unit_of_measurement": attrs.get("unit_of_measurement"),
            "current_temperature": attrs.get("current_temperature")}


def escape(value):
    return html.escape(str(value), quote=True)


def render_write_plans():
    from bridge_actions import PLANS
    cards = []
    pending=PLANS.local_pending()
    selectable=sum(1 for row in pending if PLANS.batch_eligible(row))
    for row in pending:
        identifier, nonce = escape(row["id"]), escape(row["nonce"])
        operation=row["operation"]
        op = escape(json.dumps(operation, ensure_ascii=False, indent=2))
        if operation.get("kind")=="system" and operation.get("action") in ("install_update","install_latest_update"):
            prior=operation.get("prior",{})
            warning='<br><strong>Ultima versiune disponibilă:</strong> furnizorul nu permite fixarea versiunii. Versiunea afișată este cea așteptată, nu garantată.' if operation["action"]=="install_latest_update" else ""
            summary='<p><strong>Actualizare '+escape(operation["target"])+'</strong><br>'+escape(prior.get("installed_version","?"))+' → '+escape(operation["version"])+warning+'<br>Backup înainte de actualizare: '+("Da" if operation["backup"] else "Nu solicitat")+'</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action") in ("skip_update","clear_skipped_update"):
            label="Ignoră actualizarea" if operation["action"]=="skip_update" else "Reactivează actualizarea ignorată"
            summary='<p><strong>'+label+': '+escape(operation["target"])+'</strong><br>Versiune: '+escape(operation["version"])+'</p><p>Nu instalează actualizări. Versiunea este reverificată înainte și după apel; API-ul nativ nu poate fixa atomic versiunea.</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action") in ("marketplace_install","marketplace_uninstall"):
            prior=operation.get("prior",{})
            label="Instalare" if operation["action"]=="marketplace_install" else "Dezinstalare"
            summary='<p><strong>'+label+' Marketplace: '+escape(prior.get("full_name","?"))+'</strong><br>Versiune: '+escape(operation["version"])+' · Domeniu: '+escape(prior.get("domain","?"))+'</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action") in ("app_install","app_uninstall"):
            install=operation["action"]=="app_install"
            label="Instalare add-on" if install else "Dezinstalare add-on"
            warning="Se instalează ultima versiune disponibilă; versiunea afișată este cea așteptată, nu garantată." if install else "Se păstrează folderul public app_config. Datele private ale aplicației pot fi pierdute."
            summary='<p><strong>'+label+': '+escape(operation["target"])+'</strong><br>Versiune: '+escape(operation["version"])+'</p><p>'+warning+'</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="managed_file" and operation.get("path","").startswith(("blueprints/","packages/")):
            summary='<p><strong>Fișier sursă: '+escape(operation["path"])+'</strong></p><p>Verifică dependențele înainte de aprobare. Se păstrează o copie exactă a conținutului. Nu se reîncarcă automat configurația. Ștergerea unui Blueprint folosește protecția nativă in-use; renumirea unui Blueprint cere copiere și ștergere separate. Packages pot afecta entități la reîncărcare; restaurarea fișierului nu garantează identitatea sau istoricul.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="configuration" and "blueprint_evidence" in operation:
            summary='<p><strong>Instanță Blueprint: '+escape(operation["config_id"])+'</strong></p><p>Se verifică configurația expandată de Home Assistant, înainte și după scriere. Blueprint-ul sursă nu este modificat. Ștergerea poate elimina identitatea entității; restaurarea configurației nu garantează identitatea sau istoricul asociat. Nu se confirmă comportamentul la rulare.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="yaml" and "patch" in operation:
            patch=operation["patch"]
            edits=patch.get("edits",[patch])
            def patch_line(e):
                label=escape(json.dumps(e["node_path"],ensure_ascii=False))
                if "entry_index" in e:
                    label+=" · "+("Adăugare" if e["prior"]=="" else "Eliminare")+" · poziție "+str(e["entry_index"]+1)
                    before=e["prior"] or "(absent)"
                    after=e["value"] or "(absent)"
                else:before,after=e["prior"],e["value"]
                return '<li>'+label+'<br>Anterior: '+escape(before)+' → Solicitat: '+escape(after)+'</li>'
            lines="".join(patch_line(e) for e in edits)
            blueprint_notice='<p>Intrările Blueprint existente pot schimba comportamentul automatizării. Fișierul Blueprint nu este rescris; validarea configurației nu garantează comportamentul la rulare.</p>' if any(len(e["node_path"])>=3 and e["node_path"][-3:-1]==["use_blueprint","input"] for e in edits) else ""
            package_notice='<p>Modificarea Packages poate elimina sau recrea entități la reîncărcare. Se restaurează fișierul, nu identitatea sau istoricul entității. Validarea nativă nu confirmă încărcarea efectivă a fiecărui pachet.</p>' if any(e["node_path"]==["homeassistant","packages"] for e in edits) else ""
            entry_notice='<p>Adăugarea sau eliminarea unei condiții de timp poate schimba comportamentul automatizării. O opțiune vizuală poate modifica afișarea sau valorile implicite. Validarea Core nu confirmă comportamentul la rulare ori randarea cardului.</p>' if any("entry_index" in e for e in edits) else ""
            summary='<p><strong>Editare punctuală YAML: '+escape(operation["path"])+'</strong></p><ul>'+lines+'</ul>'+blueprint_notice+package_notice+entry_notice+'<p>Toate modificările din acest fișier sunt aplicate împreună. Restul fișierului rămâne identic. Configurația Home Assistant este verificată înainte și după scriere; revenirea este condiționată de amprenta exactă.</p><details><summary>Amprente exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action")=="native_config_patch":
            summary='<p><strong>Editare punctuală automatizare / script: '+escape(operation["target"])+'</strong></p><p>Numai câmpurile enumerate sunt modificate. Home Assistant validează configurația integrală și poate reîncărca automatizări sau scripturi. Amprenta verifică obiectul țintă, nu fișierul YAML byte cu byte sau comportamentul la rulare. Revenirea necesită o aprobare nouă și amprenta exactă.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action")=="dashboard_patch":
            summary='<p><strong>Modificare punctuală dashboard: '+escape(operation["target"])+'</strong></p><p>Câmpurile neatinse sunt păstrate și verificate prin amprenta configurației integrale. Eliminarea unei pagini sau secțiuni ori mutarea cardurilor poate afecta afișarea, contextul și legăturile existente; referințele externe nu sunt verificate exhaustiv. Mutarea păstrează obiectul cardului integral, fără a-l executa.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action")=="ssh_maintenance":
            summary='<p><strong>Repornire Home Assistant Core prin SSH</strong></p><p>Comandă fixă: ha core restart. Necesită Full Access, confirmare exactă și configurație validă. Poate întrerupe Home Assistant. Nu se repetă și nu există revenire automată la API după trimitere. Confirmarea repornirii este separată.</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action")=="restore_full":
            summary='<p><strong>Restaurare completă: '+escape(operation["target"])+'</strong><br>Backup de revenire: '+escape(operation["recovery_backup"])+'</p><p>Poate întrerupe Home Assistant și aplicațiile. Se verifică numai metadatele ambelor copii locale; integritatea arhivei și restaurarea nu sunt garantate. Nu se reexecută automat.</p><details><summary>Detalii exacte</summary><pre>'+op+'</pre></details>'
        elif operation.get("kind")=="system" and operation.get("action")=="backup_partial":
            summary='<p><strong>Backup parțial local</strong></p><p>Numai componentele selectate; include baza de date dacă este selectat Home Assistant. Arhiva poate conține date private și nu este descărcată. Nu șterge și nu restaurează alte backupuri. Poate consuma spațiu și resurse.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action")=="template_create":
            message="Oglindă numerică, aceeași unitate; valoarea indisponibilă nu devine zero." if operation.get("target")=="sensor" else "Predicat binar; dacă sursa devine indisponibilă, is_state returnează fals."
            summary='<p><strong>Creare Template '+escape(operation["target"])+'</strong></p><p>'+message+' Nu execută servicii. Crearea nu se repetă automat dacă rezultatul este incert.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action")=="group_create":
            summary='<p><strong>Creare grup nativ: '+escape(operation["target"])+'</strong></p><p>Se creează o integrare Group nouă cu membrii exacți indicați. Membrii nu sunt ascunși. Nu se execută comenzi asupra lor. Eliminarea ulterioară nu este automată.</p><pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action") in ("registry_create","registry_delete","integration_enable","integration_disable"):
            action=operation["action"]
            labels={"registry_create":"Creare registru","registry_delete":"Ștergere registru","integration_enable":"Activare integrare","integration_disable":"Dezactivare integrare"}
            warning="<p>Ștergere ireversibilă: ID-ul și referințele dinamice/YAML nu sunt garantat recuperabile. Sunt verificate asocierile native și referințele statice disponibile în contractul curent; planurile vechi necesită reaprobare pentru verificarea extinsă. Referințele dinamice/YAML rămân neexhaustive.</p>" if action=="registry_delete" else "<p>Poate întrerupe funcționarea dispozitivelor și automatizărilor. Nu se repornește automat Home Assistant.</p>" if action.startswith("integration_") else "<p>ID-ul nou este atribuit de Home Assistant.</p>"
            summary='<p><strong>'+labels[action]+': '+escape(operation["target"])+'</strong></p>'+warning+'<pre>'+op+'</pre>'
        elif operation.get("kind")=="system" and operation.get("action") in ("helper_create","helper_update","helper_delete"):
            labels={"helper_create":"Creare","helper_update":"Modificare","helper_delete":"Ștergere"}
            label=labels[operation["action"]]
            warning="<p>ID-ul nou este atribuit de Home Assistant.</p>" if operation["action"]=="helper_create" else "<p>Referințele native și dashboardurile storage listate sunt reverificate înainte de executare. Referințele dinamice, dashboardul implicit și fișierele externe pot rămâne nedetectate. Ștergerea nu este garantat reversibilă.</p>" if operation["action"]=="helper_delete" else ""
            if operation["target"].split(".")[0]=="schedule":warning+="<p>Intervalele și atributele active pot influența automatizările care folosesc acest Schedule.</p>"
            summary='<p><strong>'+label+' helper: '+escape(operation["target"])+'</strong></p>'+warning+'<pre>'+op+'</pre>'
        else:
            summary='<pre>'+op+'</pre>'
        if row["stage"]=="pending":
            buttons='<button name="decision" value="approve">Aprobă modificarea exactă</button> <button name="decision" value="reject">Respinge</button>'
        elif row["stage"]=="approved":
            buttons='<p>Aprobată, încă neexecutată. Poți retrage aprobarea.</p><button name="decision" value="reject">Retrage aprobarea</button>'
        else:
            buttons='<p>Verifică rezultatul în Home Assistant. Închiderea manuală nu înseamnă succes și nu repetă operația.</p><button name="decision" value="acknowledge">Am verificat manual — deblochează</button>'
        stage_label={"pending":"Necesită aprobare","approved":"Aprobată · neexecutată","uncertain":"Rezultat incert"}.get(row["stage"],"Neverificată")
        selection=""
        if selectable>=2 and PLANS.batch_eligible(row):
            selection='<label class="consent"><input type="checkbox" name="selection" form="selected-approval" value="'+identifier+':'+nonce+'">Include această modificare exactă în aprobarea selectată</label>'
        cards.append('<div class="panel"><strong>'+escape(stage_label)+'</strong><p>Plan '+identifier+'</p>'+summary+selection+'<form method="post" action="./approve"><input type="hidden" name="id" value="'+identifier+'"><input type="hidden" name="nonce" value="'+nonce+'">'+buttons+'</form></div>')
    bulk='<form id="selected-approval" method="post" action="./approve-selected"><p class="help">Selectează explicit 2–8 modificări pentru entități diferite. Aprobarea nu execută comenzile; fiecare cerere rămâne verificată separat înainte de executare.</p><button type="submit">Aprobă modificările selectate</button></form>' if selectable>=2 else ""
    return '<p>'+str(len(cards))+' cereri care necesită atenție. Verifică fiecare modificare exactă; nu repeta o cerere incertă.</p>'+"".join(cards)+bulk if cards else '<div class="pending-empty">Nu există cereri în așteptare.</div>'


def render_setup():
    from setup_wizard import fresh, stored_options, issue_nonce
    try:
        options=stored_options()
        if not fresh(options):return ""
    except BridgeError:
        return '<section class="panel"><h2>Setup</h2><p>Cannot read configuration from Supervisor. Use the native Configuration tab.</p></section>'
    nonce=escape(issue_nonce())
    from pairing import panel_url
    saved_panel=escape(panel_url(options.get("control_panel_url","")) or "")
    return ('<section class="panel setup-panel" id="setup"><h2>1. Set up Bridge</h2>'
            '<p>Configure a dedicated Tailscale connection. Full eligible read access is enabled after pairing.</p>'
            '<form method="post" action="./setup" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+nonce+'">'
            '<label for="setup-token">Remote Token</label>'
            '<input id="setup-token" name="remote_token" type="password" minlength="43" maxlength="128" required autocomplete="new-password" spellcheck="false">'
            '<button type="button" id="generate-setup-token">Generate secure token</button> '
            '<button type="button" id="copy-setup-token">Copy token</button>'
            '<p id="setup-token-message" role="status"></p>'
            '<label for="setup-key">Tailscale Auth Key</label>'
            '<input id="setup-key" name="tailscale_auth_key" type="password" maxlength="267" required autocomplete="new-password" spellcheck="false">'
            '<p><a href="https://login.tailscale.com/admin/settings/keys" target="_blank" rel="noopener noreferrer">Generate Tailscale Auth Key</a> · '
            '<a href="https://tailscale.com/kb/1223/funnel" target="_blank" rel="noopener noreferrer">Funnel requirements</a></p>'
            '<details><summary>Optional: link to your private HA Control panel</summary>'
            '<label for="setup-panel-url">HTTPS panel origin (optional)</label>'
            '<input id="setup-panel-url" name="control_panel_url" type="url" maxlength="512" value="'+saved_panel+'" placeholder="https://your-panel.example.org/" autocomplete="off" spellcheck="false">'
            '<small>Navigation only. No tokens or query parameters. This does not install or connect the ChatGPT plugin.</small></details>'
            '<p><label><input type="checkbox" name="enable_write" value="on"> Enable Write</label><br>'
            '<small>Allow supported entity changes after exact local approval. File writes still require an explicit file scope.</small></p>'
            '<p><label><input type="checkbox" name="consent" value="yes" required> I authorize the token-protected MCP endpoint through Tailscale Funnel.</label></p>'
            '<button type="submit">Save &amp; connect</button></form></section>')


def render_yaml_scope():
    from scope_setup import scope_form
    try:
        form=scope_form()
    except BridgeError:
        return ""
    if form is None:return ""
    return ('<section class="panel"><h2>YAML file permissions</h2>'
            '<p>Authorize exact existing YAML paths, one per line. No wildcards or secret files. '
            'Save freezes remote changes until Bridge restarts. Approve or resolve pending plans first.</p>'
            '<form method="post" action="./yaml-scope" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+escape(form["nonce"])+'">'
            '<label for="yaml-paths">Authorized paths</label>'
            '<textarea id="yaml-paths" name="paths" rows="5" maxlength="16000">'+escape("\n".join(form["paths"]))+'</textarea>'
            '<p><label><input type="checkbox" name="consent" value="yes" required> I authorize these exact paths and a Bridge-only restart.</label></p>'
            '<button type="submit">Save &amp; restart Bridge</button></form></section>')

def configured_panel_link():
    from pairing import panel_url
    from setup_wizard import stored_options
    try:
        url=panel_url(stored_options().get("control_panel_url",""))
        if url:return '<p><a href="'+escape(url)+'" target="_blank" rel="noopener noreferrer">Open configured HA Control panel ('+escape(url)+')</a></p>'
    except BridgeError:pass
    return '<p class="help">Optional: set <code>control_panel_url</code> to the HTTPS origin of your private HA Control panel in the app Configuration tab. No personal URL is built into this app.</p>'

def render_permissions():
    from permission_setup import form
    try:info=form()
    except BridgeError:return '<section class="panel"><h2>Nivel de acces</h2><p>Permisiunile nu sunt disponibile. Folosește fila Configuration.</p></section>'
    if info is None:return '<section class="panel"><h2>Nivel de acces</h2><p>Activează întâi conexiunea pentru citire extinsă.</p></section>'
    def checked(k):return " checked" if info[k] else ""
    choices=[("read_only","Doar citire"),("selected","Acces restricționat"),("approved","Acces complet eligibil · cu aprobare locală")]
    modes="".join('<option value="'+key+'"'+(" selected" if info["mode"]==key else "")+'>'+label+'</option>' for key,label in choices)
    presets=[("read","Read","Doar citire"),("read_write","Read/Write","Citire și modificări"),("full_access","Full Access","Include administrarea sistemului")]
    preset_options="".join('<label class="access-option"><input type="radio" name="preset" value="'+key+'" required'+(" checked" if info["preset"]==key else "")+'><span><strong>'+label+'</strong><small>'+description+'</small></span></label>' for key,label,description in presets)
    current=next((label for key,label,_ in presets if info["preset"]==key),"Personalizat")
    primary=('<section class="panel"><div class="section-top"><h2>Nivel de acces</h2><small>Local: <strong>'+escape(current)+'</strong></small></div>'
            '<form method="post" action="./permissions" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+escape(info["nonce"])+'">'
            '<fieldset><legend>Alege nivelul de acces ChatGPT</legend><div class="access-options">'+preset_options+'</div></fieldset>'
            '<p class="help">Plafonul contului și autorizările pentru fișiere sensibile rămân valabile. Modificările necesită aprobare locală.</p>'
            '<label class="consent"><input type="checkbox" name="consent" value="yes" required> Autorizez nivelul ales și repornirea exclusivă a Bridge.</label>'
            '<button type="submit">Salvează accesul</button></form>')
    return primary+('<details><summary>Politică personalizată (avansat)</summary>'
            '<p>Citire: '+escape(info["read_scope"])+' · Scriere: '+escape(info["mode"])+'</p>'
            '<form method="post" action="./permissions" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+escape(info["nonce"])+'">'
            '<label for="write-mode">Acces ChatGPT local</label><select id="write-mode" name="mode">'+modes+'</select>'
            '<details><summary>Permisiuni avansate</summary><label for="write-entities">Exact writable entity IDs (selected mode, one per line)</label><textarea id="write-entities" name="write_entities" rows="5" maxlength="22000">'+escape("\n".join(info["write_entities"]))+'</textarea>'
            '<p>Advanced permissions are active only with approved write and full eligible read. Change these options only in approved mode.</p>'
            '<p><label><input type="checkbox" name="managed"'+checked("managed")+'> Managed files</label></p>'
            '<p><label><input type="checkbox" name="config"'+checked("config")+'> Structured configuration</label></p>'
            '<p><label><input type="checkbox" name="system"'+checked("system")+'> System operations (backup, restart, restore)</label></p>'
            '<label for="app-slugs">Eligible app option slugs (one per line)</label>'
            '<textarea id="app-slugs" name="app_slugs" rows="3" maxlength="1700">'+escape("\n".join(info["app_slugs"]))+'</textarea>'
            '<p><small>Never enter passwords or tokens here. Selected mode edits the exact entity list; file permissions are managed separately below. Read-only retains but disables the saved write policy. A running or uncertain operation must be resolved first.</small></p></details>'
            '<p><label><input type="checkbox" name="consent" value="yes" required> Autorizez politica afișată și repornirea exclusivă a Bridge.</label></p>'
            '<button type="submit">Salvează politica avansată</button></form></details></section>')

def render_pairing():
    from pairing import form
    link=configured_panel_link()
    info=form()
    if info is None:return '<p>Start the remote connection first. Then return here to pair with your account.</p>'+link
    return ('<p>Transport: '+escape(info["mode"])+' · Read scope: '+escape(info["read_scope"])+' · Local writes: '+("enabled, exact approval required" if info["writes_enabled"] else "disabled")+'</p>'
            '<p>Export one private connection bundle, then paste it in the authenticated HA Control panel. For an existing connection, use the same endpoint and the verified reconnect option. No Tailscale key is included. This does not enable writes or install the ChatGPT plugin.</p>'+link+
            '<form method="post" action="./pairing" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+escape(info["nonce"])+'">'
            '<p><label><input type="checkbox" name="consent" value="yes" required> I authorize exporting my existing Bridge bearer token. I will paste it only into my own authenticated HA Control panel and clear the clipboard afterwards.</label></p>'
            '<button type="submit">Export connection bundle</button></form>')

def render_pairing_export(bundle,nonce):
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Private connection bundle</title><style>body{font:16px system-ui;margin:20px;max-width:760px}textarea{width:100%;box-sizing:border-box}button{padding:10px;margin:6px}</style>'
            '<h1>Private connection bundle</h1><p>This contains your existing long-lived Bridge token. Do not send it in chat, email or screenshots. The export confirmation was one-time; the credential itself does not expire here.</p>'
            '<input id="bundle" type="password" style="width:100%;box-sizing:border-box" readonly autocomplete="off" spellcheck="false" value="'+escape(bundle)+'">'
            '<button id="copy" type="button">Copy bundle</button><button id="clear" type="button">Clear</button><p id="message" role="status"></p><p><a href="./">Return to local Control Panel</a></p>'+configured_panel_link()+
            '<script nonce="'+escape(nonce)+'">"use strict";const f=document.getElementById("bundle"),m=document.getElementById("message");'
            'document.getElementById("copy").onclick=async()=>{if(!f.value)return;try{await navigator.clipboard.writeText(f.value);m.textContent="Copied. Paste into your authenticated HA Control panel, then clear the clipboard.";}catch{f.type="text";f.focus();f.select();m.textContent="Clipboard unavailable. The private bundle is now visible; select and copy it manually.";}};'
            'document.getElementById("clear").onclick=()=>{f.value="";f.removeAttribute("value");f.type="password";m.textContent="Cleared from this page, not from the clipboard or saved settings.";};'
            'window.addEventListener("pagehide",()=>{f.value="";f.removeAttribute("value");});</script></html>')

def render_local_diagnostics(check=False):
    from panel_state import form, FIELDS, probe
    try:
        data=form()
    except BridgeError:
        return '<section class="panel" id="local-diagnostics"><h2>Optional diagnostics</h2><p>Local diagnostic settings unavailable. Existing connections are unchanged.</p></section>'
    labels={"sensor":"Reference sensor","supply":"Flow temperature","returnSensor":"Return temperature","thermostat":"Reference thermostat","secondThermostat":"Second thermostat"}
    status={r["field"]:r["status"] for r in probe(data["entities"],entity_state)} if check else {key:("not_checked" if data["entities"].get(key) else "not_configured") for key in FIELDS}
    labels_status={"not_checked":"Neverificat","not_configured":"Neconfigurat","passed":"Verificat","failed":"Indisponibil"}

    inputs="".join('<label for="diag-'+key+'">'+labels[key]+'</label><input id="diag-'+key+'" name="'+key+'" value="'+escape(data["entities"].get(key,""))+'" maxlength="165" placeholder="'+domain+'.example" autocomplete="off"><small>'+escape(labels_status.get(status[key],"Neverificat"))+'</small><p></p>' for key,domain in FIELDS.items())
    checked=" checked" if data["share"] else ""
    return ('<section class="panel" id="local-diagnostics"><h2>Optional diagnostic entities / Entități de diagnostic</h2>'
            '<p>All five fields are optional. Missing selections never block the connection. Clear a field to remove it. Only current-state probes are performed here.</p>'
            '<form method="get" action="./#local-diagnostics"><button type="submit" class="secondary" name="diagnostics" value="1">Verifică entitățile salvate</button></form>'
            '<form method="post" action="./diagnostic-settings" autocomplete="off"><input type="hidden" name="nonce" value="'+escape(data["nonce"])+'">'+inputs+
            '<p><label><input type="checkbox" name="share"'+checked+'> Share these selections with the authenticated full-read Bridge client</label></p>'
            '<small>HA Control 3.4.0 can use shared selections when Bridge is its explicitly configured primary connection. Existing direct HA connections and their diagnostic settings are unchanged. No token is exported. Older clients ignore this additional status field.</small>'
            '<p><label><input type="checkbox" name="consent" value="yes" required> Save this local diagnostic configuration</label></p>'
            '<button type="submit">Save diagnostics</button></form></section>')


def render_read_policy():
    from read_scope_setup import form
    try:info=form()
    except BridgeError:return '<section class="panel"><h2>Read permissions</h2><p>Read policy unavailable.</p></section>'
    if info is None:return ""
    choices="".join('<option value="'+key+'"'+(" selected" if info["scope"]==key else "")+'>'+label+'</option>' for key,label in (("selected","Selected entities"),("all","Full eligible read")))
    paused='<p role="status">Remote requests paused. Restart Bridge to apply saved changes.</p>' if info["paused"] else ""
    return ('<section class="panel" id="read-policy"><h2>Read permissions / Permisiuni citire</h2>'+paused+
            '<p>Configure eligible remote reads. Write permissions are unchanged; incompatible changes are rejected. Resolve active plans first.</p>'
            '<form method="post" action="./read-policy" autocomplete="off">'
            '<input type="hidden" name="nonce" value="'+escape(info["nonce"])+'">'
            '<label for="read-mode">Read scope</label><select id="read-mode" name="scope">'+choices+'</select>'
            '<label for="read-entities">Selected entity IDs, one per line</label><textarea id="read-entities" name="entities" rows="5" maxlength="22000">'+escape("\n".join(info["entities"]))+'</textarea>'
            '<label for="read-yaml">Eligible YAML paths, one per line (empty disables YAML; * enables filtered eligible files)</label><textarea id="read-yaml" name="yaml" rows="4" maxlength="52000">'+escape("\n".join(info["yaml"]))+'</textarea>'
            '<label for="read-yaml-raw">Fișiere YAML exacte, fără permisiune de scriere (unul pe linie, fără wildcard)</label><textarea id="read-yaml-raw" name="raw_yaml" rows="3" maxlength="16000">'+escape("\n".join(info.get("raw_yaml",[])))+'</textarea>'
            '<p><small>Fișierele trebuie să fie incluse și în lista de citire. Conținutul sensibil și neeligibil rămâne blocat.</small></p>'
            '<p><label><input type="checkbox" name="consent" value="yes" required> I authorize the displayed read policy and a Bridge-only restart.</label></p>'
            '<button type="submit">Save read policy</button></form></section>')

def render_local_history():
    from bridge_actions import PLANS
    with PLANS.lock:
        journal=PLANS.system_journal
        if journal is None:return '<p>Persistent operation journal unavailable. No success is assumed.</p>'
        try:
            consistency=journal.consistency_summary()
            if consistency.get("payloads_valid") is False:
                return '<p>Istoric local neverificat: conținutul jurnalului este nevalid sau scanarea incompletă. Nicio reușită nu este presupusă.</p>'
            rows=journal.local_history(detail=True)
        except BridgeError:return '<p>Persistent operation journal unavailable.</p>'
    diagnostic='<p>Consistența structurală a jurnalului: '+("fără neconcordanțe detectate" if consistency.get("consistent") is True else "neconcordanțe sau stare neverificată")+'. Nu confirmă executarea operațiilor.</p>'
    if not rows:return diagnostic+'<p>Nu există operațiuni în istoric.</p>'
    labels={"done":"Finalizată în jurnal","failed":"Respinsă sau eșuată","expired":"Expirată","running":"În curs","uncertain":"Rezultat incert","acknowledged_uncertain":"Incert · verificat manual"}
    kinds={"entity":"Entitate","configuration":"Configurație","yaml":"Fișier YAML","managed_file":"Fișier gestionat","system":"Administrare"}
    actions={"backup_partial":"Backup parțial","registry_create":"Creare zonă / etaj / etichetă","registry_delete":"Ștergere zonă / etaj / etichetă","integration_enable":"Activare integrare","integration_disable":"Dezactivare integrare","group_create":"Creare grup","template_create":"Creare helper Template","backup_full":"Backup complet","restart_core":"Repornire Core","ssh_maintenance":"Mentenanță prin SSH","app_start":"Pornire add-on","app_stop":"Oprire add-on","app_restart":"Repornire add-on","install_update":"Actualizare","install_latest_update":"Actualizare la ultima versiune","skip_update":"Ignorare actualizare","clear_skipped_update":"Reactivare actualizare","app_install":"Instalare add-on","app_uninstall":"Dezinstalare add-on","dashboard_patch":"Editare dashboard","native_config_patch":"Editare punctuală automatizare / script","helper_create":"Creare helper","helper_update":"Editare helper","helper_delete":"Ștergere helper","reload_integration":"Reîncărcare integrare","restore_full":"Restaurare completă","marketplace_install":"Instalare Marketplace","marketplace_uninstall":"Dezinstalare Marketplace","update":"Modificare","create":"Creare","delete":"Ștergere"}
    items=[]
    for row in rows:
        detail=row.get("detail",{})
        action=detail.get("action")
        title=actions.get(action,action or kinds.get(row["kind"],"Operațiune"))
        target=detail.get("target")
        heading=escape(title)+(" · "+escape(target) if target else "")
        lines=[]
        for key,label in (("before","Anterior"),("requested","Solicitat"),("verified","Verificat")):
            if detail.get(key) is not None:lines.append(label+": "+escape(detail[key]))
        values="<p>"+" · ".join(lines)+"</p>" if lines else ""
        items.append('<li><strong>'+heading+'</strong><p>'+escape(labels.get(row["stage"],row["stage"]))+'</p>'+values+'<details><summary>Identificator</summary><code>'+escape(row["id"])+'</code><br><small>Expirarea planului (Unix): '+escape(row["expires"])+'</small></details></li>')
    return diagnostic+'<p>Istoric local: starea salvată nu reprezintă o verificare nouă a sistemului.</p><ul>'+"".join(items)+'</ul>'


def render_ssh_transport():
    from ssh_transport import view
    state=view()
    intro='<div id="ssh-transport"><h3>Verificare conexiune SSH</h3><p>Destinație locală: core-ssh:22 (Terminal &amp; SSH). Nu se folosește un port public.</p>'
    if state["status"]=="identity_required":
        return intro+'<p>Generează mai întâi cheia pentru scriere.</p></div>'
    if state["status"]=="unavailable":
        return intro+'<p>Stocarea sau identitatea serverului nu poate fi verificată.</p></div>'
    if state["status"]=="not_pinned":
        return intro+'<p>Obține amprenta SHA256 a cheii Ed25519 a serverului Terminal &amp; SSH dintr-o conexiune deja verificată (de exemplu cea a celuilalt AI). Nu accepta o amprentă dintr-o sursă necunoscută.</p><form method="post" action="ssh-transport"><input type="hidden" name="nonce" value="'+escape(state["pin_nonce"])+'"><label for="ssh-host-fingerprint">Amprenta verificată a serverului SSH</label><input id="ssh-host-fingerprint" name="fingerprint" maxlength="50" required autocomplete="off" spellcheck="false" placeholder="SHA256:..."><button name="action" value="pin">Confirmă identitatea serverului</button></form></div>'
    last=state["last_test"]
    result='<p>Conexiunea nu a fost verificată în procesul actual.</p>'
    if last:
        label="Autentificare SSH reușită" if last["status"]=="authenticated" else "Autentificare SSH nereușită"
        result='<p><strong>'+label+'</strong> · '+escape(last["checked_at"])+'</p><p>Testul nu validează scrierea sau permisiunile din HA.</p>'
    return intro+'<p>Identitate server fixată: <code>'+escape(state["host_fingerprint"])+'</code></p>'+result+'<form method="post" action="ssh-transport"><input type="hidden" name="nonce" value="'+escape(state["test_nonce"])+'"><button name="action" value="test">Testează conexiunea SSH</button></form><details><summary>Înlocuire identitate server</summary><p>Elimină numai amprenta locală a serverului. Nu șterge cheia autorizată din Terminal &amp; SSH. Va fi necesară o confirmare nouă.</p><form method="post" action="ssh-transport"><input type="hidden" name="nonce" value="'+escape(state["forget_nonce"])+'"><button name="action" value="forget">Elimină amprenta serverului</button></form></details></div>'


def render_ssh_identity():
    from ssh_identity import view
    state=view()
    intro='<section class="panel" id="ssh-identity"><h2>Scriere prin Terminal &amp; SSH</h2>'
    steps='<h3>Instrucțiuni de conectare</h3><ol><li>Generează cheia din acest panou HA Control.</li><li>Copiază cheia publică integrală.</li><li>În Home Assistant, deschide Setări → Aplicații (Add-ons) → Terminal &amp; SSH → Configuration.</li><li>La Authorized Keys apasă Add, lipește cheia publică și păstrează toate cheile existente.</li><li>Salvează configurația. Dacă Home Assistant cere repornirea aplicației Terminal &amp; SSH, efectueaz-o doar când celelalte sesiuni SSH pot fi întrerupte.</li><li>Revino în HA Control, confirmă amprenta serverului dintr-o sursă verificată, apoi apasă Testează conexiunea SSH. Autentificarea nu echivalează cu activarea scrierii.</li></ol><p>Nu introduce cheia privată sau parola SSH în ChatGPT. Nu este necesar să publici portul SSH pe internet.</p>'
    if state["status"]=="unavailable":
        return intro+'<p>Stocarea identității SSH este indisponibilă. Nu a fost activat accesul.</p>'+steps+'</section>'
    if state["status"]=="generated":
        return intro+'<p>Cheie generată local. Verifică starea conexiunii în secțiunea de mai jos.</p><label for="ssh-public-key">Cheie publică pentru Authorized Keys</label><textarea id="ssh-public-key" rows="3" readonly spellcheck="false" autocapitalize="none">'+escape(state["public_key"])+'</textarea><button type="button" class="secondary" id="copy-ssh-key">Copiază cheia publică</button><p id="ssh-copy-status" role="status" aria-live="polite"></p><p>Amprentă: <code>'+escape(state["fingerprint"])+'</code></p>'+steps+'<p>Pentru revocare, elimină numai această cheie din Authorized Keys și salvează. Cheia privată rămâne în Bridge.</p>'+render_ssh_transport()+'</section>'
    return intro+'<p>Generează o identitate separată pentru HA Control. Nu modifică permisiunile și nu activează conexiunea SSH.</p><form method="post" action="ssh-identity"><input type="hidden" name="nonce" value="'+escape(state["nonce"])+'"><button type="submit" name="consent" value="generate">Generează cheia SSH pentru scriere</button></form>'+steps+'</section>'


def render(query, nonce=""):
    from maintenance_panel import render_maintenance, read_maintenance
    status = connection()
    label = "Connected" if status["connected"] else status["error"]
    core = status.get("core_version", "Unavailable")
    inventory_requested=query.get("inventory")==["1"]
    diagnostics_requested=query.get("diagnostics")==["1"]
    counts = "<p>Inventarul nu a fost verificat în această sesiune.</p>"
    if status["connected"] and inventory_requested:
        try:
            data = inventory()
            counts = "<p><strong>" + escape(data["total"]) + "</strong> entities discovered</p>"
            counts += "<details><summary>Domains</summary><ul>" + "".join(
                "<li>" + escape(k) + ": " + escape(v) + "</li>" for k, v in data["domains"].items()
            ) + "</ul></details>"
        except BridgeError as e:
            counts = "<p>Inventory: " + escape(e) + "</p>"
    value = ""
    if "entity" in query:
        try:
            if not isinstance(query["entity"],list) or len(query["entity"])!=1:raise BridgeError("INVALID_ENTITY_ID")
            value = json.dumps(entity_state(query["entity"][0]), ensure_ascii=False, indent=2)
        except BridgeError as e:
            value = str(e)
    values={
        "SCRIPT_NONCE":escape(nonce),"BRIDGE_VERSION":escape(VERSION),
        "SETUP_WIZARD":render_setup(),"YAML_SCOPE":render_yaml_scope(),
        "PAIRING":render_pairing(),"PERMISSIONS":render_permissions(),"SSH_IDENTITY":render_ssh_identity(),
        "STATUS":escape(label),"CORE":escape(core),"COUNTS":counts,
        "ENTITY_RESULT":"<pre>"+escape(value)+"</pre>" if value else "",
        "REMOTE_STATUS":escape(REMOTE_STATUS["status"]),
        "CORE_SUMMARY":("Core conectat · "+escape(core)) if status["connected"] else "Core indisponibil la verificare",
        "MAINTENANCE_OPEN":" open" if "maintenance" in query else "",
        "ADVANCED_OPEN":" open" if any(k in query for k in ("entity","inventory","diagnostics","ssh")) else "",
        "MAINTENANCE_RESULT":render_maintenance(query,read_maintenance),
        "REMOTE_ENDPOINT":escape(REMOTE_STATUS["endpoint"]),
        "WRITE_PLANS":render_write_plans(), "LOCAL_DIAGNOSTICS":render_local_diagnostics(diagnostics_requested), "READ_POLICY":render_read_policy(), "LOCAL_HISTORY":render_local_history()
    }
    # Substitute only original template placeholders, never rescan inserted
    # dynamic text for placeholders or inject markup into escaped values.
    return re.sub(r"\{\{([A-Z_]+)\}\}",lambda match:values.get(match[1],match[0]),TEMPLATE)


class Handler(BaseHTTPRequestHandler):
    server_version = "HAControlBridge"
    sys_version = ""

    def log_message(self, *args):
        # Avoid request URLs and personal entity IDs in logs.
        pass

    def send_payload(self, status, body, content_type="text/plain; charset=utf-8", nonce=None):
        body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        policy = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'"
        if nonce:
            policy += "; script-src 'nonce-" + nonce + "'; connect-src 'self'"
        self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.client_address[0] != INGRESS_IP:
            return self.send_payload(403, "Forbidden")
        if len(self.path) > 2048:
            return self.send_payload(414, "URI too long")
        try:
            url = urlsplit(self.path)
            if url.netloc or url.scheme:
                return self.send_payload(404, "Not found")
            if url.path == "/approval-list" and not url.query and not url.fragment:
                body = '<div data-approval-fragment="1">' + render_write_plans() + "</div>"
                return self.send_payload(200, body, "text/html; charset=utf-8")
            if url.path not in ("/", "/index.html"):
                return self.send_payload(404, "Not found")
            query = parse_qs(url.query, max_num_fields=4)
            nonce = secrets.token_urlsafe(24)
            return self.send_payload(200, render(query, nonce), "text/html; charset=utf-8", nonce=nonce)
        except ValueError:
            return self.send_payload(400, "Invalid query")

    def do_POST(self):
        if self.client_address[0] != INGRESS_IP:
            return self.send_payload(403, "Forbidden")
        if self.path == "/setup":
            return self.do_setup()
        if self.path == "/yaml-scope":
            return self.do_yaml_scope()
        if self.path == "/pairing":
            return self.do_pairing()
        if self.path == "/ssh-identity":
            return self.do_ssh_identity()
        if self.path == "/ssh-transport":
            return self.do_ssh_transport()
        if self.path == "/diagnostic-settings":
            return self.do_diagnostic_settings()
        if self.path == "/read-policy":
            return self.do_read_policy()
        if self.path == "/permissions":
            return self.do_permissions()
        if self.path == "/approve-selected":
            return self.do_approve_selected()
        if self.path != "/approve" or self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            return self.send_payload(400, "Invalid local approval")
        try:
            if len(self.headers.get_all("Content-Length", [])) != 1: raise ValueError()
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 1024: raise ValueError()
            body = self.rfile.read(size)
            if len(body) != size: raise ValueError()
            fields = parse_qs(body.decode("utf-8"), strict_parsing=True, max_num_fields=3)
            if set(fields) != {"id","nonce","decision"} or any(len(v)!=1 for v in fields.values()): raise ValueError()
            from bridge_actions import PLANS
            PLANS.local_decision(fields["id"][0], fields["nonce"][0], fields["decision"][0])
            return self.send_payload(200, '<!doctype html><meta charset="utf-8"><p>Decision recorded. <a href="./#approvals">Return to local approvals</a></p>', "text/html; charset=utf-8")
        except (ValueError,UnicodeError,BridgeError):
            return self.send_payload(400, "Invalid or expired local approval")

    def do_approve_selected(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local approval")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=2048:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=8)
            if set(fields)!={"selection"}:raise ValueError()
            from bridge_actions import PLANS
            PLANS.local_approve_selected(fields["selection"])
            return self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Aprobările selectate au fost înregistrate. Nu s-au executat comenzi. <a href="./#approvals">Înapoi la aprobări</a></p>',"text/html; charset=utf-8")
        except (ValueError,UnicodeError,BridgeError):
            return self.send_payload(400,"Selecție nevalidă sau expirată. Nicio aprobare nouă nu a fost înregistrată.")

    def do_diagnostic_settings(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local diagnostics request")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=4096:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=8)
            if any(len(v)!=1 for v in fields.values()):raise ValueError()
            from panel_state import save
            save({k:v[0] for k,v in fields.items()})
        except (ValueError,TypeError,UnicodeError):
            return self.send_payload(400,"Invalid diagnostic settings")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"[A-Z_]{1,80}",code):code="PANEL_SAVE_UNVERIFIED"
            return self.send_payload(409,code)
        return self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Diagnostics saved locally. No restart or credential change.</p><a href="./#local-diagnostics">Return to Control Panel</a>',"text/html; charset=utf-8")

    def do_read_policy(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local read policy")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=262144:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=6)
            if any(len(v)!=1 for v in fields.values()):raise ValueError()
            from read_scope_setup import save
            from setup_wizard import request_self
            save({k:v[0] for k,v in fields.items()})
        except (ValueError,TypeError,UnicodeError):
            return self.send_payload(400,"Invalid read policy")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"[A-Z_]{1,80}",code):code="READ_SCOPE_SAVE_FAILED"
            return self.send_payload(409,code)
        self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Read policy saved. New remote requests paused until Bridge restarts. If necessary restart Bridge only.</p><a href="./#read-policy">Return to local Control Panel</a>',"text/html; charset=utf-8")
        try:request_self("restart")
        except BridgeError:pass

    def do_permissions(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local permissions")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=131072:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=8)
            if any(len(v)!=1 for v in fields.values()):raise ValueError()
            from permission_setup import save
            from setup_wizard import request_self
            save({k:v[0] for k,v in fields.items()})
        except (ValueError,TypeError,UnicodeError):
            return self.send_payload(400,"Invalid access policy")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"[A-Z_]{1,80}",code):code="PERMISSION_SAVE_FAILED"
            return self.send_payload(409,code)
        self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Access policy saved. Remote changes are paused until Bridge restarts. If it does not reconnect, restart only Bridge in Home Assistant.</p><a href="./">Return to local Control Panel</a>',"text/html; charset=utf-8")
        try:request_self("restart")
        except BridgeError:pass

    def do_ssh_transport(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local SSH transport request")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=1024:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,max_num_fields=3)
            if any(len(v)!=1 for v in fields.values()) or set(fields) not in ({"nonce","action"},{"nonce","action","fingerprint"}) or len(fields["nonce"][0])!=43:raise ValueError()
            action=fields["action"][0]
            if (action=="pin")!=("fingerprint" in fields):raise ValueError()
            from ssh_transport import local_action
            local_action(action,fields["nonce"][0],fields.get("fingerprint",[None])[0])
            return self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Operațiune locală înregistrată.</p><a href="./?ssh=1#ssh-identity">Verifică starea SSH</a>',"text/html; charset=utf-8")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"SSH_[A-Z_]{1,60}",code):code="SSH_LOCAL_ACTION_FAILED"
            return self.send_payload(409,code)
        except (ValueError,UnicodeError):
            return self.send_payload(400,"Invalid local SSH transport request")

    def do_ssh_identity(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local SSH identity request")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=1024:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,max_num_fields=2)
            if set(fields)!={"nonce","consent"} or any(len(v)!=1 for v in fields.values()) or fields["consent"]!=["generate"] or len(fields["nonce"][0])!=43:raise ValueError()
            from ssh_identity import generate
            generate(fields["nonce"][0])
            return self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Cheia a fost generată local.</p><a href="./?ssh=1#ssh-identity">Vezi cheia publică</a>',"text/html; charset=utf-8")
        except (ValueError,UnicodeError,BridgeError):
            return self.send_payload(400,"Cheia nu a fost generată sau confirmarea a expirat. Revino în panoul local pentru verificare.")

    def do_pairing(self):
        if self.client_address[0]!=INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local pairing")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=1024:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,max_num_fields=2)
            if set(fields)!={"nonce","consent"} or any(len(v)!=1 for v in fields.values()):raise ValueError()
            from pairing import export
            bundle=export({k:v[0] for k,v in fields.items()})
            nonce=secrets.token_urlsafe(24)
            return self.send_payload(200,render_pairing_export(bundle,nonce),"text/html; charset=utf-8",nonce=nonce)
        except (ValueError,TypeError,UnicodeError,BridgeError):
            return self.send_payload(400,"Invalid or expired local pairing confirmation")

    def do_yaml_scope(self):
        if self.client_address[0] != INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            return self.send_payload(403,"Invalid local permissions request")
        try:
            if len(self.headers.get_all("Content-Length",[]))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=32768:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=3)
            if set(fields)!={"nonce","paths","consent"} or any(len(v)!=1 for v in fields.values()):raise ValueError()
            from scope_setup import save_scope
            from setup_wizard import request_self
            save_scope({k:v[0] for k,v in fields.items()})
        except (ValueError,TypeError,UnicodeError):
            return self.send_payload(400,"Invalid permission form")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"[A-Z_]{1,80}",code):code="YAML_SCOPE_FAILED"
            return self.send_payload(409,code)
        self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Permissions saved. Remote changes are paused until Bridge restarts. If it does not reconnect, restart only Bridge in Home Assistant.</p><a href="./">Return to Bridge</a>',"text/html; charset=utf-8")
        try:request_self("restart")
        except BridgeError:pass

    def do_setup(self):
        # Only the local Supervisor ingress path; no remote MCP configuration API.
        if self.client_address[0] != INGRESS_IP or self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            return self.send_payload(403, "Invalid local setup")
        try:
            if len(self.headers.get_all("Content-Length", []))!=1:raise ValueError()
            size=int(self.headers["Content-Length"])
            if not 0<size<=4096:raise ValueError()
            body=self.rfile.read(size)
            if len(body)!=size:raise ValueError()
            fields=parse_qs(body.decode("utf-8"),strict_parsing=True,keep_blank_values=True,max_num_fields=6)
            if any(len(v)!=1 for v in fields.values()):raise ValueError()
            from setup_wizard import save_fresh, request_self
            save_fresh({k:v[0] for k,v in fields.items()})
        except (ValueError,TypeError,UnicodeError):
            return self.send_payload(400,"Invalid setup form")
        except BridgeError as exc:
            code=str(exc)
            if not re.fullmatch(r"[A-Z_]{1,80}",code):code="SETUP_FAILED"
            return self.send_payload(409,code)
        self.send_payload(200,'<!doctype html><meta charset="utf-8"><p>Configuration saved. A Bridge restart is being requested. Reopen this panel to check pairing. If it does not reconnect, restart only Bridge in Home Assistant.</p><a href="./">Return to Bridge</a>',"text/html; charset=utf-8")
        try:
            request_self("restart")
        except BridgeError:
            # The save is already verified; the app may stop before receiving the
            # restart response. Never retry a restart automatically.
            pass

    def reject(self):
        return self.send_payload(405, "Method not allowed")

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = reject


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(12)
        return sock, addr


if __name__ == "__main__":
    Server(("0.0.0.0", 8099), Handler).serve_forever()
