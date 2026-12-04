"""Painel do bot no terminal. Uso: bash iniciar.sh   (ou venv/bin/python tools/painel.py)

Teclas: R reiniciar · S parar/ligar · C limpar log · Q sair (mata o bot)
O bot (com PAINEL=1) imprime linhas '@@STATUS {json}' que o painel lê e esconde do log.
"""
import collections
import curses
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_MAX = 1000
TS = re.compile(r"^\d\d:\d\d:\d\d ")


def _morrer_com_o_pai():
    """Roda no processo filho (o bot): pede ao Linux que mande SIGTERM ao bot se o painel morrer por qualquer motivo
    (janela do terminal fechada, kill -9...). Sem isso o bot ficava rodando escondido e toda resposta saía em dobro."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)      # 1 = PR_SET_PDEATHSIG
    except Exception:
        pass


class BotProc:
    def __init__(self):
        self.p, self.q, self.started = None, queue.Queue(), 0.0

    @property
    def running(self):
        return self.p is not None and self.p.poll() is None

    def start(self):
        env = dict(os.environ, PYTHONUNBUFFERED="1", PAINEL="1")
        self.p = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "bot.py")], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            bufsize=1, start_new_session=True,      # sessão própria: dá para matar o grupo inteiro
            preexec_fn=_morrer_com_o_pai)
        self.started = time.time()
        threading.Thread(target=self._read, args=(self.p,), daemon=True).start()

    def _read(self, p):
        for line in p.stdout:
            self.q.put(line.rstrip("\n"))

    def stop(self, timeout=10):
        """SIGINT primeiro: o discord.py fecha o gateway e o bot some do Discord na hora.
        SIGTERM/SIGKILL só se travar."""
        p = self.p
        if p is None or p.poll() is not None:
            return
        for sig, wait in ((signal.SIGINT, timeout), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
            try:
                os.killpg(p.pid, sig)
                p.wait(wait)
                return
            except subprocess.TimeoutExpired:
                continue
            except ProcessLookupError:
                return


def put(scr, y, x, text, attr=0):
    h, w = scr.getmaxyx()
    if 0 <= y < h and 0 <= x < w - 1:
        try:
            scr.addnstr(y, x, text, w - x - 1, attr)
        except curses.error:
            pass


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


class Painel:
    def __init__(self):
        self.bot = BotProc()
        self.logs = collections.deque(maxlen=LOG_MAX)
        self.info, self.restarts = {}, -1
        self.erros = self.avisos = 0
        self.ultimo_erro, self.in_trace = "", False
        self.user_stopped, self.msg, self.msg_until = False, "", 0.0

    # ---------- bot ----------
    def start(self):
        self.info, self.user_stopped = {}, False
        self.restarts += 1
        self.bot.start()

    def flash(self, text, seconds=3):
        self.msg, self.msg_until = text, time.time() + seconds

    # ---------- log ----------
    def feed(self, line):
        if line.startswith("@@STATUS "):
            try:
                self.info = json.loads(line[9:])
                self.info["_t"] = time.time()
            except ValueError:
                pass
            return
        has_ts = bool(TS.match(line))
        if has_ts:
            self.in_trace = False
        kind = ""
        if " ERROR " in line or " CRITICAL " in line or (line.startswith("Traceback") and not self.in_trace):
            kind, self.in_trace = "err", True
            self.erros += 1
            self.ultimo_erro = f"{line[:8]} {line[9:]}".strip() if has_ts else line
        elif self.in_trace and not has_ts:
            kind = "err"
        elif " WARNING " in line or "⚠️" in line:
            kind = "warn"
            self.avisos += 1
        elif "✅" in line or "connected to Gateway" in line or "enviada" in line:
            kind = "ok"
        elif " DEBUG " in line:
            kind = "dim"
        self.logs.append((line.replace("\t", "    "), kind))

    # ---------- desenho ----------
    def estado(self):
        b = self.bot
        if not b.running:
            if self.user_stopped:
                return "PARADO", self.red
            code = b.p.returncode if b.p else "?"
            return f"CAIU (código {code})", self.red
        if not self.info.get("ready"):
            return "INICIANDO", self.yellow
        if time.time() - self.info.get("_t", 0) > 20:
            return "SEM RESPOSTA", self.yellow
        return "ONLINE", self.green

    def kv(self, scr, y, col, label, value, attr=0):
        x = 1 + col * 26
        put(scr, y, x, label + ": ", curses.A_DIM)
        put(scr, y, x + len(label) + 2, str(value), attr)

    def draw(self, scr):
        scr.erase()
        h, w = scr.getmaxyx()
        i, b = self.info, self.bot
        put(scr, 0, 0, (" IRO · ccpy".ljust(max(0, w - 10)) + time.strftime("%H:%M:%S ")).ljust(w - 1), curses.A_REVERSE | curses.A_BOLD)
        est, attr = self.estado()
        up = hms(time.time() - b.started) if b.running else "--"
        ping = i.get("ping")
        pattr = self.green if ping is not None and ping < 150 else self.yellow if ping is not None and ping < 400 else self.red
        self.kv(scr, 1, 0, "Estado", "● " + est, attr | curses.A_BOLD)
        self.kv(scr, 1, 1, "PID", b.p.pid if b.running else "--")
        self.kv(scr, 1, 2, "Uptime", up)
        self.kv(scr, 2, 0, "Bot", str(i.get("user", "--"))[:16])
        self.kv(scr, 2, 1, "Servidores", i.get("guilds", "--"))
        self.kv(scr, 2, 2, "Membros", i.get("members", "--"))
        self.kv(scr, 3, 0, "Ping", f"{ping} ms" if ping is not None else "--", pattr if ping is not None else 0)
        self.kv(scr, 3, 1, "Comandos", f"{i.get('commands', '--')} ({i.get('libs', '-')} libs)")
        self.kv(scr, 3, 2, "Store", i.get("store", "--"))
        self.kv(scr, 4, 0, "Erros", self.erros, self.red if self.erros else self.green)
        self.kv(scr, 4, 1, "Avisos", self.avisos, self.yellow if self.avisos else 0)
        self.kv(scr, 4, 2, "Reinícios", max(0, self.restarts))
        put(scr, 5, 1, "Último erro: ", curses.A_DIM)
        put(scr, 5, 14, self.ultimo_erro or "nenhum", self.red if self.ultimo_erro else self.green)
        put(scr, 6, 0, ("─ Log " + "─" * w)[: w - 1], curses.A_DIM)
        rows = h - 8
        attrs = {"err": self.red, "warn": self.yellow, "ok": self.green, "dim": curses.A_DIM, "": 0}
        for n, (line, kind) in enumerate(list(self.logs)[-rows:] if rows > 0 else []):
            put(scr, 7 + n, 1, line, attrs[kind])
        foot = " [R] Reiniciar  [S] Parar/Ligar  [C] Limpar log  [Q] Sair "
        if self.msg and time.time() < self.msg_until:
            foot += "│ " + self.msg
        put(scr, h - 1, 0, foot.ljust(w - 1), curses.A_REVERSE)
        scr.refresh()

    # ---------- loop ----------
    def loop(self, scr):
        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()
        for n, c in enumerate((curses.COLOR_GREEN, curses.COLOR_RED, curses.COLOR_YELLOW), 1):
            curses.init_pair(n, c, -1)
        self.green, self.red, self.yellow = (curses.color_pair(n) | curses.A_BOLD for n in (1, 2, 3))
        scr.timeout(200)
        self.start()
        while True:
            for _ in range(500):
                try:
                    self.feed(self.bot.q.get_nowait())
                except queue.Empty:
                    break
            self.draw(scr)
            k = scr.getch()
            key = chr(k).lower() if 0 <= k < 256 else ""
            if key == "q":
                self.flash("Encerrando o bot...")
                self.draw(scr)
                self.bot.stop()
                return
            if key == "r":
                self.flash("Reiniciando...")
                self.draw(scr)
                self.bot.stop()
                self.logs.append(("─── reiniciando ───", "warn"))
                self.start()
            elif key == "s":
                if self.bot.running:
                    self.flash("Parando...")
                    self.draw(scr)
                    self.user_stopped = True
                    self.bot.stop()
                else:
                    self.start()
            elif key == "c":
                self.logs.clear()


def main():
    for s in (signal.SIGTERM, signal.SIGHUP):          # fechar o terminal não pode deixar o bot órfão
        signal.signal(s, lambda *_: sys.exit(0))
    painel = Painel()
    try:
        curses.wrapper(painel.loop)
    except KeyboardInterrupt:
        pass
    finally:
        painel.bot.stop()
    time.sleep(0.3)                      # dá tempo da thread de leitura entregar as últimas linhas
    while not painel.bot.q.empty():
        painel.feed(painel.bot.q.get_nowait())
    for line, _ in list(painel.logs)[-6:]:
        print(line)
    code = painel.bot.p.returncode if painel.bot.p else None
    print(f"Bot encerrado (código {code}).")


if __name__ == "__main__":
    main()