# wifisetup.py - the lamp's own WiFi hotspot for choosing a new network.
#
# Loaded only when no saved network works (lamp.connect_wifi). The lamp creates
# the network "Candeeiro-<name>" (password "candeeiro"); a phone joins it and
# opens http://192.168.4.1 to pick the WiFi and type its password. The choice
# is saved in wifi.json and the lamp restarts. After 10 minutes with nobody
# setting it up, or a press of the button, it restarts and tries again (the
# router may simply have been off).

import network, socket, time, machine

AP_PASSWORD = "candeeiro"      # WPA2 needs at least 8 characters
TIMEOUT_MS = 10 * 60 * 1000

PAGE_HEAD = (
    "<!doctype html><html lang='pt'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>WiFi do candeeiro</title><style>"
    "body{font:17px -apple-system,system-ui,sans-serif;margin:0;padding:20px;background:#f2f2f7;color:#1c1c1e}"
    "h1{font-size:24px}form,.c{background:#fff;border-radius:14px;padding:16px}"
    "label{display:block;margin:12px 0 6px;color:#6e6e73;font-size:14px}"
    "select,input{width:100%;box-sizing:border-box;font:inherit;padding:10px;border:1px solid #d1d1d6;border-radius:10px}"
    "button{margin-top:16px;width:100%;padding:12px;border:0;border-radius:12px;background:#007aff;color:#fff;font:inherit;font-weight:600}"
    "a{color:#007aff}</style></head><body>")


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&#39;")


def _scan(sta):
    """Visible networks, strongest first, without duplicates or hidden ones."""
    seen = {}
    try:
        for r in sta.scan():
            name = r[0].decode("utf-8", "ignore")
            if name and (name not in seen or r[3] > seen[name]):
                seen[name] = r[3]
    except Exception as e:
        print("scan err:", e)
    return sorted(seen, key=lambda n: -seen[n])


def _form_page(nets, msg=""):
    opts = "".join("<option>%s</option>" % _esc(n) for n in nets)
    return (PAGE_HEAD + "<h1>WiFi do candeeiro</h1>" + (("<p>%s</p>" % msg) if msg else "") +
            "<form method='post' action='/save'>"
            "<label>Rede</label><select name='s'>" + opts + "</select>"
            "<label>Ou escreve o nome da rede (se não aparecer)</label><input name='s2' autocapitalize='none'>"
            "<label>Palavra-passe</label><input name='p' type='password' autocapitalize='none'>"
            "<button>Guardar e ligar</button></form>"
            "<p><a href='/?scan=1'>Procurar redes outra vez</a></p></body></html>")


def _send(cl, body, code="200 OK"):
    data = body.encode()
    cl.send(("HTTP/1.0 %s\r\nContent-Type: text/html; charset=utf-8\r\n"
             "Content-Length: %d\r\nConnection: close\r\n\r\n" % (code, len(data))).encode())
    for i in range(0, len(data), 512):
        cl.send(data[i:i + 512])


def _read_request(cl):
    cl.settimeout(5)
    req = b""
    while b"\r\n\r\n" not in req and len(req) < 4096:
        chunk = cl.recv(512)
        if not chunk:
            break
        req += chunk
    head, _, body = req.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    while len(body) < length and len(body) < 2048:
        chunk = cl.recv(512)
        if not chunk:
            break
        body += chunk
    first = head.split(b"\r\n")[0].decode()
    return first, body.decode("utf-8", "ignore")


def run(L):
    """Serve the setup page until a network is saved; then restart. `L` is the lamp module."""
    sta = L.WLAN
    sta.active(True)
    nets = _scan(sta)
    ap = network.WLAN(network.AP_IF)
    name = "Candeeiro-" + L._ascii_only(L.MY_NAME).replace(" ", "")
    try:
        ap.config(essid=name, password=AP_PASSWORD)
    except Exception:
        ap.config(ssid=name, key=AP_PASSWORD)
    ap.active(True)
    t0 = time.ticks_ms()
    while not ap.active() and time.ticks_diff(time.ticks_ms(), t0) < 5000:
        time.sleep_ms(100)
    ip = ap.ifconfig()[0]
    L.log("Sem WiFi conhecido: rede %s, abrir http://%s" % (name, ip))
    L.show_oled("Configurar WiFi", "Liga-te a %s senha %s" % (name, AP_PASSWORD), ip)
    L.set_all((0, 60, 255), 8)       # dim blue: waiting for setup

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 80))
    srv.listen(2)
    srv.settimeout(1)
    start = time.ticks_ms()
    while True:
        if time.ticks_diff(time.ticks_ms(), start) > TIMEOUT_MS or L.btn.value() == 0:
            L.log("Configuracao WiFi: a tentar outra vez")
            L.reboot("configuracao WiFi terminou")
        try:
            cl, _ = srv.accept()
        except OSError:
            continue
        try:
            first, body = _read_request(cl)
            if first.startswith("POST /save"):
                f = L.parse_form(body)
                ssid = (f.get("s2") or f.get("s") or "").strip()[:32]
                if not ssid:
                    _send(cl, _form_page(nets, "Escolhe uma rede."))
                else:
                    L.save_network(ssid, f.get("p", "")[:64])
                    _send(cl, PAGE_HEAD + "<div class='c'><h1>Guardado</h1><p>O candeeiro vai "
                          "reiniciar e ligar-se a <b>" + _esc(ssid) + "</b>. Já podes voltar ao teu WiFi.</p></div>"
                          "</body></html>")
                    cl.close()
                    L.show_oled("WiFi guardado", ssid, "a reiniciar")
                    time.sleep(2)
                    L.reboot("WiFi novo guardado")
            else:
                if "scan=1" in first:
                    nets = _scan(sta)
                _send(cl, _form_page(nets))
        except Exception as e:
            print("setup web err:", e)
        try:
            cl.close()
        except Exception:
            pass
