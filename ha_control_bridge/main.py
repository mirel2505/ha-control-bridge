"""Run isolated Ingress and optional remote MCP listeners."""
import threading
from bridge import Handler, Server
from mcp_server import RemoteServer, PORT, load_settings

def main():
    local = Server(("0.0.0.0", 8099), Handler)
    settings = load_settings()
    remote = None
    if settings["enabled"]:
        try:
            remote = RemoteServer(("0.0.0.0", PORT), settings)
            threading.Thread(target=remote.serve_forever, daemon=True).start()
            print("Experimental MCP listener enabled; TLS proxy required", flush=True)
        except OSError:
            print("MCP listener unavailable; local UI remains active", flush=True)
    else:
        print("MCP disabled: " + settings["reason"], flush=True)
    try:
        local.serve_forever()
    finally:
        local.server_close()
        if remote:
            remote.shutdown()
            remote.server_close()

if __name__ == "__main__":
    main()
