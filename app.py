"""
Painel de TV da Prefeitura
--------------------------
- /         -> tela exibida na TV (alterna os sites + relógio, data e clima)
- /admin    -> painel para escolher os sites, tempo de cada um e a cidade do clima
- /controle -> controle remoto: pausar, avançar, mostrar um link agora, transmitir
- /transmitir -> compartilha a tela/janela/aba de qualquer computador da rede na TV
                 (precisa ser aberto em https://IP:5443, exigência dos navegadores)

Execute:  python app.py   (depois abra http://IP-DO-SERVIDOR:5000 na TV)
"""
import datetime
import ipaddress
import logging
import socket
import ssl
import hashlib
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import uuid
from functools import wraps

from flask import (Flask, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.serving import make_server

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "troque-esta-chave-secreta")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "prefeitura")
HTTP_PORT = int(os.environ.get("PORT", 5000))
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", 5443))
CERT_DIR = os.path.join(BASE_DIR, "certs")

_lock = threading.Lock()

DEFAULT_CONFIG = {
    "city": {
        "name": "Brasília",
        "latitude": -15.7797,
        "longitude": -47.9297,
        "timezone": "America/Sao_Paulo",
    },
    "title": "Prefeitura Municipal",
    "display": None,  # preenchido com DEFAULT_DISPLAY
    "sites": [
        {
            "id": "exemplo1",
            "name": "Wikipédia",
            "url": "https://pt.wikipedia.org/wiki/Brasil",
            "duration": 30,
            "active": True,
        },
        {
            "id": "exemplo2",
            "name": "OpenStreetMap",
            "url": "https://www.openstreetmap.org/export/embed.html?bbox=-48.1,-15.9,-47.8,-15.7&layer=mapnik",
            "duration": 20,
            "active": True,
        },
    ],
}


# Ajustes de tela (valores em % da tela)
DEFAULT_DISPLAY = {
    "margin_top": 0,      # margens de segurança: TVs costumam "cortar" as bordas
    "margin_right": 0,
    "margin_bottom": 0,
    "margin_left": 0,
    "bar_height": 13,     # altura da barra de informações
    "bar_position": "bottom",  # "bottom" ou "top"
    "show_forecast": True,
    "show_seconds": True,
    "guide": False,       # mostra uma moldura de ajuste para calibrar as margens
}
DISPLAY_LIMITS = {
    "margin_top": (0, 20), "margin_right": (0, 20), "margin_bottom": (0, 20),
    "margin_left": (0, 20), "bar_height": (6, 30),
}
DEFAULT_CONFIG["display"] = dict(DEFAULT_DISPLAY)


def display_settings(cfg):
    d = dict(DEFAULT_DISPLAY)
    d.update(cfg.get("display") or {})
    return d


def clean_display(data, current):
    d = dict(current)
    for key, (lo, hi) in DISPLAY_LIMITS.items():
        if key in data:
            try:
                d[key] = max(lo, min(hi, round(float(data[key]), 1)))
            except (TypeError, ValueError):
                pass
    if data.get("bar_position") in ("bottom", "top"):
        d["bar_position"] = data["bar_position"]
    for key in ("show_forecast", "show_seconds", "guide"):
        if key in data:
            d[key] = bool(data[key])
    return d


# ---------------------------------------------------------------- config ---
def load_config():
    with _lock:
        if not os.path.exists(CONFIG_FILE):
            save_config_unlocked(DEFAULT_CONFIG)
            return json.loads(json.dumps(DEFAULT_CONFIG))
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)


def save_config_unlocked(cfg):
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)


def save_config(cfg):
    with _lock:
        save_config_unlocked(cfg)


