"""Local-only presentation of the existing maintenance read adapters."""
from datetime import datetime, timezone
from html import escape
from bridge import BridgeError

def render_maintenance(query,reader):
    requested=query.get("maintenance")
    if requested is None:return ""
    if not isinstance(requested,list) or len(requested)!=1 or requested[0] not in ("backups","updates","apps"):
        return '<p role="alert">Verificare nevalidă. Alege Backupuri, Actualizări sau Aplicații.</p>'
    category=requested[0]
    try:
        raw=reader(category)
        result=raw["result"]
        if raw["dataset"]!="maintenance_audit" or raw["filtered"] is not True or raw["scope"]!="native_maintenance_metadata" or result["category"]!=category:raise ValueError()
        counts=result["counts"]
        def count(value):
            if type(value) is not int or not 0<=value<=50000:raise ValueError()
            return str(value)
        def number(label,value):
            return '<div class="maintenance-metric"><small>'+label+'</small><strong>'+count(value)+'</strong></div>'
        def timestamp(label,value):
            if value is None:return '<p>'+label+': <strong>Necunoscut / neconfigurat</strong></p>'
            if not isinstance(value,str) or len(value)>40:raise ValueError()
            date=datetime.fromisoformat(value)
            if date.tzinfo is None:raise ValueError()
            return '<p>'+label+': <strong><time datetime="'+escape(value,quote=True)+'">'+date.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")+'</time></strong></p>'
        total=count(result["total"])
        if category=="backups":
            if result["archive_verified"] is not False or result["restore_verified"] is not False:raise ValueError()
            keys=("reported_stored","reported_destination_failure","unverified_metadata")
            if set(counts)!=set(keys) or sum(int(count(counts[k])) for k in keys)!=int(total):raise ValueError()
            output=number("Raportate stocate",counts[keys[0]])+number("Destinații eșuate",counts[keys[1]])+number("Metadate neverificate",counts[keys[2]])
            details=timestamp("Ultimul backup raportat stocat",result["latest_reported_stored"])+timestamp("Ultima încercare automată",result["last_attempted_automatic_backup"])+timestamp("Ultimul backup automat finalizat",result["last_completed_automatic_backup"])+timestamp("Următorul backup automat",result["next_automatic_backup"])+timestamp("Backup automat suplimentar",result["next_automatic_backup_additional"])
            errors=result["agent_error_count"]
            details+='<p>Erori raportate de destinații: <strong>'+("Necunoscut" if errors is None else count(errors))+'</strong></p>'
            note="Metadate native. Integritatea arhivei și restaurarea nu au fost verificate."
            title="Backupuri"
        elif category=="updates":
            if result["installation_verified"] is not False:raise ValueError()
            keys=("available","not_available","unknown","unavailable","other")
            progress=result["progress"]
            pkeys=("active","inactive","unverified")
            if set(counts)!=set(keys) or set(progress)!=set(pkeys) or sum(int(count(counts[k])) for k in keys)!=int(total) or sum(int(count(progress[k])) for k in pkeys)!=int(total):raise ValueError()
            output=number("Disponibile",counts["available"])+number("Fără actualizare",counts["not_available"])+number("În desfășurare",progress["active"])+number("Stare necunoscută / indisponibilă",counts["unknown"]+counts["unavailable"]+counts["other"])
            details='<p>Progres neverificat: <strong>'+count(progress["unverified"])+'</strong></p>'
            note="Starea raportată de entitățile update nu confirmă instalarea unei versiuni."
            title="Actualizări"
        else:
            if result["health_verified"] is not False or result["operation_verified"] is not False:raise ValueError()
            keys=("started","stopped","transitioning","error","unverified")
            updates=result["updates"]
            management=result["management"]
            def check_partition(values,fields):
                if set(values)!=set(fields) or sum(int(count(values[k])) for k in fields)!=int(total):raise ValueError()
            check_partition(counts,keys)
            check_partition(updates,("available","not_available","unverified"))
            check_partition(management,("system_managed","user_managed","unverified"))
            output=number("Pornite",counts["started"])+number("Oprite",counts["stopped"])+number("În tranziție",counts["transitioning"])+number("Erori / neverificate",counts["error"]+counts["unverified"])
            details='<p>Actualizări disponibile: <strong>'+count(updates["available"])+'</strong> · stare actualizare neverificată: <strong>'+count(updates["unverified"])+'</strong></p>'
            details+='<p>Administrate de sistem: <strong>'+count(management["system_managed"])+'</strong> · tip administrare neverificat: <strong>'+count(management["unverified"])+'</strong></p>'
            note="Starea raportată de Supervisor nu confirmă sănătatea aplicațiilor sau executarea unei operații."
            title="Aplicații"
        checked=datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")
        return '<div role="status"><p><strong>'+title+' · '+total+'</strong></p><div class="maintenance-grid">'+output+'</div>'+details+'<p class="help">'+note+'</p><small>Verificat la cerere: '+checked+'</small></div>'
    except (BridgeError,ValueError,TypeError,KeyError,OverflowError,AttributeError):
        return '<p role="alert">Datele de mentenanță sunt indisponibile sau neverificate. Nu se presupune succesul.</p>'

def read_maintenance(category):
    from core_reads import local_ws
    from bridge import read_core
    from maintenance_reads import maintenance_read
    return maintenance_read({"dataset":"maintenance_audit","category":category},local_ws,read_core)
