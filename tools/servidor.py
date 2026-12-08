#!/usr/bin/env python3
"""Supervisor para hospedagem (eOS, Docker...): roda o bot e serve um dashboard com log e controles.

- Inicia `bot.py` como processo filho (PAINEL=1) e o reinicia se cair (espera crescente entre tentativas).
- Lê as linhas '@@STATUS {json}' que o bot emite, guarda o log (e os erros à parte) e mede memória/CPU do bot.
- Controles equivalentes ao tools/painel.py: reiniciar, parar/ligar, limpar log, limpar erros.
- Serve em $PORT (padrão 8080): `/` (public/index.html), `/api/status`, `/api/logs`, `POST /api/acao`, `/healthz`.
- O log do bot continua no stdout, então também aparece no log do eOS.

Variáveis:
  PORT, HOST (padrão 0.0.0.0)
  DASHBOARD_TOKEN  habilita log e controles (header X-Token). Sem ele o dashboard é SÓ LEITURA: o log tem nomes/IDs
                   e os botões desligam o bot, então nunca ficam abertos sem token.
  GIT_COMMIT / SOURCE_COMMIT / COMMIT_SHA  (opcional) commit exibido. Ordem de busca: variável, .git/HEAD, arquivo
                   VERSION (git archive/export-subst) e, por último, o commit mais recente no GitHub (repo público;
                   GITHUB_TOKEN opcional para repo privado).
  IRO_BOT_SCRIPT   (testes) caminho do script a rodar no lugar do bot.py.
"""
import collections
import hmac
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
PAGINA = ROOT / "public" / "index.html"
BOT = Path(os.environ.get("IRO_BOT_SCRIPT") or ROOT / "bot.py")
PORT = int(os.environ.get("PORT") or 8080)
HOST = os.environ.get("HOST") or "0.0.0.0"
TOKEN = (os.environ.get("DASHBOARD_TOKEN") or "").strip()
STATUS_VELHO = 20          # s sem @@STATUS = bot "sem resposta" (o bot emite a cada 5 s)
ESTAVEL = 120              # s rodando = zera o backoff de reinício
LOG_MAX, ERR_MAX = 1000, 500
TS = re.compile(r"^\d\d:\d\d:\d\d ")
SHA = re.compile(r"^[0-9a-f]{7,40}$")
CLK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

lock = threading.RLock()
estado = dict(info=None, info_t=0.0, started=None, pid=None, exit_code=None, restarts=0,
              erros=0, avisos=0, ultimo_erro=None, ultimo_erro_t=None, supervisor_t=time.time(),
              parado_usuario=False, reiniciando=False, pular_espera=False, proximo=None,
              versao_bot=None, in_trace=False, seq=0, cpu_amostra=None, cpu=None)
logs = collections.deque(maxlen=LOG_MAX)
erros_buf = collections.deque(maxlen=ERR_MAX)
quer_rodar = threading.Event()
quer_rodar.set()
parar = threading.Event()
filho = None


# ---------- log ----------
def registrar(line):
    """Classifica como o painel.py (err/warn/ok/dim), guarda no buffer e ecoa no stdout."""
    print(line, flush=True)
    with lock:
        tem_ts = bool(TS.match(line))
        if tem_ts:
            estado["in_trace"] = False
        kind = ""
        if " ERROR " in line or " CRITICAL " in line or (line.startswith("Traceback") and not estado["in_trace"]):
            kind, estado["in_trace"] = "err", True
            estado["erros"] += 1
            estado["ultimo_erro"] = (line[9:] if tem_ts else line).strip()[:300]
            estado["ultimo_erro_t"] = time.time()
        elif estado["in_trace"] and not tem_ts:
            kind = "err"
        elif " WARNING " in line or "⚠️" in line:
            kind = "warn"
            estado["avisos"] += 1
        elif "✅" in line or "connected to Gateway" in line or "enviada" in line:
            kind = "ok"
        elif " DEBUG " in line:
            kind = "dim"
        estado["seq"] += 1
        e = dict(n=estado["seq"], t=int(time.time()), k=kind, l=line.replace("\t", "    ")[:2000])
        logs.append(e)
        if kind == "err":
            erros_buf.append(e)


def logar(msg, nivel="INFO"):
    registrar(f"{time.strftime('%H:%M:%S')} {nivel} servidor: {msg}")


def tratar_linha(line):
    if line.startswith("@@STATUS "):
        try:
            info = json.loads(line[9:])
        except ValueError:
            return
        with lock:
            estado["info"], estado["info_t"] = info, time.time()
        return
    registrar(line)