def config_version(cfg):
    """Assinatura simples para a TV saber quando a configuração mudou."""
    return hashlib.md5(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- clima ----
# Usa a API gratuita Open-Meteo (não precisa de chave).
_weather_cache = {"key": None, "time": 0, "data": None}
WEATHER_TTL = 10 * 60  # 10 minutos

WEATHER_CODES = {
    0: ("Céu limpo", "☀️"),
    1: ("Predominantemente limpo", "🌤️"),
    2: ("Parcialmente nublado", "⛅"),
    3: ("Nublado", "☁️"),
    45: ("Neblina", "🌫️"),
    48: ("Neblina com geada", "🌫️"),
    51: ("Garoa fraca", "🌦️"),
    53: ("Garoa", "🌦️"),
    55: ("Garoa forte", "🌧️"),
    56: ("Garoa congelante", "🌧️"),
    57: ("Garoa congelante", "🌧️"),
    61: ("Chuva fraca", "🌦️"),
    63: ("Chuva", "🌧️"),
    65: ("Chuva forte", "🌧️"),
    66: ("Chuva congelante", "🌧️"),
    67: ("Chuva congelante", "🌧️"),
    71: ("Neve fraca", "🌨️"),
    73: ("Neve", "🌨️"),
    75: ("Neve forte", "❄️"),
    77: ("Grãos de neve", "🌨️"),
    80: ("Pancadas de chuva", "🌦️"),
    81: ("Pancadas de chuva", "🌧️"),
    82: ("Pancadas fortes", "⛈️"),
    85: ("Pancadas de neve", "🌨️"),
    86: ("Pancadas de neve", "🌨️"),
    95: ("Trovoada", "⛈️"),
    96: ("Trovoada com granizo", "⛈️"),
    99: ("Trovoada com granizo", "⛈️"),
}


def http_get_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "painel-tv/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_weather(city):
    params = urllib.parse.urlencode({
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,"
                   "weather_code,wind_speed_10m,is_day",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code,"
                 "precipitation_probability_max",
        "timezone": city.get("timezone") or "auto",
        "forecast_days": 4,
    })
    raw = http_get_json("https://api.open-meteo.com/v1/forecast?" + params)
    cur = raw["current"]
    desc, icon = WEATHER_CODES.get(cur["weather_code"], ("—", "🌡️"))
    if not cur.get("is_day", 1) and cur["weather_code"] in (0, 1):
        icon = "🌙"
    daily = raw["daily"]
    forecast = []
    for i, day in enumerate(daily["time"]):
        d, ic = WEATHER_CODES.get(daily["weather_code"][i], ("—", "🌡️"))
        forecast.append({
            "date": day,
            "max": round(daily["temperature_2m_max"][i]),
            "min": round(daily["temperature_2m_min"][i]),
            "rain": daily["precipitation_probability_max"][i],
            "description": d,
            "icon": ic,
        })
    return {
        "city": city["name"],
        "temperature": round(cur["temperature_2m"]),
        "feels_like": round(cur["apparent_temperature"]),
        "humidity": cur["relative_humidity_2m"],
        "wind": round(cur["wind_speed_10m"]),
        "description": desc,
        "icon": icon,
        "forecast": forecast,
    }


def get_weather(city):
    key = (city["latitude"], city["longitude"])
    now = time.time()
    if _weather_cache["key"] == key and now - _weather_cache["time"] < WEATHER_TTL:
        return _weather_cache["data"]
    try:
        data = fetch_weather(city)
        _weather_cache.update(key=key, time=now, data=data)
        return data
    except Exception as exc:  # sem internet, API fora do ar etc.
        app.logger.warning("Falha ao buscar clima: %s", exc)
        if _weather_cache["key"] == key and _weather_cache["data"]:
            return _weather_cache["data"]  # usa o último valor conhecido
        return None


# ---------------------------------------------------------------- auth -----
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "não autorizado"}), 401
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASSWORD:
            session["admin"] = True
            nxt = request.args.get("next", "")
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("admin")
            return redirect(nxt)
        error = "Senha incorreta."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- páginas --
@app.route("/")
def display():
    return render_template("display.html")


@app.route("/admin")
@login_required
def admin():
    return render_template("admin.html")


@app.route("/controle")
@login_required
def controle():
    return render_template("controle.html", https_port=HTTPS_PORT)


@app.route("/transmitir")
@login_required
def transmitir():
    return render_template("transmitir.html", https_port=HTTPS_PORT)


# ---------------------------------------------------------------- API TV ---
@app.route("/api/display")
def api_display():
    cfg = load_config()
    sites = [s for s in cfg["sites"] if s.get("active", True)]
    return jsonify({
        "version": config_version(cfg),
        "title": cfg.get("title", ""),
        "timezone": cfg["city"].get("timezone", "America/Sao_Paulo"),
        "display": display_settings(cfg),
        "sites": sites,
    })


@app.route("/api/weather")
def api_weather():
    cfg = load_config()
    data = get_weather(cfg["city"])
    if data is None:
        return jsonify({"error": "clima indisponível"}), 503
    return jsonify(data)


