# ota.py - firmware updates over WiFi, with automatic roll-back.
#
# The firmware lives in the GitHub repo (firmware/ folder) next to a
# manifest.json:
#   {"version": "2026.12.10", "files": [{"p": "lamp.mpy", "sha": "<sha256 hex>", "n": 36000}, ...],
#    "remove": ["lamp.py"]}
#
# update():   downloads every file to "<name>.new" and checks its SHA-256. Only
#             when all are good does it swap them in, keeping the old ones as
#             "<name>.bak", records the update in ota_state.json and restarts.
# boot_check(): called by main.py before the lamp starts. Counts the boots
#             since the update; after 3 boots that never reached "healthy" the
#             backups are put back (roll-back).
# mark_ok():  called by the lamp once it has been online for 2 minutes:
#             the update is kept and the backups are deleted.
# on_crash(): main.py calls it if the lamp code fails to start at all.
#
# config.py, main.py and the saved data (settings, chat, wifi) are never touched.

import json, os, time, machine

HOST = "raw.githubusercontent.com"
BASE = "/dhabid/candeeiro/main/firmware/"
STATE = "ota_state.json"
LOG = "ota_log.txt"
MAX_TRIES = 3
FLAG = "ota.flag"        # "install at the next boot" (holds the version we are leaving)
LED_PIN = 2              # the ring, for progress while installing at boot
_status = ""


WHY = "reset.why"        # why we restarted on purpose (machine.reset looks like a watchdog reset on rp2)


def mark_reset(why):
    try:
        with open(WHY, "w") as f:
            f.write(why)
    except Exception:
        pass


def status():
    """Latest update news: from this run, else the last line of the log file."""
    if _status:
        return _status
    try:
        with open(LOG) as f:
            lines = f.read().strip().split("\n")
        return lines[-1].split(" ", 1)[1] if lines and " " in lines[-1] else ""
    except Exception:
        return ""


def _note(msg):
    global _status
    _status = msg
    print("OTA:", msg)
    try:
        try:
            if os.stat(LOG)[6] > 4000:          # keep the log small
                with open(LOG) as f:
                    keep = f.read()[-1500:]
                with open(LOG, "w") as f:
                    f.write(keep)
        except OSError:
            pass
        with open(LOG, "a") as f:
            f.write("%d %s\n" % (time.time(), msg))
    except Exception:
        pass


def _exists(p):
    try:
        os.stat(p)
        return True
    except OSError:
        return False


def _load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return None


def _save(st):
    with open(STATE, "w") as f:
        json.dump(st, f)


def _makedirs(path):
    parts = path.split("/")[:-1]
    cur = ""
    for d in parts:
        cur = d if not cur else cur + "/" + d
        if not _exists(cur):
            os.mkdir(cur)


def log_tail(n=6):
    """Last lines of the update log, for the app."""
    try:
        with open(LOG) as f:
            lines = f.read().strip().split("\n")
        return [l.split(" ", 1)[1] if " " in l else l for l in lines[-n:]]
    except Exception:
        return []


def _get(path, sink, hold=None, tries=3):
    """_get_once with retries: a timeout on the first try is common right after boot."""
    name = path.split("/")[-1]
    for k in range(tries):
        got = []
        try:
            t0 = time.ticks_ms()
            n = _get_once(path, lambda c: got.append(c), hold)
            for c in got:
                sink(c)
            if k:
                _note("%s ok na tentativa %d (%d ms)" % (name, k + 1, time.ticks_diff(time.ticks_ms(), t0)))
            return n
        except Exception as e:
            err = e
            _note("%s: tentativa %d falhou (%s)" % (name, k + 1, e))
            if hold:
                hold()
            time.sleep_ms(2000 * (k + 1))
    raise OSError("%s (%d tentativas): %s" % (name, tries, err))


def _get_once(path, sink, hold=None):
    """HTTPS GET of HOST+path; every chunk of the body goes to sink(bytes)."""
    import socket, ssl, gc
    gc.collect()
    ai = socket.getaddrinfo(HOST, 443, 0, socket.SOCK_STREAM)[0][-1]
    s = socket.socket()
    s.settimeout(20)
    try:
        s.connect(ai)
        # same call the MQTT client uses (proven on this board); SSLContext only as a fallback
        try:
            s = ssl.wrap_socket(s, server_hostname=HOST)
        except AttributeError:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.verify_mode = ssl.CERT_NONE
            s = ctx.wrap_socket(s, server_hostname=HOST)
        s.write(("GET %s HTTP/1.0\r\nHost: %s\r\nUser-Agent: candeeiro\r\n\r\n" % (path, HOST)).encode())
        line = s.readline()
        code = int(line.split()[1])
        length = -1
        while True:
            h = s.readline()
            if not h or h == b"\r\n":
                break
            if h.lower().startswith(b"content-length:"):
                length = int(h.split(b":")[1])
        if code != 200:
            raise OSError("HTTP %d em %s" % (code, path))
        got = 0
        while length < 0 or got < length:
            if hold:
                hold()
            chunk = s.read(1024)
            if not chunk:
                break
            got += len(chunk)
            sink(chunk)
        if length >= 0 and got != length:
            raise OSError("transferencia incompleta (%d de %d)" % (got, length))
        return got
    finally:
        s.close()