# ---------- versão ----------
_versao_cache = (0.0, None)
_gh_cache = {}          # repo -> (quando, resultado|None)


def _github(repo, branch):
    """Último commit da branch (ou da padrão) via API do GitHub. Cache de 5 min (1 min se falhar)."""
    agora = time.time()
    quando, res = _gh_cache.get(repo, (0.0, None))
    if agora - quando < (300 if res else 60):
        return res
    try:
        hdr = {"Accept": "application/vnd.github+json", "User-Agent": "iro-dashboard"}
        if (os.environ.get("GITHUB_TOKEN") or "").strip():
            hdr["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"].strip()
        pedir = lambda caminho: json.load(urllib.request.urlopen(
            urllib.request.Request("https://api.github.com/repos/" + caminho, headers=hdr), timeout=4))
        if not branch:
            branch = pedir(repo)["default_branch"]
        c = pedir(f"{repo}/commits/{branch}")
        res = dict(commit=c["sha"], curto=c["sha"][:7], branch=branch, data=c["commit"]["committer"]["date"],
                   mensagem=c["commit"]["message"].split("\n", 1)[0])
        if not SHA.match(res["commit"]):
            res = None
    except Exception as e:
        res = None
        logar(f"não consegui consultar o GitHub ({type(e).__name__}: {e})", "WARNING")
    _gh_cache[repo] = (agora, res)
    return res


def _resolver_ref(git, ref):
    try:
        return (git / ref).read_text().strip()
    except OSError:
        pass
    try:
        for linha in (git / "packed-refs").read_text().splitlines():
            if linha.endswith(" " + ref):
                return linha.split()[0]
    except OSError:
        pass
    return None


def _ler_versao():
    sha, do_git = None, False
    for k in ("GIT_COMMIT", "SOURCE_COMMIT", "COMMIT_SHA", "GIT_SHA", "GITHUB_SHA"):
        if (os.environ.get(k) or "").strip():
            sha = os.environ[k].strip()
            break
    branch = (os.environ.get("GIT_BRANCH") or "").strip() or None
    git = ROOT / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            ref = head[4:].strip()
            branch = branch or ref.removeprefix("refs/heads/")
            if not sha:
                sha, do_git = _resolver_ref(git, ref), True
        elif not sha:
            sha, do_git = head, True
    except OSError:
        pass
    origem = "env" if sha and not do_git else "git" if sha else None
    if not sha:
        try:
            sha = (ROOT / "VERSION").read_text().split()[0]
            origem = "VERSION"
        except (OSError, IndexError):
            pass
    if sha and not SHA.match(sha):          # ex.: '$Format:%H$' sem substituição
        sha, origem = None, None
    repo = (os.environ.get("GITHUB_REPO") or "").strip()
    v = dict(commit=sha, curto=sha[:7] if sha else None, branch=branch, mensagem=None, data=None, url=None,
             pacote=None, origem=origem)
    try:
        pkg = json.loads((ROOT / "package.json").read_text())
        v["pacote"] = pkg.get("version")
        url = ((pkg.get("repository") or {}).get("url") or "").removesuffix(".git")
        if not repo and url.startswith("https://github.com/"):
            repo = url.removeprefix("https://github.com/")
    except (OSError, ValueError):
        pass
    if not sha and repo:                    # sem .git no servidor: último commit da branch no GitHub
        g = _github(repo, branch)
        if g:
            v.update(g, origem="github")
            sha = v["commit"]
    if sha and repo:
        v["url"] = f"https://github.com/{repo}/commit/{sha}"
    if sha and do_git and v["origem"] == "git" and shutil.which("git"):             # mensagem/data do commit (só se o git existir)
        try:
            r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "log", "-1", "--format=%cI%x1f%s", sha],
                               capture_output=True, text=True, timeout=3)
            if r.returncode == 0 and "\x1f" in r.stdout:
                v["data"], v["mensagem"] = r.stdout.strip().split("\x1f", 1)
        except (OSError, subprocess.SubprocessError):
            pass
    return v


def versao(forcar=False):
    global _versao_cache
    agora = time.time()
    if forcar or agora - _versao_cache[0] > 30:
        _versao_cache = (agora, _ler_versao())
    return _versao_cache[1]


# ---------- processo ----------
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