# ---------------------------------------------------------------- API admin
def clean_site(data, existing_id=None):
    name = str(data.get("name", "")).strip()
    url = str(data.get("url", "")).strip()
    try:
        duration = int(data.get("duration", 30))
    except (TypeError, ValueError):
        duration = 30
    try:
        zoom = int(data.get("zoom", 100))
    except (TypeError, ValueError):
        zoom = 100
    if not url:
        raise ValueError("Informe a URL do site.")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return {
        "id": existing_id or uuid.uuid4().hex[:10],
        "name": name or url,
        "url": url,
        "duration": max(5, min(duration, 86400)),
        "zoom": max(25, min(zoom, 300)),
        "active": bool(data.get("active", True)),
    }


@app.route("/api/config")
@login_required
def api_get_config():
    cfg = load_config()
    cfg["display"] = display_settings(cfg)
    return jsonify(cfg)


@app.route("/api/sites", methods=["POST"])
@login_required
def api_add_site():
    cfg = load_config()
    try:
        site = clean_site(request.get_json(force=True))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    cfg["sites"].append(site)
    save_config(cfg)
    return jsonify(site), 201


@app.route("/api/sites/<site_id>", methods=["PUT"])
@login_required
def api_update_site(site_id):
    cfg = load_config()
    for i, s in enumerate(cfg["sites"]):
        if s["id"] == site_id:
            try:
                cfg["sites"][i] = clean_site(request.get_json(force=True), site_id)
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            save_config(cfg)
            return jsonify(cfg["sites"][i])
    return jsonify({"error": "site não encontrado"}), 404


@app.route("/api/sites/<site_id>", methods=["DELETE"])
@login_required
def api_delete_site(site_id):
    cfg = load_config()
    cfg["sites"] = [s for s in cfg["sites"] if s["id"] != site_id]
    save_config(cfg)
    return jsonify({"ok": True})


@app.route("/api/sites/order", methods=["POST"])
@login_required
def api_reorder_sites():
    order = request.get_json(force=True).get("order", [])
    cfg = load_config()
    by_id = {s["id"]: s for s in cfg["sites"]}
    new = [by_id.pop(i) for i in order if i in by_id]
    new.extend(by_id.values())  # qualquer um que tenha ficado de fora
    cfg["sites"] = new
    save_config(cfg)
    return jsonify({"ok": True})


@app.route("/api/settings", methods=["POST"])
@login_required
def api_settings():
    data = request.get_json(force=True)
    cfg = load_config()
    if "title" in data:
        cfg["title"] = str(data["title"]).strip()
    if "display" in data:
        cfg["display"] = clean_display(data["display"], display_settings(cfg))
    if "city" in data:
        c = data["city"]
        cfg["city"] = {
            "name": str(c["name"]),
            "latitude": float(c["latitude"]),
            "longitude": float(c["longitude"]),
            "timezone": str(c.get("timezone") or "America/Sao_Paulo"),
        }
    save_config(cfg)
    return jsonify(cfg)


@app.route("/api/geocode")
@login_required
def api_geocode():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    params = urllib.parse.urlencode({"name": q, "count": 8, "language": "pt"})
    try:
        raw = http_get_json("https://geocoding-api.open-meteo.com/v1/search?" + params)
    except Exception as exc:
        return jsonify({"error": f"Falha na busca: {exc}"}), 502
    results = []
    for r in raw.get("results", []):
        label = ", ".join(x for x in [r.get("name"), r.get("admin1"), r.get("country")] if x)
        results.append({
            "name": r.get("name"),
            "label": label,
            "latitude": r["latitude"],
            "longitude": r["longitude"],
            "timezone": r.get("timezone", "America/Sao_Paulo"),
        })
    return jsonify(results)


# ---------------------------------------------------------------- controle remoto
# Estado em memória compartilhado entre os computadores de controle e a(s) TV(s).
_state_lock = threading.Lock()
STATE = {
    "paused": False,
    "override": None,   # None | {"type": "url", ...} | {"type": "stream", ...}
    "cmd_seq": 0,       # número do último comando (a TV executa cada um uma vez)
    "cmd": None,        # {"action": "next" | "prev" | "goto", "id": ...}
}
TVS = {}                # tv_id -> {"showing": {...}, "seen": timestamp, "ip": ...}
STREAM_TIMEOUT = 8      # segundos sem sinal do computador que transmite => encerra
STREAMS = {}            # stream_id -> {"heartbeat", "offers": {viewer: sdp}, "answers": {...}}


