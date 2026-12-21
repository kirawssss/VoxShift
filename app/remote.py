"""Télécommande volontaire sur un réseau privé de confiance. Jamais de flux micro."""

import ipaddress
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>VoxShift • Remote</title><style>body{background:#10111b;color:white;font:16px system-ui;margin:28px auto;max-width:460px;padding:0 16px}
h1{letter-spacing:-1px}span{color:#61e5c4}button,input{padding:16px;background:#282740;border:0;color:white;border-radius:14px;font:inherit;width:100%;margin-bottom:10px;box-sizing:border-box}
button:active{background:#855bff}#s{display:grid;grid-template-columns:1fr 1fr;gap:8px}p{color:#b0b4d2}</style>
<h1>Vox<span>Shift</span></h1><p id="msg">Entre le code affiché sur ton PC.</p>
<form><input inputmode="numeric" placeholder="Code à 8 chiffres" required><button>Connecter</button></form>
<section hidden><button data-a="prev">← Voix précédente</button><button data-a="next">Voix suivante →</button>
<button data-a="mute">Couper la voix</button><button data-a="enable">Activer la voix IA</button>
<button data-a="stop">Arrêter les sons</button><div id="s"></div></section>
<script>
let key='';const $=q=>document.querySelector(q);
async function send(a){try{let r=await fetch('/',{method:'POST',headers:{'X-Vox':key},body:a});
if(!r.ok)throw Error();let x=await r.json();$('form').hidden=true;$('section').hidden=false;
$('#msg').textContent='Connecté · '+x.voice;$('#s').replaceChildren();x.sounds.forEach((v,i)=>{let b=document.createElement('button');b.textContent=v;b.dataset.a='clip'+i;$('#s').append(b)})}
catch{$('#msg').textContent='Connexion refusée ou expirée.';$('form').hidden=false;$('section').hidden=true}}
$('form').onsubmit=e=>{e.preventDefault();key=$('input').value;send('state')};
document.onclick=e=>{if(e.target.dataset.a)send(e.target.dataset.a)};
</script></html>"""


def start(emit, state):
    addresses = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    ips = [
        a[4][0]
        for a in addresses
        if any(
            ipaddress.ip_address(a[4][0]) in ipaddress.ip_network(c)
            for c in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
        )
    ]
    if not ips:
        raise RuntimeError("Aucune adresse réseau privée disponible.")
    ip = ips[0]
    pin = f"{secrets.randbelow(100000000):08d}"
    expires = time.monotonic() + 3600
    attempts = []

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *args):
            pass

        def reply(self, code, body="", mime="text/plain"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != address:
                return self.reply(403)
            self.reply(200, PAGE, "text/html")

        def do_POST(self):
            now = time.monotonic()
            attempts[:] = [t for t in attempts if now - t < 60]
            if (
                self.headers.get("Origin") != "http://" + address
                or self.headers.get("Host") != address
                or self.path != "/"
                or now >= expires
            ):
                return self.reply(403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.reply(400)
            if not 0 < n <= 32:
                return self.reply(400)
            action = self.rfile.read(n).decode("ascii", "ignore")
            if len(attempts) >= 10:
                return self.reply(429)
            if not secrets.compare_digest(self.headers.get("X-Vox", "").encode(), pin.encode()):
                attempts.append(now)
                return self.reply(403)
            voice, sounds = state()
            if action in ("next", "prev", "stop", "mute", "enable"):
                emit(action)
            elif action.startswith("clip") and action[4:].isdigit() and int(action[4:]) < len(sounds):
                emit("snd:" + sounds[int(action[4:])])
            elif action != "state":
                return self.reply(400)
            self.reply(200, json.dumps(dict(voice=voice, sounds=sounds)), "application/json")

    server = HTTPServer((ip, 0), Handler)
    address = f"{ip}:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.15,), daemon=True).start()
    return server, "http://" + address, pin