def _newer(a, b):
    """True if version a is newer than b, comparing the numbers ("2026.12.10.10" > "2026.12.10.9")."""
    def parts(v):
        out = []
        for x in str(v).split("."):
            try:
                out.append(int(x))
            except ValueError:
                out.append(0)
        return out
    return parts(a) > parts(b)


def update(L, install=False):
    """Check the manifest; with install=True download, verify and swap the files."""
    import hashlib, ubinascii, gc
    # Free the MQTT TLS session: two TLS sessions don't fit in the Pico's RAM.
    try:
        if L.mqtt_client:
            L.mqtt_client.sock.close()
    except Exception:
        pass
    L.mqtt_client = None
    gc.collect()
    hold = lambda: L.wdt_hold(30_000)
    installed = False
    try:
        hold()
        buf = []
        _get(BASE + "manifest.json", buf.append, hold)
        man = json.loads(b"".join(buf))
        ver = man["version"]
        if not _newer(ver, L.FW_VERSION):
            _note("Atualizado (versao %s)" % L.FW_VERSION)
            L.show_toast("Ja atualizado", L.FW_VERSION)
            return
        if not install:
            _note("Nova versao %s disponivel" % ver)
            L.show_toast("Atualizacao", "versao %s" % ver)
            return
        L.show_oled("A atualizar", "versao %s" % ver, "nao desligues")
        files = man["files"]
        for i, f in enumerate(files):
            p = f["p"]
            L.show_oled("A atualizar", "%d/%d %s" % (i + 1, len(files), p), "nao desligues")
            _makedirs(p)
            h = hashlib.sha256()
            with open(p + ".new", "wb") as out:
                def sink(chunk):
                    h.update(chunk)
                    out.write(chunk)
                n = _get(BASE + p, sink, hold)
            sha = ubinascii.hexlify(h.digest()).decode()
            if sha != f["sha"] or ("n" in f and n != f["n"]):
                raise OSError("ficheiro %s corrompido" % p)
            gc.collect()
        # everything downloaded and verified: swap, keeping backups
        swapped, removed = [], []
        for f in files:
            p = f["p"]
            if _exists(p + ".bak"):
                os.remove(p + ".bak")
            if _exists(p):
                os.rename(p, p + ".bak")
            os.rename(p + ".new", p)
            swapped.append(p)
        for p in man.get("remove", []):
            if _exists(p):
                if _exists(p + ".bak"):
                    os.remove(p + ".bak")
                os.rename(p, p + ".bak")
                removed.append(p)
        _save({"pending": 1, "tries": 0, "ver": ver, "from": L.FW_VERSION,
               "files": swapped, "removed": removed})
        _note("Instalada %s; a reiniciar" % ver)
        L.show_oled("Atualizado", "versao %s" % ver, "a reiniciar")
        _leds(1, (0, 40, 0))
        installed = True
    except Exception as e:
        _note("Erro: %s" % e)
        L.log("Erro OTA: %s" % e)
        L.show_toast("Erro ao atualizar", str(e)[:30], 4000)
        # leave no half-downloaded files behind
        try:
            for f in man["files"]:
                if _exists(f["p"] + ".new"):
                    os.remove(f["p"] + ".new")
        except Exception:
            pass
    finally:
        L.wdt_hold(0)
    if installed:
        time.sleep(1)
        mark_reset("atualizacao instalada")
        machine.reset()


def rollback(st):
    for p in st.get("files", []):
        if _exists(p + ".bak"):
            if _exists(p):
                os.remove(p)
            os.rename(p + ".bak", p)
        elif _exists(p):
            os.remove(p)          # a file the old version did not have
    for p in st.get("removed", []):
        if _exists(p + ".bak") and not _exists(p):
            os.rename(p + ".bak", p)
    try:
        os.remove(STATE)
    except OSError:
        pass
    _note("Reposta a versao %s" % st.get("from", "?"))


