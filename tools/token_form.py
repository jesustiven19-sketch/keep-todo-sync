"""Página web mínima (solo dentro de tu Codespace) para pegar el oauth_token desde el navegador."""

import html
import http.server
import urllib.parse

PORT = 8765
PAGE = """<!doctype html><meta charset=utf-8><title>Pegar token</title>
<body style="font-family:sans-serif;max-width:560px;margin:60px auto;padding:0 16px">
<h2>Conectar Google Keep</h2>
<p>Pega aquí el valor de la cookie <b>oauth_token</b> (empieza por <code>oauth2_4/</code>) y pulsa Enviar.</p>
<form method=post><input name=t type=password autofocus required
 style="width:100%;padding:10px;font-size:16px"><p><button style="padding:10px 20px;font-size:16px">Enviar</button></p></form>
{msg}</body>"""


def wait_for_token() -> str:
    box: dict = {}

    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, msg=""):
            body = PAGE.format(msg=msg).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            data = urllib.parse.parse_qs(self.rfile.read(n).decode())
            t = (data.get("t") or [""])[0].strip()
            if t.startswith("oauth2_4/"):
                box["t"] = t
                self._send("<p style='color:green'><b>Recibido.</b> Ya puedes cerrar esta pestaña.</p>")
            else:
                self._send(f"<p style='color:red'>Eso no parece el oauth_token ({html.escape(t[:12])}…). Debe empezar por oauth2_4/</p>")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("0.0.0.0", PORT), H)
    print(f"\nEsperando el token en la página del puerto {PORT} (ábrela desde la pestaña Puertos)...", flush=True)
    while "t" not in box:
        srv.handle_request()
    srv.server_close()
    return box["t"]