def _expire_overrides():
    """Encerra links temporários vencidos e transmissões abandonadas."""
    ov = STATE["override"]
    now = time.time()
    if not ov:
        return
    if ov["type"] == "url" and ov.get("until") and now > ov["until"]:
        STATE["override"] = None
    elif ov["type"] == "stream":
        st = STREAMS.get(ov["id"])
        if not st or now - st["heartbeat"] > STREAM_TIMEOUT:
            STREAMS.pop(ov["id"], None)
            STATE["override"] = None


def _push_cmd(cmd):
    STATE["cmd_seq"] += 1
    STATE["cmd"] = cmd


def _public_state():
    return {
        "paused": STATE["paused"],
        "override": STATE["override"],
        "cmd_seq": STATE["cmd_seq"],
        "cmd": STATE["cmd"],
    }


@app.route("/api/tv/poll", methods=["POST"])
def api_tv_poll():
    """A TV chama isto a cada ~1,5 s: informa o que está mostrando e recebe ordens."""
    data = request.get_json(silent=True) or {}
    tv_id = str(data.get("tv_id", ""))[:40] or request.remote_addr
    with _state_lock:
        TVS[tv_id] = {"showing": data.get("showing"), "seen": time.time(),
                      "ip": request.remote_addr}
        _expire_overrides()
        out = _public_state()
    out["version"] = config_version(load_config())
    return jsonify(out)


@app.route("/api/control/status")
@login_required
def api_control_status():
    cfg = load_config()
    now = time.time()
    with _state_lock:
        _expire_overrides()
        tvs = [{"id": k, "ip": v["ip"], "showing": v["showing"]}
               for k, v in TVS.items() if now - v["seen"] < 10]
        out = _public_state()
    out["tvs"] = tvs
    out["sites"] = [s for s in cfg["sites"] if s.get("active", True)]
    return jsonify(out)


@app.route("/api/control", methods=["POST"])
@login_required
def api_control():
    data = request.get_json(force=True)
    action = data.get("action")
    with _state_lock:
        if action in ("next", "prev"):
            STATE["override"] = None
            STATE["paused"] = False
            _push_cmd({"action": action})
        elif action == "goto":
            STATE["override"] = None
            _push_cmd({"action": "goto", "id": str(data.get("id"))})
        elif action == "pause":
            STATE["paused"] = True
        elif action == "resume":
            STATE["paused"] = False
        elif action == "show_url":
            url = str(data.get("url", "")).strip()
            if not url:
                return jsonify({"error": "Informe o endereço."}), 400
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            try:
                minutes = float(data.get("minutes") or 0)
            except (TypeError, ValueError):
                minutes = 0
            STATE["override"] = {
                "type": "url", "id": uuid.uuid4().hex[:8], "url": url,
                "name": str(data.get("name") or url)[:120],
                "zoom": int(data.get("zoom") or 100),
                "until": time.time() + minutes * 60 if minutes > 0 else None,
            }
        elif action == "clear":
            ov = STATE["override"]
            if ov and ov["type"] == "stream":
                STREAMS.pop(ov["id"], None)
            STATE["override"] = None
        else:
            return jsonify({"error": "ação desconhecida"}), 400
        return jsonify(_public_state())


# ---------------------------------------------------------------- transmissão de tela
# Sinalização WebRTC por HTTP: a TV manda uma "oferta", o computador que transmite
# responde. O vídeo em si vai direto do computador para a TV pela rede local.
@app.route("/api/stream/start", methods=["POST"])
@login_required
def api_stream_start():
    data = request.get_json(silent=True) or {}
    sid = uuid.uuid4().hex[:12]
    with _state_lock:
        old = STATE["override"]
        if old and old["type"] == "stream":
            STREAMS.pop(old["id"], None)  # a nova transmissão substitui a anterior
        STREAMS[sid] = {"heartbeat": time.time(), "offers": {}, "answers": {}}
        STATE["override"] = {
            "type": "stream", "id": sid,
            "name": str(data.get("name") or "Transmissão")[:120],
            "from": request.remote_addr,
        }
    return jsonify({"id": sid})


@app.route("/api/stream/<sid>/heartbeat", methods=["POST"])
@login_required
def api_stream_heartbeat(sid):
    """Mantém a transmissão viva e entrega as ofertas das TVs que querem assistir."""
    with _state_lock:
        st = STREAMS.get(sid)
        if not st:
            return jsonify({"stopped": True})
        st["heartbeat"] = time.time()
        offers = [{"viewer": v, "sdp": sdp} for v, sdp in st["offers"].items()]
        st["offers"] = {}
    return jsonify({"stopped": False, "offers": offers})