def esperar(seg):
    with lock:
        estado["proximo"] = time.time() + seg
    fim = time.time() + seg
    while time.time() < fim and not parar.is_set() and quer_rodar.is_set() and not estado["pular_espera"]:
        time.sleep(0.25)
    with lock:
        estado["pular_espera"], estado["proximo"] = False, None


def supervisionar():
    global filho
    falhas = 0
    while not parar.is_set():
        if not quer_rodar.is_set():
            parar.wait(0.5)
            continue
        env = dict(os.environ, PYTHONUNBUFFERED="1", PAINEL="1")
        p = filho = subprocess.Popen([sys.executable, "-u", str(BOT)], cwd=ROOT, env=env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     start_new_session=True)
        inicio = time.time()
        with lock:
            estado.update(started=inicio, pid=p.pid, exit_code=None, info=None, info_t=0.0,
                          parado_usuario=False, cpu_amostra=None, cpu=None, versao_bot=versao(forcar=True))
        logar(f"bot iniciado (pid {p.pid})")
        for line in p.stdout:
            tratar_linha(line.rstrip("\n"))
        code = p.wait()
        with lock:
            estado.update(started=None, pid=None, exit_code=code, info=None, cpu=None)
        if parar.is_set():
            break
        if not quer_rodar.is_set():
            logar(f"bot parado (código {code})", "WARNING")
            continue
        with lock:
            estado["restarts"] += 1
            manual, estado["reiniciando"] = estado["reiniciando"], False
        if manual:
            falhas = 0
            continue
        falhas = 0 if time.time() - inicio >= ESTAVEL else falhas + 1
        espera = min(60, 5 * 2 ** min(falhas, 4))
        logar(f"bot saiu com código {code}; reiniciando em {espera}s", "WARNING")
        esperar(espera)


def acao(nome):
    """Executa uma ação do dashboard. Devolve a mensagem para o usuário."""
    if nome == "reiniciar":
        quer_rodar.set()
        with lock:
            estado["parado_usuario"] = False
            rodando = estado["pid"] is not None
            if rodando:
                estado["reiniciando"] = True
            else:
                estado["pular_espera"] = True
        if rodando:
            logar("─── reiniciando (pedido pelo dashboard) ───", "WARNING")
            threading.Thread(target=parar_filho, daemon=True).start()
        return "Reiniciando…"
    if nome == "parar":
        with lock:
            estado["parado_usuario"] = True
            estado["reiniciando"] = False
        quer_rodar.clear()
        logar("─── parando (pedido pelo dashboard) ───", "WARNING")
        threading.Thread(target=parar_filho, daemon=True).start()
        return "Parando…"
    if nome == "ligar":
        with lock:
            estado["parado_usuario"] = False
            estado["pular_espera"] = True
        quer_rodar.set()
        return "Ligando…"
    if nome == "limpar_log":
        with lock:
            logs.clear()
        return "Log limpo."
    if nome == "limpar_erros":
        with lock:
            erros_buf.clear()
            estado["erros"], estado["ultimo_erro"], estado["ultimo_erro_t"] = 0, None, None
        return "Erros limpos."
    return None


# ---------- métricas ----------
def metricas(pid):
    """Memória (RSS), threads e CPU% do bot, lidos de /proc (Linux). None se indisponível."""
    try:
        rss = thr = None
        with open(f"/proc/{pid}/status") as f:
            for linha in f:
                if linha.startswith("VmRSS:"):
                    rss = round(int(linha.split()[1]) / 1024, 1)
                elif linha.startswith("Threads:"):
                    thr = int(linha.split()[1])
        with open(f"/proc/{pid}/stat") as f:
            campos = f.read().rsplit(")", 1)[1].split()
        ticks = int(campos[11]) + int(campos[12])
    except (OSError, ValueError, IndexError):
        return None, None, None
    agora = time.time()
    with lock:
        ant = estado["cpu_amostra"]
        if ant is None:
            estado["cpu_amostra"] = (agora, ticks)
        elif agora - ant[0] >= 2:
            estado["cpu"] = round(max(0.0, (ticks - ant[1]) / CLK / (agora - ant[0]) * 100), 1)
            estado["cpu_amostra"] = (agora, ticks)
        cpu = estado["cpu"]
    return rss, thr, cpu