def request_install(version):
    """Called by the lamp: install at the next boot, when the RAM is still empty."""
    with open(FLAG, "w") as f:
        f.write(version)
    _note("A reiniciar para instalar")


def _leds(k, color=(0, 0, 40)):
    """Progress on the ring: k = 0..1 of the 16 LEDs lit."""
    try:
        import neopixel
        from machine import Pin
        np = neopixel.NeoPixel(Pin(LED_PIN), 16)
        n = int(16 * k + 0.5)
        for i in range(16):
            np[i] = color if i < n else (0, 0, 0)
        np.write()
    except Exception:
        pass


def _wifi(timeout_s=20):
    """Join a saved network (wifi.json, then config.py) before the lamp exists."""
    import network
    w = network.WLAN(network.STA_IF)
    w.active(True)
    if w.isconnected():
        return True
    nets = []
    try:
        with open("wifi.json") as f:
            nets = [(n["s"], n.get("p", "")) for n in json.load(f) if isinstance(n, dict) and n.get("s")]
    except Exception:
        pass
    try:
        import config
        if config.WIFI_SSID and all(s != config.WIFI_SSID for s, _ in nets):
            nets.append((config.WIFI_SSID, config.WIFI_PASSWORD))
    except Exception:
        pass
    try:
        with open("wifi_pref.txt") as f:          # the network chosen in the app goes first
            pref = f.read().strip()
        nets.sort(key=lambda n: 0 if n[0] == pref else 1)
    except Exception:
        pass
    try:
        w.config(pm=0xa11140)      # WiFi power saving off: faster, steadier downloads
    except Exception:
        pass
    for ssid, pw in nets:
        try:
            w.connect(ssid, pw)
        except Exception:
            continue
        for _ in range(timeout_s * 2):
            if w.isconnected() and w.ifconfig()[0] != "0.0.0.0":
                time.sleep_ms(1000)     # let DHCP/DNS settle before the first download
                _note("WiFi %s ok (%s)" % (ssid, w.ifconfig()[0]))
                return True
            time.sleep_ms(500)
        try:
            w.disconnect()
        except Exception:
            pass
    return False


class _BootLamp:
    """The few things update() needs from the lamp, before the lamp is loaded."""
    mqtt_client = None

    def __init__(self, version):
        self.FW_VERSION = version

    def wdt_hold(self, ms):
        pass                    # no watchdog yet at boot

    def show_toast(self, *a):
        pass

    def log(self, msg):
        print(msg)

    def show_oled(self, l1="", l2="", l3=""):
        # "3/10 lamp.mpy" -> progress on the ring
        try:
            i, n = l2.split(" ")[0].split("/")
            _leds(int(i) / int(n))
        except Exception:
            pass


def _boot_install():
    try:
        with open(FLAG) as f:
            frm = f.read().strip() or "0"
        os.remove(FLAG)         # first, so a failure can never loop
    except OSError:
        return
    print("OTA: a instalar no arranque (versao atual %s)" % frm)
    _leds(1 / 16)
    if not _wifi():
        _note("Erro: sem WiFi para atualizar")
        _leds(1, (40, 0, 0))
        time.sleep_ms(1500)
        _leds(0)
        return
    # "0.0" so whatever is on GitHub is installed even if the version number did not move
    update(_BootLamp(frm if frm != "0" else "0.0"), install=True)    # resets when it succeeds
    # still here: either nothing newer on GitHub (green) or it failed (red); the lamp starts as it was
    _leds(1, (0, 40, 0) if _status.startswith("Atualizado") else (40, 0, 0))
    time.sleep_ms(1500)
    _leds(0)


def boot_check():
    """Before the lamp starts: install a requested update, or undo one that keeps failing."""
    _boot_install()
    st = _load()
    if not st or not st.get("pending"):
        return
    st["tries"] = st.get("tries", 0) + 1
    if st["tries"] > MAX_TRIES:
        rollback(st)
        mark_reset("versao anterior reposta")
        machine.reset()
    _save(st)


def on_crash(err):
    """The lamp code failed to start: roll back if that follows an update."""
    st = _load()
    print("Erro ao arrancar:", err)
    try:
        with open("crash.txt", "w") as f:
            f.write(repr(err))
    except Exception:
        pass
    if st and st.get("pending"):
        rollback(st)
        time.sleep(1)
        mark_reset("versao anterior reposta (erro)")
        machine.reset()


def mark_ok():
    st = _load()
    if not st or not st.get("pending"):
        return
    for p in st.get("files", []) + st.get("removed", []):
        if _exists(p + ".bak"):
            os.remove(p + ".bak")
    os.remove(STATE)
    _note("Versao %s confirmada" % st.get("ver", "?"))
