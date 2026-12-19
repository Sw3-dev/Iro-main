"""Versão do repositório que o bot está rodando + novidades (commit/PR) após reinício automático.

A versão vem, nesta ordem, de: variáveis de ambiente (GIT_COMMIT...), .git, arquivo VERSION e, por fim,
do último commit da branch no GitHub (repo público). O último commit anunciado fica em .ultima_versao:
se mudou desde a partida anterior, o reinício foi por atualização e o aviso ganha o botão de novidades.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

import discord

BASE_DIR = Path(__file__).resolve().parent
ARQ_ULTIMA = BASE_DIR / ".ultima_versao"
SHA = re.compile(r"^[0-9a-f]{40}$")
PREFIXO = "versao:novidades:"
REPO_PADRAO = "Sw3-dev/Iro-main"


def _repo():
    return (os.environ.get("GITHUB_REPO") or "").strip() or REPO_PADRAO


def _git(*args):
    if not shutil.which("git"):
        return None
    try:
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(BASE_DIR), *args],
                           capture_output=True, text=True, timeout=4)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _ler_sha():
    for k in ("GIT_COMMIT", "SOURCE_COMMIT", "COMMIT_SHA", "GIT_SHA", "GITHUB_SHA"):
        v = (os.environ.get(k) or "").strip()
        if SHA.match(v):
            return v
    v = _git("rev-parse", "HEAD")
    if v and SHA.match(v):
        return v
    try:
        v = (BASE_DIR / "VERSION").read_text().split()[0]
        if SHA.match(v):
            return v
    except (OSError, IndexError):
        pass
    return None


def _api(caminho):
    hdr = {"Accept": "application/vnd.github+json", "User-Agent": "iro-bot"}
    if (os.environ.get("GITHUB_TOKEN") or "").strip():
        hdr["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"].strip()
    req = urllib.request.Request("https://api.github.com/repos/" + caminho, headers=hdr)
    return json.load(urllib.request.urlopen(req, timeout=5))


def versao():
    """{'commit','curto'} da versão em execução (commit None se não der para descobrir)."""
    sha = _ler_sha()
    if not sha:
        try:
            sha = _api(f"{_repo()}/commits/HEAD")["sha"]
        except Exception:
            sha = None
    return dict(commit=sha, curto=sha[:7] if sha else None)


def detalhes(sha):
    """Mensagem completa, autor, data, link do commit e PR associado (None onde não souber)."""
    d = dict(commit=sha, curto=sha[:7], mensagem=None, autor=None, data=None,
             url=f"https://github.com/{_repo()}/commit/{sha}", pr=None, pr_titulo=None, pr_url=None)
    try:
        c = _api(f"{_repo()}/commits/{sha}")
        d["mensagem"] = c["commit"]["message"]
        d["autor"] = (c.get("author") or {}).get("login") or c["commit"]["author"]["name"]
        d["data"] = c["commit"]["committer"]["date"]
        d["url"] = c.get("html_url") or d["url"]
    except Exception:
        out = _git("log", "-1", "--format=%an%x1f%cI%x1f%B", sha)
        if out and out.count("\x1f") >= 2:
            d["autor"], d["data"], d["mensagem"] = out.split("\x1f", 2)
    try:
        prs = _api(f"{_repo()}/commits/{sha}/pulls")
        if prs:
            d["pr"], d["pr_titulo"], d["pr_url"] = prs[0]["number"], prs[0]["title"], prs[0]["html_url"]
    except Exception:
        pass
    if not d["pr"] and d["mensagem"]:       # merge commit: "Merge pull request #18 from ..."
        m = re.match(r"Merge pull request #(\d+)", d["mensagem"])
        if m:
            d["pr"], d["pr_url"] = int(m.group(1)), f"https://github.com/{_repo()}/pull/{m.group(1)}"
    return d


def mudou_desde_ultima(sha):
    """True só se já havia versão anunciada e ela é diferente (reinício por atualização). Grava a atual."""
    try:
        anterior = ARQ_ULTIMA.read_text().strip()
    except OSError:
        anterior = None
    if sha:
        try:
            ARQ_ULTIMA.write_text(sha + "\n")
        except OSError:
            pass
    return bool(sha and anterior and SHA.match(anterior) and anterior != sha)


def embed_novidades(d):
    titulo = d["pr_titulo"] or (d["mensagem"] or "").split("\n", 1)[0] or "Atualização"
    emb = discord.Embed(title="🆕 Novidades da atualização", colour=discord.Colour(0x5865F2),
                        description=f"**{titulo}**"[:4000], url=d["url"])
    corpo = (d["mensagem"] or "").split("\n", 1)[1].strip() if d["mensagem"] and "\n" in d["mensagem"] else ""
    if corpo:
        emb.add_field(name="Detalhes", value=corpo[:1000], inline=False)
    emb.add_field(name="Commit", value=f"[`{d['curto']}`]({d['url']})", inline=True)
    if d["pr"]:
        emb.add_field(name="PR", value=f"[#{d['pr']}]({d['pr_url']})", inline=True)
    if d["autor"]:
        emb.add_field(name="Autor", value=d["autor"], inline=True)
    return emb


def botao(sha):
    v = discord.ui.View(timeout=None)
    v.add_item(discord.ui.Button(style=discord.ButtonStyle.secondary, label="Novidades", emoji="🆕",
                                 custom_id=PREFIXO + sha))
    return v


async def on_component(interaction):
    sha = interaction.data.get("custom_id", "")[len(PREFIXO):]
    if not SHA.match(sha):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    d = await asyncio.to_thread(detalhes, sha)
    await interaction.followup.send(embed=embed_novidades(d), ephemeral=True)