def snapshot(autorizado):
    agora = time.time()
    with lock:
        e = dict(estado)
    info = e["info"]
    fresco = bool(info) and agora - e["info_t"] <= STATUS_VELHO
    if e["pid"] is None:
        sit = "parado" if e["parado_usuario"] else "caiu" if e["exit_code"] is not None else "iniciando"
    elif info and not fresco:
        sit = "sem_resposta"
    elif info and info.get("ready"):
        sit = "online"
    else:
        sit = "iniciando"
    atual, no_bot = versao(), e["versao_bot"]
    rss, threads, cpu = metricas(e["pid"]) if e["pid"] else (None, None, None)
    try:
        carga = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        carga = None
    b = info or {}
    return dict(
        situacao=sit, agora=int(agora), pid=e["pid"],
        uptime=int(agora - e["started"]) if e["started"] else None,
        supervisor_uptime=int(agora - e["supervisor_t"]),
        reinicios=e["restarts"], ultimo_codigo=e["exit_code"],
        proximo_reinicio_em=max(0, int(e["proximo"] - agora)) if e["proximo"] else None,
        erros=e["erros"], avisos=e["avisos"],
        ultimo_erro=e["ultimo_erro"] if autorizado else None,
        ultimo_erro_ha=int(agora - e["ultimo_erro_t"]) if e["ultimo_erro_t"] else None,
        bot=dict(usuario=b.get("user"), servidores=b.get("guilds"), membros=b.get("members"),
                 ping_ms=b.get("ping"), comandos=b.get("commands"), libs=b.get("libs"),
                 store=b.get("store")) if info else None,
        sistema=dict(memoria_mb=rss, threads=threads, cpu=cpu, carga=carga,
                     python=sys.version.split()[0]),
        versao=dict(atual=atual, no_bot=no_bot,
                    desatualizado=bool(no_bot and atual and e["pid"] and atual.get("origem") != "github"
                                       and no_bot.get("commit") != atual.get("commit"))),
        autorizado=autorizado, controle=bool(TOKEN),
    )


# ---------- http ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "iro"

    def log_message(self, *a):          # sem log de acesso (o stdout é o log do bot)
        pass

    def _enviar(self, code, body, tipo="application/json; charset=utf-8"):
        dados = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(dados)

    def _autorizado(self):
        dado = self.headers.get("X-Token") or ""
        if not TOKEN or not dado:
            return False
        if hmac.compare_digest(dado.encode(), TOKEN.encode()):
            return True
        time.sleep(0.5)                  # freia tentativa de adivinhar o token
        return False

    def _exigir(self):
        if self._autorizado():
            return True
        if not TOKEN:
            self._enviar(403, {"erro": "Defina DASHBOARD_TOKEN no servidor para habilitar log e controles."})
        else:
            self._enviar(401, {"erro": "Token ausente ou inválido."})
        return False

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
            self._enviar(200, snapshot(self._autorizado()))
        elif url.path == "/api/logs":
            if not self._exigir():
                return
            q = parse_qs(url.query)

            def inteiro(nome):
                try:
                    return int((q.get(nome) or ["0"])[0])
                except ValueError:
                    return 0
            desde, desde_e = inteiro("since"), inteiro("since_e")
            with lock:
                dados = dict(n=estado["seq"], logs=[x for x in logs if x["n"] > desde],
                             erros=[x for x in erros_buf if x["n"] > desde_e])
            self._enviar(200, dados)
        else:
            self._enviar(404, "não encontrado", "text/plain; charset=utf-8")

    do_HEAD = do_GET

    def do_POST(self):
        if urlparse(self.path).path != "/api/acao":
            return self._enviar(404, {"erro": "não encontrado"})
        if not self._exigir():
            return
        try:
            tam = int(self.headers.get("Content-Length") or 0)
            corpo = json.loads(self.rfile.read(tam) if 0 < tam <= 1024 else b"{}")
            nome = corpo.get("acao")
        except (ValueError, AttributeError):
            return self._enviar(400, {"erro": "JSON inválido."})
        msg = acao(nome) if isinstance(nome, str) else None
        if msg is None:
            return self._enviar(400, {"erro": "Ação desconhecida."})
        self._enviar(200, {"ok": True, "mensagem": msg})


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
    v = versao(forcar=True)
    logar(f"versão: {v['curto'] or 'desconhecida'} (origem: {v['origem'] or 'nenhuma'})")
    logar(f"dashboard em http://{HOST}:{PORT}" + (" (log e controles protegidos por DASHBOARD_TOKEN)" if TOKEN else
          " (SOMENTE LEITURA: defina DASHBOARD_TOKEN para habilitar log e controles)"))
    try:
        httpd.serve_forever()
    finally:
        parar.set()
        quer_rodar.clear()
        parar_filho()
        httpd.server_close()


if __name__ == "__main__":
    main()