@app.route("/api/stream/<sid>/answer", methods=["POST"])
@login_required
def api_stream_answer(sid):
    data = request.get_json(force=True)
    with _state_lock:
        st = STREAMS.get(sid)
        if not st:
            return jsonify({"error": "transmissão encerrada"}), 404
        st["answers"][str(data["viewer"])] = data["sdp"]
    return jsonify({"ok": True})


@app.route("/api/stream/<sid>/stop", methods=["POST"])
@login_required
def api_stream_stop(sid):
    with _state_lock:
        STREAMS.pop(sid, None)
        ov = STATE["override"]
        if ov and ov["type"] == "stream" and ov["id"] == sid:
            STATE["override"] = None
    return jsonify({"ok": True})


# usados pela TV (sem login, assim como a própria tela da TV)
@app.route("/api/stream/<sid>/offer", methods=["POST"])
def api_stream_offer(sid):
    data = request.get_json(force=True)
    with _state_lock:
        st = STREAMS.get(sid)
        if not st:
            return jsonify({"error": "transmissão encerrada"}), 404
        viewer = str(data["viewer"])[:40]
        st["answers"].pop(viewer, None)
        st["offers"][viewer] = data["sdp"]
    return jsonify({"ok": True})


@app.route("/api/stream/<sid>/answer")
def api_stream_get_answer(sid):
    viewer = request.args.get("viewer", "")
    with _state_lock:
        st = STREAMS.get(sid)
        if not st:
            return jsonify({"error": "transmissão encerrada"}), 404
        sdp = st["answers"].pop(viewer, None)
    if sdp is None:
        return ("", 204)
    return jsonify({"sdp": sdp})


# ---------------------------------------------------------------- HTTPS
def local_ips():
    ips = {"127.0.0.1"}
    try:  # descobre o IP principal da máquina na rede (não envia dados)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("10.255.255.255", 1))
            ips.add(sk.getsockname()[0])
    except OSError:
        pass
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(ips)


def ensure_certificate():
    """Cria um certificado autoassinado para o HTTPS da rede local (uma vez)."""
    cert = os.path.join(CERT_DIR, "cert.pem")
    key = os.path.join(CERT_DIR, "key.pem")
    ips = local_ips()
    stamp = os.path.join(CERT_DIR, "ips.txt")
    if os.path.exists(cert) and os.path.exists(key) and os.path.exists(stamp):
        with open(stamp, encoding="utf-8") as f:
            if f.read() == ",".join(ips):
                return cert, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    os.makedirs(CERT_DIR, exist_ok=True)
    pkey = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Painel TV (rede local)")])
    san = [x509.DNSName("localhost"), x509.DNSName(socket.gethostname())]
    san += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(pkey.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(pkey, hashes.SHA256())
    )
    with open(key, "wb") as f:
        f.write(pkey.private_bytes(serialization.Encoding.PEM,
                                   serialization.PrivateFormat.TraditionalOpenSSL,
                                   serialization.NoEncryption()))
    with open(cert, "wb") as f:
        f.write(certificate.public_bytes(serialization.Encoding.PEM))
    with open(stamp, "w", encoding="utf-8") as f:
        f.write(",".join(ips))
    return cert, key


def main():
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # evita log de cada consulta
    # host 0.0.0.0 permite acessar de outros computadores da rede
    servers = [("http", HTTP_PORT, make_server("0.0.0.0", HTTP_PORT, app, threaded=True))]
    try:
        cert, key = ensure_certificate()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        servers.append(("https", HTTPS_PORT,
                        make_server("0.0.0.0", HTTPS_PORT, app, threaded=True, ssl_context=ctx)))
    except ImportError:
        print("! Pacote 'cryptography' não instalado: transmissão de tela desativada.")
        print("  Rode: pip install -r requirements.txt")

    ips = [ip for ip in local_ips() if not ip.startswith("127.")] or ["localhost"]
    print("\nPainel TV rodando. Endereços na rede:")
    for ip in ips:
        print(f"  TV ............ http://{ip}:{HTTP_PORT}/")
        print(f"  Administração . http://{ip}:{HTTP_PORT}/admin")
        print(f"  Controle ...... http://{ip}:{HTTP_PORT}/controle")
        if len(servers) > 1:
            print(f"  Transmitir .... https://{ip}:{HTTPS_PORT}/transmitir")
    print("\nCtrl+C para encerrar.\n")

    for _, _, srv in servers[1:]:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        servers[0][2].serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
