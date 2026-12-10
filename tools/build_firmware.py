"""Build the firmware/ folder that the lamps download over WiFi (see ota.py).

Usage:  python tools/build_firmware.py <folder with the lamp sources> <version>

Compiles lamp.py and buttons.py to .mpy (smaller and lighter on the Pico's RAM),
copies the other files as they are and writes firmware/manifest.json with the
SHA-256 and size of every file. config.py and main.py are never included: they
hold each lamp's identity and passwords.
"""
import hashlib, json, os, shutil, subprocess, sys

COMPILE = ["lamp.py", "buttons.py"]            # shipped as .mpy
COPY = ["ota.py", "wifisetup.py", "ssd1306.py", "umqtt/__init__.py", "umqtt/simple.py",
        "web/style.css", "web/body.html", "web/app.js"]
REMOVE_ON_LAMP = ["lamp.py", "buttons.py"]     # the .py would shadow the new .mpy


def main(src, version, out="firmware"):
    lamp = open(os.path.join(src, "lamp.py"), encoding="utf-8").read()
    if 'FW_VERSION = "%s"' % version not in lamp:
        sys.exit("lamp.py FW_VERSION is not %s" % version)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    files = []
    for p in COMPILE:
        mpy = p[:-3] + ".mpy"
        # run inside src so error messages on the Pico say "lamp.py", not a PC path
        subprocess.check_call([sys.executable, "-m", "mpy_cross", p, "-o", os.path.abspath(os.path.join(out, mpy))], cwd=src)
        files.append(mpy)
    for p in COPY:
        os.makedirs(os.path.dirname(os.path.join(out, p)) or out, exist_ok=True)
        shutil.copy(os.path.join(src, p), os.path.join(out, p))
        files.append(p)
    man = {"version": version, "files": [], "remove": REMOVE_ON_LAMP}
    for p in files:
        data = open(os.path.join(out, p), "rb").read()
        man["files"].append({"p": p, "sha": hashlib.sha256(data).hexdigest(), "n": len(data)})
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
    print("firmware %s: %d files, %d bytes" % (version, len(files), sum(f["n"] for f in man["files"])))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
