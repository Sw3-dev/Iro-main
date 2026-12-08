#!/usr/bin/env python3
"""Supervisor para hospedagem (eOS, Docker...): roda o bot e serve um dashboard de acompanhamento.

- Inicia `bot.py` como processo filho (PAINEL=1) e o reinicia se cair (espera crescente entre tentativas).
- Lê as linhas '@@STATUS {json}' que o bot emite e conta erros/avisos do log.
- Serve em $PORT (padrão 8080): `/` (public/index.html), `/api/status` (JSON) e `/healthz`.
- O log do bot continua indo para o stdout, então aparece no log do eOS.

Variáveis: PORT, HOST (padrão 0.0.0.0), DASHBOARD_TOKEN (opcional: protege /api/status; use /?token=...).
Nunca expõe linhas de log nem segredos: só números e o estado do processo.
"""
import hmac
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
PAGINA = ROOT / "public" / "index.html"
PORT = int(os.environ.get("PORT") or 8080)
HOST = os.environ.get("HOST") or "0.0.0.0"
TOKEN = (os.environ.get("DASHBOARD_TOKEN") or "").strip()
STATUS_VELHO = 20          # s sem @@STATUS = bot considerado offline (o bot emite a cada 5 s)
ESTAVEL = 120              # s rodando = zera o backoff de reinício

lock = threading.Lock()
estado = dict(info=None, info_t=0.0, started=None, pid=None, exit_code=None, restarts=0,
              erros=0, avisos=0, ultimo_erro_t=None, supervisor_t=time.time())
parar = threading.Event()
filho = None


def logar(msg):
    print(f"{time.strftime('%H:%M:%S')} INFO servidor: {msg}", flush=True)


def tratar_linha(line):
    if line.startswith("@@STATUS "):
        try:
            info = json.loads(line[9:])
        except ValueError:
            return
        with lock:
            estado["info"], estado["info_t"] = info, time.time()
        return
    print(line, flush=True)
    with lock:
        if " ERROR " in line or " CRITICAL " in line:
            estado["erros"] += 1
            estado["ultimo_erro_t"] = time.time()
        elif " WARNING " in line:
            estado["avisos"] += 1


def parar_filho(timeout=10):
    """SIGINT primeiro: o discord.py fecha o gateway e o bot sai do Discord na hora."""
    p = filho
    if p is None or p.poll() is not None:
        return
    for sig, espera in ((signal.SIGINT, timeout), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        try:
            os.killpg(p.pid, sig)
            p.wait(espera)
            return
        except subprocess.TimeoutExpired:
            continue
        except ProcessLookupError:
            return


def supervisionar():
    global filho
    falhas = 0
    while not parar.is_set():
        env = dict(os.environ, PYTHONUNBUFFERED="1", PAINEL="1")
        filho = subprocess.Popen([sys.executable, "-u", str(ROOT / "bot.py")], cwd=ROOT, env=env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", bufsize=1,
                                 start_new_session=True)
        inicio = time.time()
        with lock:
            estado.update(started=inicio, pid=filho.pid, exit_code=None, info=None, info_t=0.0)
        logar(f"bot iniciado (pid {filho.pid})")
        for line in filho.stdout:
            tratar_linha(line.rstrip("\n"))
        code = filho.wait()
        with lock:
            estado.update(started=None, pid=None, exit_code=code, info=None)
        if parar.is_set():
            break
        falhas = 0 if time.time() - inicio >= ESTAVEL else falhas + 1
        espera = min(60, 5 * 2 ** min(falhas, 4))
        with lock:
            estado["restarts"] += 1
        logar(f"bot saiu com código {code}; reiniciando em {espera}s")
        parar.wait(espera)


def snapshot():
    agora = time.time()
    with lock:
        e = dict(estado)
    info = e["info"] if e["info"] and agora - e["info_t"] <= STATUS_VELHO else None
    rodando = e["started"] is not None
    if info and info.get("ready"):
        situacao = "online"
    elif rodando:
        situacao = "iniciando"
    else:
        situacao = "offline"
    return dict(
        situacao=situacao, agora=int(agora),
        uptime=int(agora - e["started"]) if rodando else None,
        supervisor_uptime=int(agora - e["supervisor_t"]),
        reinicios=e["restarts"], ultimo_codigo=e["exit_code"],
        erros=e["erros"], avisos=e["avisos"],
        ultimo_erro_ha=int(agora - e["ultimo_erro_t"]) if e["ultimo_erro_t"] else None,
        bot=dict(usuario=info.get("user"), servidores=info.get("guilds"), membros=info.get("members"),
                 ping_ms=info.get("ping"), comandos=info.get("commands"), libs=info.get("libs"),
                 store=info.get("store")) if info else None,
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "iro"

    def log_message(self, *a):          # sem log de acesso (o stdout é o log do bot)
        pass

    def _enviar(self, code, body, tipo):
        dados = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(dados)

    def _autorizado(self, url):
        if not TOKEN:
            return True
        dado = self.headers.get("X-Token") or (parse_qs(url.query).get("token") or [""])[0]
        return hmac.compare_digest(dado.encode(), TOKEN.encode())

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            try:
                self._enviar(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
            except OSError:
                self._enviar(404, "public/index.html não encontrado", "text/plain; charset=utf-8")
        elif url.path == "/healthz":
            self._enviar(200, "ok", "text/plain; charset=utf-8")
        elif url.path == "/api/status":
            if not self._autorizado(url):
                return self._enviar(401, '{"erro":"token"}', "application/json")
            self._enviar(200, json.dumps(snapshot(), ensure_ascii=False), "application/json; charset=utf-8")
        else:
            self._enviar(404, "não encontrado", "text/plain; charset=utf-8")

    do_HEAD = do_GET


def main():
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.daemon_threads = True

    def encerrar(*_):
        if parar.is_set():
            return
        parar.set()
        logar("encerrando...")
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, encerrar)
    signal.signal(signal.SIGINT, encerrar)
    threading.Thread(target=supervisionar, daemon=True).start()
    logar(f"dashboard em http://{HOST}:{PORT}" + (" (protegido por DASHBOARD_TOKEN)" if TOKEN else ""))
    try:
        httpd.serve_forever()
    finally:
        parar.set()
        parar_filho()
        httpd.server_close()


if __name__ == "__main__":
    main()
