"""Gera minions_cc.json (lista de comandos no formato do CC) a partir de templates. Uso: python gen.py <saida.json> <Minions_status-Q30om.json>"""
import json, re, sys

SLOTS = 6
OUT, OLD = sys.argv[1], sys.argv[2]
ZIP = sys.argv[3] if len(sys.argv) > 3 else None

# campo -> (chave no $let, variável do slot ativo; {n} = número do slot). `chave` é o nome no objeto dos salvos.
FIELDS = [
    ("nome", "f_nome", "minion{n}"), ("hp", "f_hp", "minionhp{n}"), ("hpmax", "f_hpmax", "minionhpmax{n}"),
    ("ch", "f_ch", "minion_ch{n}"), ("chmax", "f_chmax", "minion_chmax{n}"), ("def", "f_def", "minion_def{n}"),
    ("race", "f_race", "minion_race{n}"), ("h1", "f_h1", "hab_um{n}"), ("h2", "f_h2", "hab_dois{n}"),
    ("h3", "f_h3", "hab_tres{n}"), ("cor", "f_cor", "cor_minion{n}"), ("img", "f_img", "image_minion{n}"),
    ("roll", "f_roll", "minion_roll{n}"), ("dano", "f_dano", "minion_dano{n}"), ("nodef", "f_nodef", "minion_nodef{n}"),
    ("hpb", "f_hpb", "minion_hpbase{n}"), ("chb", "f_chb", "minion_chbase{n}"), ("defb", "f_defb", "minion_defbase{n}"),
]

# (chaves aceitas, rótulo, emoji, mult hp, mult chakra, mult defesa, defesa inata, chakra inato, dano extra, roll)
RACAS = [
    (["humano", "humanoshinobi", "shinobi"], "Humano/Shinobi", "", 1.10, 1.10, 1.10, 500, 0, 0, 10),
    (["homemcobra", "humanocobra", "cobra"], "Humano-Cobra", "", 1.05, 1.05, 1.25, 1000, 0, 0, 10),
    (["homempeixe", "humanopeixe", "peixe"], "Humano-Peixe", "", 1.05, 1.25, 1.05, 500, 5000, 0, 10),
    (["mecha"], "Mecha", "", 0.90, 1.35, 1.05, 500, 0, 0, 10),
    (["marionete"], "Marionete", "", 1.35, 0.90, 1.05, 500, 0, 0, 10),
    (["wendigo"], "Wendigo", "", 1.10, 1.10, 1.10, 500, 0, 0.15, 10),
    (["otsutsuki"], "Otsutsuki", "", 1.10, 1.50, 1.10, 500, 0, 0, 10),
    (["inuzuka"], "Inuzuka", "🐶", 1.05, 1.00, 1.05, 0, 0, 0.15, 13),
    (["izunu"], "Izunu", "🐱", 1.05, 1.05, 1.00, 0, 0, 0.15, 13),
    (["tenro"], "Tenro", "🐺", 1.10, 1.00, 1.10, 0, 0, 0.25, 12),
]
NO_RACE = ["nenhuma", "nenhum", "nada", "none", "limpar", "-"]

ITEMS = []
def item(token, trig, code, ttype="word", filename="", minperms=0, folder="Minions"):
    ITEMS.append({"code": code.strip("\n") + "\n", "filename": filename or trig, "ttype": ttype, "tword": trig,
                  "channeli": "", "rolei": "", "minperms": minperms, "cmdPerms": str(minperms), "clone": False,
                  "channelUsed": "0", "status": True, "token": token, "folder": folder})

def lib(token, name, code): item(token, name, code, "library", f"lib {name}")

def clean(expr):  # "undefined" (variável nunca gravada) vira vazio
    return f"$replaceText[{expr};undefined;]"


# Referência da porcentagem em add/sub: `atual` (do valor atual) ou `max`/`maximo`/`máximo` (do máximo). Obrigatória em add/sub.
def ref_de(tok, dst):
    """Linhas CC: $let[dst;atual|max|] conforme a palavra em `tok`."""
    return [f"$let[{dst};]", f"$let[rf;$toLowerCase[{tok}]]", "$if[$get[rf]==atual]", f"$let[{dst};atual]",
            "$elseIf[$get[rf]==max||$get[rf]==maximo||$get[rf]==máximo]", f"$let[{dst};max]", "$endif"]


ERRO_REF = "Diga a referência da porcentagem: `atual` (do valor atual) ou `max` (do máximo). Ex.: `!subhp 10% atual`, `!subhp 15% max`."

# ---------------------------------------------------------------- mn_config
lib("mnCfg", "mn_config", """
// Configuração visual dos Minions. Para trocar um emoji de habilidade, edite só a linha dele.
$let[emj_h1;<:Habum:1579655863663337472>]
$let[emj_h2;<:habdois:1579660448859693197>]
$let[emj_h3;<:habtres:1579660488889860116>]
$let[cor_padrao;#ffffff]
$let[thumb;https://lh3.googleusercontent.com/d/1rlzg50EA2VD_-skajKac8LUikIAlVFLU]
""")

# ---------------------------------------------------------------- carregar / salvar slot ativo
# entrada: $let[slot;n] e $let[dono;id]
lib("mnLdS", "mn_load_slot", "\n".join(f"$let[{k};{clean('$getuservar[' + v.replace('{n}', '$get[slot]') + ';$get[dono]]')}]" for _, k, v in FIELDS) + """
$if[$isNumber[$get[f_hpmax]]!=true]
$let[f_hpmax;$get[f_hp]]
$endif
$if[$isNumber[$get[f_chmax]]!=true]
$let[f_chmax;$get[f_ch]]
$endif
$if[$isNumber[$get[f_roll]]!=true]
$let[f_roll;10]
$endif
$if[$isNumber[$get[f_dano]]!=true]
$let[f_dano;1]
$endif
""")
lib("mnSvS", "mn_save_slot", "\n".join(f"$setuservar[{v.replace('{n}', '$get[slot]')};$get[{k}];$get[dono]]" for _, k, v in FIELDS))

# ---------------------------------------------------------------- carregar / salvar minion guardado (objeto JSON em minions_salvos)
# entrada: $let[chave;nome_em_minusculas_com_underscore] e $let[dono;id]. Saída de load: $let[sv_ok;true|false]
lib("mnLdV", "mn_load_salvo", """
$createObject[$getuservar[minions_salvos;$get[dono]]]
$if[$objectKeyExists[$get[chave]]!=true]
$let[sv_ok;false]
$else
$let[sv_ok;true]
""" + "\n".join(f"$let[{k};{clean('$getObjectProperty[$get[chave];' + c + ']')}]" for c, k, _ in FIELDS) + """
$if[$isNumber[$get[f_hpmax]]!=true]
$let[f_hpmax;$get[f_hp]]
$endif
$if[$isNumber[$get[f_chmax]]!=true]
$let[f_chmax;$get[f_ch]]
$endif
$if[$isNumber[$get[f_roll]]!=true]
$let[f_roll;10]
$endif
$if[$isNumber[$get[f_dano]]!=true]
$let[f_dano;1]
$endif
$endif
""")
lib("mnSvV", "mn_save_salvo", """
$createObject[$getuservar[minions_salvos;$get[dono]]]
""" + "\n".join(f"$objectSet[$get[chave];{c};$get[{k}]]" for c, k, _ in FIELDS) + """
$setuservar[minions_salvos;$getObject;$get[dono]]
""")

# ---------------------------------------------------------------- raças
def _norm_chain(src):
    e = f"$toLowerCase[{src}]"
    for ch in (" ", "-", "/", "_", "ã", "ç"):
        e = f"$replaceText[{e};{ch};{'a' if ch == 'ã' else ('c' if ch == 'ç' else '')}]"
    return e
# entrada: $let[f_race;texto]. Saída: r_ok, r_label, r_emoji, m_hp, m_ch, m_def, i_def, i_ch, r_dano, r_roll
lines = [f"$let[rk;{_norm_chain('$get[f_race]')}]", "$let[r_ok;false]", "$let[r_label;]", "$let[r_emoji;]",
         "$let[m_hp;1]", "$let[m_ch;1]", "$let[m_def;1]", "$let[i_def;0]", "$let[i_ch;0]", "$let[r_dano;1]", "$let[r_roll;10]"]
cond0 = "||".join(f"$get[rk]=={k}" for k in NO_RACE + [""])
lines += [f"$if[{cond0}]", "$let[r_ok;true]", "$endif"]
for keys, label, emo, hp, ch, df, idf, ich, dn, rl in RACAS:
    cond = "||".join(f"$get[rk]=={k}" for k in keys)
    lines += [f"$if[{cond}]", "$let[r_ok;true]", f"$let[r_label;{label}]", f"$let[r_emoji;{emo}]", f"$let[m_hp;{hp}]",
              f"$let[m_ch;{ch}]", f"$let[m_def;{df}]", f"$let[i_def;{idf}]", f"$let[i_ch;{ich}]",
              f"$let[r_dano;{round(1 + dn, 2)}]", f"$let[r_roll;{rl}]", "$endif"]
# raça antiga/desconhecida já gravada num minion: só mostra o texto e não aplica bônus (não derruba nada)
lib("mnRac", "mn_raca", "\n".join(lines))

RACA_LISTA = ", ".join(r[1] for r in RACAS)

# ---------------------------------------------------------------- recalcular (hp / ch / def / all) a partir das bases + raça
# entrada: $let[rc;hp|ch|def|all] e os f_* carregados
lib("mnRec", "mn_recalc", """
$includeLibrary[mn_raca]
$if[$isNumber[$get[f_hpb]]!=true]
$let[f_hpb;0]
$endif
$if[$isNumber[$get[f_chb]]!=true]
$let[f_chb;0]
$endif
$if[$isNumber[$get[f_defb]]!=true]
$let[f_defb;0]
$endif
$if[$get[rc]==hp||$get[rc]==all]
$let[f_hpmax;$round[$math[$get[f_hpb]*$get[m_hp]]]]
$let[f_hp;$get[f_hpmax]]
$endif
$if[$get[rc]==ch||$get[rc]==all]
$let[f_chmax;$round[$math[($get[f_chb]+$get[i_ch])*$get[m_ch]]]]
$let[f_ch;$get[f_chmax]]
$endif
$if[$get[rc]==def||$get[rc]==all]
$let[f_def;$round[$math[($get[f_defb]+$get[i_def])*$get[m_def]]]]
$endif
""")

# ---------------------------------------------------------------- aplicar um campo (usado por !setminion e !minionsalvo)
# entrada: $let[c;campo em minúsculas] $let[v;valor] $let[eh_slot;true|false]. Saída: ap_erro ("" = ok) e ap_msg
CAMPOS = [(("nome", "name"), "nome"), (("hp", "vida"), "hp"), (("chakra", "ch"), "chakra"), (("defesa", "def"), "defesa"),
          (("raca", "raça", "race"), "raca"), (("roll", "dado"), "roll"), (("hab1", "h1", "habilidade1"), "hab1"),
          (("hab2", "h2", "habilidade2"), "hab2"), (("hab3", "h3", "habilidade3"), "hab3"), (("cor", "color"), "cor"),
          (("imagem", "image", "img"), "imagem"), (("nodef",), "nodef"), (("dano", "danoextra"), "dano")]
CAMPOS_TXT = "Nome, Hp, Chakra, Defesa, Raca, Roll, Hab1, Hab2, Hab3, Cor, Imagem, NoDef, Dano"
def when(names): return "(" + "||".join(f"$get[c]=={n}" for n in names) + ")"

ap = ["$let[ap_erro;]", "$let[ap_msg;]", "$let[ap_ok;false]"]
ap += [f"$if[{when(CAMPOS[0][0])}&&$get[eh_slot]==true]", "$let[ap_ok;true]",
       "$if[$get[v]==]", "$let[ap_erro;Informe o nome. Ex.: `!setminion 1 nome Kiba`]", "$else", "$let[f_nome;$get[v]]",
       "$let[ap_msg;[👥] Nome do minion: `$get[v]`]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[0][0])}&&$get[eh_slot]!=true]", "$let[ap_ok;true]",
       "$let[ap_erro;Minion guardado não muda de nome: use `!minionsalvo criar <novo>` e apague o antigo.]", "$endif"]
for (names, canon), (stat, base, rcv, emo, label) in zip(
        [CAMPOS[1], CAMPOS[2], CAMPOS[3]],
        [("hp", "f_hpb", "hp", "[❤️]", "HP"), ("ch", "f_chb", "ch", "[🌀]", "Chakra"), ("def", "f_defb", "def", "[🛡️]", "Defesa")]):
    ap += [f"$if[{when(names)}]", "$let[ap_ok;true]",
           "$if[$isNumber[$get[v]]!=true||$get[v]<0]", f"$let[ap_erro;Informe um número (0 ou mais). Ex.: `{label.lower()} 5000`]", "$else",
           f"$let[{base};$get[v]]", f"$let[rc;{rcv}]", "$includeLibrary[mn_recalc]",
           f"$let[ap_msg;{emo} {label} definido (com bônus de raça, se houver): `$numberSeparator[$get[f_{ 'hpmax' if rcv=='hp' else ('chmax' if rcv=='ch' else 'def') }];.]`]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[4][0])}]", "$let[ap_ok;true]", "$let[f_race;$get[v]]", "$includeLibrary[mn_raca]",
       "$if[$get[r_ok]!=true]", f"$let[ap_erro;Raça desconhecida. Disponíveis: {RACA_LISTA} (ou `nenhuma`).]", "$else",
       "$let[f_race;$get[r_label]]", "$let[f_roll;$get[r_roll]]", "$let[f_dano;$get[r_dano]]", "$let[rc;all]", "$includeLibrary[mn_recalc]",
       "$let[ap_msg;[👤] Raça definida: $get[r_emoji] `$get[r_label]` — HP, Chakra, Defesa, Roll e Dano Extra recalculados.]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[5][0])}]", "$let[ap_ok;true]", "$let[rv;$replaceText[$toLowerCase[$get[v]];d;]]",
       "$if[$isNumber[$get[rv]]!=true||$get[rv]<2||$get[rv]>1000]", "$let[ap_erro;Roll inválido. Ex.: `roll d13` ou `roll 13`.]", "$else",
       "$let[f_roll;$round[$get[rv]]]", "$let[ap_msg;[🎲] Roll: `d$get[f_roll]`]", "$endif", "$endif"]
for k, nm in ((1, "Primeira"), (2, "Segunda"), (3, "Terceira")):
    ap += [f"$if[{when(CAMPOS[5 + k][0])}]", "$let[ap_ok;true]", f"$let[f_h{k};$get[v]]", f"$let[ap_msg;$get[emj_h{k}] Habilidade {k} atualizada.]", "$endif"]
ap += [f"$if[{when(CAMPOS[9][0])}]", "$let[ap_ok;true]", "$let[cv;$regexMatch[$get[v];^#?[0-9a-fA-F]{6}$;;0]]",
       "$if[$toLowerCase[$get[v]]==padrao]", "$let[f_cor;]", "$let[ap_msg;🎨 Cor voltou ao padrão.]",
       "$elseIf[$get[cv]!=]", "$let[f_cor;#$replaceText[$get[cv];#;]]", "$let[ap_msg;🎨 Cor: `$get[f_cor]`]",
       "$else", "$let[ap_erro;Cor inválida. Use hexadecimal (`#fcd303`) ou `padrao`.]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[10][0])}]", "$let[ap_ok;true]",
       "$let[uv;$regexMatch[$get[v];(https?://[^\\s]+);;1]]",
       "$if[$get[uv]==]", "$let[ap_erro;Informe o link da imagem. Ex.: `!setminion 1 imagem https://...`]",
       "$else", "$let[f_img;$get[uv]]", "$let[ap_msg;🖼️ Imagem do minion atualizada.]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[11][0])}]", "$let[ap_ok;true]", "$let[nv;$toLowerCase[$replaceText[$get[v];%;]]]",
       "$if[$get[nv]==off||$get[nv]==nenhum||$get[nv]==0]", "$let[f_nodef;off]", "$let[ap_msg;[⚔️] NoDef desativado.]",
       "$elseIf[$get[nv]==||$get[nv]==on]", "$let[f_nodef;on]", "$let[ap_msg;[⚔️] NoDef: ignora `100%` da defesa do alvo.]",
       "$elseIf[$isNumber[$get[nv]]==true&&$get[nv]>0&&$get[nv]<=100]", "$let[f_nodef;$get[nv]]", "$let[ap_msg;[⚔️] NoDef: ignora `$get[nv]%` da defesa do alvo.]",
       "$else", "$let[ap_erro;NoDef: use um número de 1 a 100, `on` (100%) ou `off`.]", "$endif", "$endif"]
ap += [f"$if[{when(CAMPOS[12][0])}]", "$let[ap_ok;true]",
       "$if[$isNumber[$get[v]]!=true||$get[v]<=0]", "$let[ap_erro;Dano Extra é um multiplicador maior que 0. Ex.: `dano 1.15`.]", "$else",
       "$let[f_dano;$get[v]]", "$let[ap_msg;[👊] Dano Extra: `x$get[f_dano]`]", "$endif", "$endif"]
ap += ["$if[$get[ap_ok]!=true]", f"$let[ap_erro;Campo desconhecido. Use: {CAMPOS_TXT}.]", "$endif"]
lib("mnApl", "mn_aplicar", "\n".join(ap))

# ---------------------------------------------------------------- cartão do minion (view)
# entrada: f_* carregados + $let[pag], $let[total], $let[rodape]. Saída: v_titulo, v_desc, v_cor, v_img
def safe(k): return f"$replaceText[$replaceText[$get[{k}];{{;(];}};)]"
view = ["$includeLibrary[mn_config]", "$includeLibrary[mn_raca]"]
for k in ("f_nome", "f_race", "f_h1", "f_h2", "f_h3"):
    view.append(f"$let[s_{k};{safe(k)}]")
view += ["$let[nm;$get[s_f_nome]]", "$if[$get[nm]==]", "$let[nm;_(sem nome)_]", "$endif",
         "$let[rc_txt;$get[s_f_race]]", "$if[$get[rc_txt]==]", "$let[rc_txt;—]", "$endif",
         "$let[rc_emo;]"]
for keys, label, emo, *_ in RACAS:
    if emo:
        view += [f"$if[$get[s_f_race]=={label}]", f"$let[rc_emo;{emo} ]", "$endif"]
for k in (1, 2, 3):
    view += [f"$let[hb{k};$get[s_f_h{k}]]", f"$if[$get[hb{k}]==]", f"$let[hb{k};—]", "$endif"]
view += ["$let[nd_txt;]",
         "$if[$get[f_nodef]==on]", "$let[nd_txt;\n> [⚔️] **NoDef:** `100%`]", "$endif",
         "$if[$isNumber[$get[f_nodef]]==true&&$get[f_nodef]>0]", "$let[nd_txt;\n> [⚔️] **NoDef:** `$get[f_nodef]%`]", "$endif",
         "$let[v_titulo;🐾 $get[nm]]",
         "$let[v_cor;$get[f_cor]]", "$if[$get[v_cor]==]", "$let[v_cor;$get[cor_padrao]]", "$endif",
         "$let[v_img;$get[f_img]]",
         "$let[v_desc;**👤 $get[nm]**\n"
         "> [❤️] **HP:** `$numberSeparator[$get[f_hp];.] / $numberSeparator[$get[f_hpmax];.]`\n"
         "> [🌀] **Chakra:** `$numberSeparator[$get[f_ch];.] / $numberSeparator[$get[f_chmax];.]`\n"
         "> [🛡️] **Defesa:** `$numberSeparator[$get[f_def];.]`\n"
         "> [👤] **Raça:** $get[rc_emo]$get[rc_txt]\n"
         "> [🎲] **Roll:** `d$get[f_roll]`\n"
         "> [👊] **Dano Extra:** `x$get[f_dano]`$get[nd_txt]\n\n"
         "-----------\n\n"
         "($get[emj_h1]) **Primeira Habilidade**\n- $get[hb1]\n\n"
         "($get[emj_h2]) **Segunda Habilidade**\n- $get[hb2]\n\n"
         "($get[emj_h3]) **Terceira Habilidade**\n- $get[hb3]]"]
lib("mnVie", "mn_view", "\n".join(view))

# ---------------------------------------------------------------- lista dos minions ativos de $get[dono]
lst = ["$let[total;0]"]
for n in range(1, SLOTS + 1):
    lst += [f"$let[nm{n};{clean(f'$getuservar[minion{n};$get[dono]]')}]", f"$if[$get[nm{n}]!=]", "$let[total;$sum[$get[total];1]]",
            f"$let[ativo$get[total];{n}]", f"$let[ativonome$get[total];$toLowerCase[$get[nm{n}]]]", "$endif"]
lib("mnLst", "mn_lista", "\n".join(lst))

# ---------------------------------------------------------------- busca por nome (ou número do slot) entre os ativos
# entrada: $let[q;texto]. Saída: $let[pag;posição na lista] (0 = não achou)
bus = ["$let[ql;$toLowerCase[$get[q]]]", "$let[pag;0]"]
for k in range(1, SLOTS + 1):
    bus += [f"$if[$get[pag]==0&&{k}<=$get[total]&&($get[ativonome{k}]==$get[ql]||$get[ativo{k}]==$get[ql])]", f"$let[pag;{k}]", "$endif"]
for k in range(1, SLOTS + 1):
    bus += [f"$if[$get[pag]==0&&{k}<=$get[total]&&$checkContains[$get[ativonome{k}];$get[ql]]==true]", f"$let[pag;{k}]", "$endif"]
lib("mnBus", "mn_busca", "\n".join(bus))

# ---------------------------------------------------------------- renderiza a página $get[pag] (usa ativo{pag})
rend = ["$let[slot;$get[ativo$get[pag]]]", "$includeLibrary[mn_load_slot]", "$includeLibrary[mn_view]",
        "$let[rodape;Minion $get[pag]/$get[total] · Slot $get[slot]]"]
lib("mnRen", "mn_render", "\n".join(rend))

# ---------------------------------------------------------------- alvo (jogador ou minion) para add/sub/set/nodef
# Saída: alvo, tipo (player|minion), slot, val
lib("mnAlv", "mn_alvo", """
$let[alvo;$authorID]
$let[i;1]
$if[$isUserMention[$message[1]]==true]
$let[alvo;$mentioned[1]]
$let[i;2]
$endif
$let[w;$toLowerCase[$message[$get[i]]]]
$if[$get[w]==minion||$get[w]==m]
$let[tipo;minion]
$let[slot;$message[$sum[$get[i];1]]]
$let[val;$message[$sum[$get[i];2]]]
$let[val_ref;$message[$sum[$get[i];3]]]
$else
$let[tipo;player]
$let[slot;]
$let[val;$message[$get[i]]]
$let[val_ref;$message[$sum[$get[i];1]]]
$endif
""")

# ---------------------------------------------------------------- cálculo fixo/porcentagem
# entrada: c_op (add|sub|set), c_val, c_reftok (palavra depois do valor), c_atual, c_max, c_pctok. Saída: c_novo, c_q, c_erro
# Porcentagem: do ATUAL (`atual`) ou do MÁXIMO (`max`); em add/sub a palavra é obrigatória, no set o padrão é o máximo.
lib("mnCal", "mn_calc", "\n".join(ref_de("$get[c_reftok]", "c_ref")) + f"""
$let[c_erro;]
$let[c_pct;$checkContains[$get[c_val];%]]
$let[c_v;$replaceText[$replaceText[$replaceText[$get[c_val];%;];,;.]; ;]]
$if[$isNumber[$get[c_atual]]!=true]
$let[c_atual;0]
$endif
$let[c_base;$get[c_max]]
$if[$get[c_ref]==atual]
$let[c_base;$get[c_atual]]
$endif
$if[$isNumber[$get[c_v]]!=true]
$let[c_erro;Valor inválido. Use um número (`500`) ou porcentagem (`20% atual`, `20% max`).]
$elseIf[$get[c_pct]==true&&$get[c_pctok]!=true]
$let[c_erro;Este atributo só aceita valor fixo (sem `%`).]
$elseIf[$get[c_pct]==true&&$get[c_ref]==&&$get[c_op]!=set]
$let[c_erro;{ERRO_REF}]
$elseIf[$get[c_pct]==true&&($isNumber[$get[c_base]]!=true||$get[c_base]<=0)]
$let[c_erro;Sem valor de referência para calcular a porcentagem.]
$else
$if[$get[c_pct]==true]
$let[c_q;$math[$get[c_base]*$get[c_v]/100]]
$else
$let[c_q;$get[c_v]]
$endif
$let[c_novo;$get[c_q]]
$if[$get[c_op]==add]
$let[c_novo;$math[$get[c_atual]+$get[c_q]]]
$endif
$if[$get[c_op]==sub]
$let[c_novo;$math[$get[c_atual]-$get[c_q]]]
$endif
$let[c_novo;$round[$get[c_novo]]]
$if[$get[c_novo]<0]
$let[c_novo;0]
$endif
$endif
""")

# ---------------------------------------------------------------- add/sub/set de hp/chakra/defesa (jogador ou minion)
ATTR = {"hp": ("[❤️]", "HP", "HP", "HPmaximo", "hpmáximo", "minionhp{n}", "minionhpmax{n}", True),
        "chakra": ("[🌀]", "Chakra", "Chakra", "CHmaximo", "chakramáximo", "minion_ch{n}", "minion_chmax{n}", True),
        "def": ("[🛡️]", "Defesa", "defesa", "", "", "minion_def{n}", "", False)}
at = ["$includeLibrary[mn_alvo]", "$let[c_op;$get[a_op]]", "$let[c_val;$get[val]]", "$let[c_reftok;$get[val_ref]]", "$let[a_ok;true]", "$let[a_nome;]"]
at += ["$if[$get[val]==]", "$let[a_ok;false]",
       "$let[a_err;Uso: `!$get[a_op]$get[a_cmd] [@jogador] <valor | % atual | % max>` ou `... minion <slot> <valor | % atual | % max>`. Ex.: `500`, `20% atual`, `20% max`.]", "$endif"]
at += ["$if[$get[a_ok]==true&&$get[tipo]==minion&&($isNumber[$get[slot]]!=true||$get[slot]<1||$get[slot]>6)]", "$let[a_ok;false]",
       "$let[a_err;Slot inválido. Use um número de 1 a 6.]", "$endif"]
for a, (emo, label, pvar, pmax, pmax2, mvar, mmax, pctok) in ATTR.items():
    at += [f"$if[$get[a_ok]==true&&$get[a_attr]=={a}]", f"$let[c_pctok;{'true' if pctok else 'false'}]", f"$let[a_emo;{emo}]", f"$let[a_lab;{label}]",
           "$if[$get[tipo]==minion]",
           f"$let[c_atual;{clean('$getuservar[' + mvar.replace('{n}', '$get[slot]') + ';$get[alvo]]')}]"]
    if mmax:
        at += [f"$let[c_max;{clean('$getuservar[' + mmax.replace('{n}', '$get[slot]') + ';$get[alvo]]')}]",
               "$if[$isNumber[$get[c_max]]!=true]", "$let[c_max;$get[c_atual]]", "$endif"]
    else:
        at += ["$let[c_max;]"]
    at += [f"$let[a_nome;{clean('$getuservar[minion$get[slot];$get[alvo]]')}]",
           "$if[$get[a_nome]==]", "$let[a_ok;false]", "$let[a_err;O slot $get[slot] não tem minion. Use `!setminion`.]", "$endif",
           "$else",
           f"$let[c_atual;{clean('$getuservar[' + pvar + ';$get[alvo]]')}]"]
    if pmax:
        at += [f"$let[c_max;{clean('$getuservar[' + pmax + ';$get[alvo]]')}]",
               "$if[$isNumber[$get[c_max]]!=true]", f"$let[c_max;{clean('$getuservar[' + pmax2 + ';$get[alvo]]')}]", "$endif"]
    else:
        at += ["$let[c_max;]"]
    at += ["$endif", "$endif"]
at += ["$let[a_info;]",
       "$if[$get[a_ok]==true&&$get[a_attr]==hp&&$get[a_op]==sub&&$get[tipo]==minion]",
       "$let[sd_t1;$message[$sum[$get[i];2]]]", "$let[sd_t2;$message[$sum[$get[i];3]]]", "$let[sd_t3;$message[$sum[$get[i];4]]]",
       "$let[sd_t4;$message[$sum[$get[i];5]]]", "$let[sd_max;$get[c_max]]", "$let[sd_atual;$get[c_atual]]", f"$let[sd_def;{clean('$getuservar[minion_def$get[slot];$get[alvo]]')}]",
       "$includeLibrary[mn_semdef]",
       "$if[$get[sd_err]!=]", "$let[a_ok;false]", "$let[a_err;$get[sd_err]]", "$else",
       "$let[dmg;$get[sd_dano]]",
       "$if[$get[sd_flag]!=true]", "$let[dmg;$math[$get[sd_dano]-$get[sd_defef]]]", "$endif",
       "$if[$get[sd_pct]>0]", "$let[a_info;\n> [⚔️] Ignorou `$get[sd_pct]%` da defesa (`$get[sd_def]` → `$get[sd_defef]`)]", "$endif",
       "$if[$get[dmg]<=0]", "$let[a_ok;false]", "$let[a_err;🛡️ O minion resiste ao dano (dano `$get[sd_dano]` · defesa `$get[sd_defef]`).]", "$else",
       "$let[c_val;$get[dmg]]", "$endif", "$endif", "$endif",
       "$if[$get[a_ok]==true]", "$includeLibrary[mn_calc]", "$if[$get[c_erro]!=]", "$let[a_ok;false]", "$let[a_err;$get[c_erro]]", "$endif", "$endif"]
for a, (emo, label, pvar, pmax, pmax2, mvar, mmax, pctok) in ATTR.items():
    at += [f"$if[$get[a_ok]==true&&$get[a_attr]=={a}]", "$if[$get[tipo]==minion]",
           f"$setuservar[{mvar.replace('{n}', '$get[slot]')};$get[c_novo];$get[alvo]]", "$else",
           f"$setuservar[{pvar};$get[c_novo];$get[alvo]]", "$endif", "$endif"]
at += ["$if[$get[a_ok]!=true]", "$title[❌ Não foi possível]", "$color[#ED4245]", "$description[$get[a_err]]", "$else",
       "$let[verbo;definido]", "$if[$get[c_op]==add]", "$let[verbo;aumentado]", "$endif", "$if[$get[c_op]==sub]", "$let[verbo;reduzido]", "$endif",
       "$if[$get[tipo]==minion]", "$let[quem;🐾 Minion $get[slot] — $get[a_nome]]", "$else", "$let[quem;👤 $username[$get[alvo]]]", "$endif",
       "$let[maxtxt;]", "$if[$isNumber[$get[c_max]]==true&&$get[c_max]>0]", "$let[maxtxt; / `$numberSeparator[$get[c_max];.]`]", "$endif",
       "$title[$get[a_lab] $get[verbo]]", "$color[#fcd303]",
       "$description[$get[quem]\n> $get[a_emo] **$get[a_lab]:** `$numberSeparator[$get[c_atual];.]` → `$numberSeparator[$get[c_novo];.]`$get[maxtxt]$get[a_info]]", "$endif"]
lib("mnAtr", "mn_attr", "\n".join(at))

# add/sub de defesa não existiam no CC: ficam novos (jogador e minion). Os de HP/Chakra e o !setdef são os ANTIGOS, remendados (ver PATCH abaixo).
item("mnAdD", "!adddef|!adddefesa", "$let[a_attr;def]\n$let[a_op;add]\n$let[a_cmd;def]\n$includeLibrary[mn_attr]", filename="Add Defesa (player/minion)")
item("mnSuD", "!subdef|!subdefesa", "$let[a_attr;def]\n$let[a_op;sub]\n$let[a_cmd;def]\n$includeLibrary[mn_attr]", filename="Sub Defesa (player/minion)")


# ---------------------------------------------------------------- comandos ANTIGOS do jogador + % (e ramo de minion)
lib("mnEhM", "mn_ehminion", """
$let[eh_minion;false]
$let[w1;$toLowerCase[$message[1]]]
$let[w2;$toLowerCase[$message[2]]]
$if[$get[w1]==minion||$get[w1]==m]
$let[eh_minion;true]
$endif
$if[$isUserMention[$message[1]]==true&&($get[w2]==minion||$get[w2]==m)]
$let[eh_minion;true]
$endif
""")

# entrada: $let[pp_attr;hp|chakra]. Saída: pp_max (máximo; vazio se não há)
# Saída também: pp_var (variável do valor atual: HP | Chakra)
lib("mnMax", "mn_max", """
$let[pp_max;]
$let[pp_var;]
$if[$get[pp_attr]==hp]
$let[pp_var;HP]
$let[pp_max;$replaceText[$getuservar[HPmaximo];undefined;]]
$if[$isNumber[$get[pp_max]]!=true]
$let[pp_max;$replaceText[$getuservar[hpmáximo];undefined;]]
$endif
$endif
$if[$get[pp_attr]==chakra]
$let[pp_var;Chakra]
$let[pp_max;$replaceText[$getuservar[CHmaximo];undefined;]]
$if[$isNumber[$get[pp_max]]!=true]
$let[pp_max;$replaceText[$getuservar[chakramáximo];undefined;]]
$endif
$endif
""")

# Dano com defesa e "semdefesa [%]". Entrada: sd_t1..sd_t4 (argumentos), sd_max (HP máximo), sd_atual (HP atual), sd_def (defesa do alvo).
# Formas: <dano> | <dano> semdefesa [%] | semdefesa <dano> | semdefesa <%> <dano>  (dano = número ou `N% atual|max`; % de defesa ignorada: sem valor = 100)
# A palavra `atual`/`max` pode vir em qualquer posição: sai da lista (os tokens seguintes andam uma casa) antes do resto.
# Saída: sd_err ("" = ok), sd_dano, sd_flag (true = ignora TODA a defesa), sd_defef (defesa efetiva), sd_pct, sd_ref
SD_REF = ["$let[sd_ref;]"]
for _k in range(1, 5):
    SD_REF += [f"$if[$get[sd_ref]==]", *ref_de(f"$get[sd_t{_k}]", "sd_rk"), "$if[$get[sd_rk]!=]", "$let[sd_ref;$get[sd_rk]]",
               *(f"$let[sd_t{_j};$get[sd_t{_j + 1}]]" for _j in range(_k, 4)), "$let[sd_t4;]", "$endif", "$endif"]
lib("mnSdf", "mn_semdef", "\n".join(SD_REF) + f"""
$let[sd_err;]
$let[x1;$toLowerCase[$get[sd_t1]]]
$let[x2;$toLowerCase[$get[sd_t2]]]
$let[nd;false]
$let[dtok;$get[sd_t1]]
$let[ptok;]
$if[$get[x2]==semdefesa]
$let[nd;true]
$let[ptok;$get[sd_t3]]
$elseIf[$get[x1]==semdefesa]
$let[nd;true]
$if[$get[sd_t3]!=]
$let[ptok;$get[sd_t2]]
$let[dtok;$get[sd_t3]]
$else
$let[dtok;$get[sd_t2]]
$endif
$endif
$let[sd_pct;0]
$if[$get[nd]==true]
$let[sd_pct;100]
$if[$get[ptok]!=]
$let[ptk;$replaceText[$replaceText[$get[ptok];%;];,;.]]
$if[$isNumber[$get[ptk]]!=true||$get[ptk]<0||$get[ptk]>100]
$let[sd_err;Porcentagem de defesa ignorada inválida (0 a 100). Ex.: `semdefesa 50%`.]
$else
$let[sd_pct;$get[ptk]]
$endif
$endif
$endif
$let[sd_dano;]
$if[$get[sd_err]==]
$if[$get[dtok]==]
$let[sd_err;Informe o dano (valor ou %). Ex.: `!subhp 500`, `!subhp 10% atual semdefesa 50%`.]
$elseIf[$checkContains[$get[dtok];%]==true]
$let[dn;$replaceText[$replaceText[$get[dtok];%;];,;.]]
$let[sd_base;$get[sd_max]]
$if[$get[sd_ref]==atual]
$let[sd_base;$get[sd_atual]]
$endif
$if[$isNumber[$get[dn]]!=true]
$let[sd_err;Dano inválido. Ex.: `500`, `10% atual` ou `10% max`.]
$elseIf[$get[sd_ref]==]
$let[sd_err;{ERRO_REF}]
$elseIf[$isNumber[$get[sd_base]]!=true||$get[sd_base]<=0]
$let[sd_err;Sem HP de referência para calcular a porcentagem. Use `!rs` ou informe um valor fixo.]
$else
$let[sd_dano;$round[$math[$get[sd_base]*$get[dn]/100]]]
$endif
$elseIf[$isNumber[$get[dtok]]!=true]
$let[sd_err;Dano inválido. Ex.: `500`, `10% atual` ou `10% max`.]
$else
$let[sd_dano;$get[dtok]]
$endif
$endif
$if[$isNumber[$get[sd_def]]!=true]
$let[sd_def;0]
$endif
$let[sd_flag;false]
$let[sd_defef;$get[sd_def]]
$if[$get[nd]==true&&$get[sd_pct]>=100]
$let[sd_flag;true]
$endif
$if[$get[nd]==true&&$get[sd_pct]<100]
$let[sd_defef;$round[$math[$get[sd_def]*(100-$get[sd_pct])/100]]]
$endif
""")

# entrada: $let[pp_attr;hp|chakra|def] e $let[pp_op;add|sub|set]. Saída: pv1 = 1º argumento, com "N%" trocado pelo número já calculado
# (N% do atual com `atual`, do máximo com `max`; em add/sub a palavra é obrigatória, no set o padrão é o máximo). pv2 = 2º argumento.
lib("mnPct", "mn_pct", "\n".join(["$let[pv1;$message[1]]", "$let[pv2;$message[2]]", "$includeLibrary[mn_max]", *ref_de("$message[2]", "pp_ref")]) + f"""
$if[$checkContains[$message[1];%]==true]
$onlyIf[$get[pp_attr]!=def;Defesa só aceita valor fixo (sem `%`).]
$onlyIf[$get[pp_ref]!=||$get[pp_op]==set;{ERRO_REF}]
$let[pp_base;$get[pp_max]]
$if[$get[pp_ref]==atual]
$let[pp_base;$replaceText[$getuservar[$get[pp_var]];undefined;]]
$endif
$onlyIf[$isNumber[$get[pp_base]]==true&&$get[pp_base]>0;Sem valor de referência para calcular a porcentagem. Use `!rs` ou informe um valor fixo.]
$let[pn;$replaceText[$replaceText[$message[1];%;];,;.]]
$onlyIf[$isNumber[$get[pn]]==true;Porcentagem inválida. Ex.: `20% atual` ou `20% max`.]
$let[pv1;$round[$math[$get[pp_base]*$get[pn]/100]]]
$endif
""")

PATCH = {  # token do comando antigo -> (atributo, operação, nome curto p/ o ramo de minion)
    "oVQpa": ("hp", "add", "hp"), "02ino": ("hp", "sub", "hp"), "MdH2u": ("hp", "set", "hp"),
    "gOvKm": ("chakra", "add", "chakra"), "EJbx9": ("chakra", "sub", "chakra"), "uBF1Q": ("chakra", "set", "chakra"),
    "ivGVy": ("def", "set", "def"),
}
def patch_old(zip_path):
    import zipfile
    z, out = zipfile.ZipFile(zip_path), []
    for n in z.namelist():
        if not n.lower().endswith(".json"):
            continue
        d = json.loads(z.read(n).decode("utf-8-sig"))
        for it in (d if isinstance(d, list) else [d]):
            if it.get("token") not in PATCH:
                continue
            attr, op, cmd = PATCH[it["token"]]
            old = it["code"]
            new = re.sub(r"\$message\[1\]", "$get[pv1]", old, flags=re.I)
            new = re.sub(r"\$message\[2\]", "$get[pv2]", new, flags=re.I)
            new = re.sub(r"\$message(?![\w\[])", "$get[pv1]", new, flags=re.I)
            it = dict(it)
            if it["token"] == "02ino":      # !subhp: dano com defesa, `semdefesa [%]` (defesa ignorada) e % do HP máximo
                new = re.sub(r"\$message\[1\]\s*!=\s*semdefesa", "$get[sd]!=true", old, flags=re.I)
                new = re.sub(r"\$message\[[12]\]\s*==\s*semdefesa", "$get[sd]==true", new, flags=re.I)
                new = re.sub(r"\$message\[[12]\]", "$get[dano]", new, flags=re.I)
                new = re.sub(r"\$message(?![\w\[])", "$get[dano]", new, flags=re.I)
                new = re.sub(r"\$getuservar\[defesa\]", "$get[def_ef]", new, flags=re.I)
                it["code"] = ("$includeLibrary[mn_ehminion]\n$if[$get[eh_minion]==true]\n"
                              "$let[a_attr;hp]\n$let[a_op;sub]\n$let[a_cmd;hp]\n$includeLibrary[mn_attr]\n$else\n"
                              "$let[pp_attr;hp]\n$includeLibrary[mn_max]\n"
                              "$let[sd_t1;$message[1]]\n$let[sd_t2;$message[2]]\n$let[sd_t3;$message[3]]\n$let[sd_t4;$message[4]]\n"
                              "$let[sd_max;$get[pp_max]]\n$let[sd_atual;$replaceText[$getuservar[HP];undefined;]]\n"
                              "$let[sd_def;$replaceText[$getuservar[defesa];undefined;]]\n$includeLibrary[mn_semdef]\n"
                              "$onlyIf[$get[sd_err]==;❌ $get[sd_err]]\n"
                              "$let[dano;$get[sd_dano]]\n$let[sd;$get[sd_flag]]\n$let[def_ef;$get[sd_defef]]\n" + new + "\n$endif\n")
                out.append(it)
                continue
            it["code"] = ("$includeLibrary[mn_ehminion]\n$if[$get[eh_minion]==true]\n"
                          f"$let[a_attr;{attr}]\n$let[a_op;{op}]\n$let[a_cmd;{cmd}]\n$includeLibrary[mn_attr]\n$else\n"
                          f"$let[pp_attr;{attr}]\n$let[pp_op;{op}]\n$includeLibrary[mn_pct]\n" + new + "\n$endif\n")
            out.append(it)
    assert len(out) == len(PATCH), f"achei {len(out)} de {len(PATCH)} comandos antigos"
    return out


# Limpeza: a 1ª versão gerou os tokens mnA01..mnA09 (!addhp, !subhp ...). Reimportar o mesmo token os substitui por um comando
# sem efeito, para não rodarem em dobro com os comandos antigos remendados. (Depois pode apagar: !importar remover mnA01 ...)
LEGADO = []
for _t in ("mnA01", "mnA02", "mnA03", "mnA04", "mnA05", "mnA06", "mnA07", "mnA08", "mnA09"):
    LEGADO.append({"code": "Comando removido (substituído pelo sistema novo).", "filename": f"legado {_t} (removido)", "ttype": "word",
                   "tword": f"!removido-{_t.lower()}", "channeli": "", "rolei": "", "minperms": 5, "cmdPerms": "5", "clone": False,
                   "channelUsed": "0", "status": True, "token": _t, "folder": "Minions"})

# ---------------------------------------------------------------- NoDef
# Comando: !nodef [@jogador] [minion <slot>] [valor|on|off]
item("mnNdf", "!nodef", """
$includeLibrary[mn_alvo]
$let[nv;$toLowerCase[$replaceText[$get[val];%;]]]
$let[ok;true]
$let[novo;]
$if[$get[nv]==off||$get[nv]==nenhum||$get[nv]==0]
$let[novo;off]
$elseIf[$get[nv]==||$get[nv]==on]
$let[novo;on]
$elseIf[$isNumber[$get[nv]]==true&&$get[nv]>0&&$get[nv]<=100]
$let[novo;$get[nv]]
$else
$let[ok;false]
$endif
$if[$get[tipo]==minion&&($isNumber[$get[slot]]!=true||$get[slot]<1||$get[slot]>6)]
$let[ok;false]
$endif
$if[$get[ok]!=true]
$title[❌ NoDef]
$color[#ED4245]
$description[Uso: `!nodef [valor]` (jogador) ou `!nodef minion <slot> [valor]`.\n- Sem valor = ignora **100%** da defesa.\n- `50` = ignora 50%. `off` = desliga.]
$else
$if[$get[tipo]==minion]
$setuservar[minion_nodef$get[slot];$get[novo];$get[alvo]]
$let[quem;🐾 Minion $get[slot]]
$else
$setuservar[nodef;$get[novo];$get[alvo]]
$let[quem;👤 $username[$get[alvo]]]
$endif
$let[pct;$get[novo]]
$if[$get[novo]==on]
$let[pct;100]
$endif
$title[⚔️ NoDef]
$color[#fcd303]
$if[$get[novo]==off]
$description[$get[quem]\n> NoDef **desativado**: ataques respeitam a defesa do alvo.]
$else
$description[$get[quem]\n> [⚔️] Ataques ignoram `$get[pct]%` da defesa do alvo.]
$endif
$endif
""", filename="NoDef", minperms=1)

# Biblioteca para os comandos de ataque: defesa efetiva depois do NoDef.
lib("mnNdL", "nodef", """
// Uso num comando de ataque:
//   $let[nd_atk;$getuservar[nodef]]              // NoDef do atacante (minion: $getuservar[minion_nodef1])
//   $let[nd_def;$getuservar[defesa;$mentioned[1]]] // defesa do alvo
//   $let[nd_ataque;50]                           // (opcional) NoDef só deste golpe: número = %, `on` ou vazio-com-flag = 100%
//   $includeLibrary[nodef]
//   ... use $get[nd_def_efetiva] no cálculo do dano ...
$let[nd_raw;$get[nd_ataque]]
$if[$get[nd_raw]==undefined]
$let[nd_raw;$get[nd_atk]]
$endif
$let[nd_raw;$toLowerCase[$replaceText[$get[nd_raw];%;]]]
$let[nd_pct;0]
$if[$get[nd_raw]==on]
$let[nd_pct;100]
$endif
$if[$isNumber[$get[nd_raw]]==true]
$let[nd_pct;$get[nd_raw]]
$endif
$if[$get[nd_pct]>100]
$let[nd_pct;100]
$endif
$if[$get[nd_pct]<0]
$let[nd_pct;0]
$endif
$if[$isNumber[$get[nd_def]]!=true]
$let[nd_def;0]
$endif
$let[nd_def_efetiva;$round[$math[$get[nd_def]*(100-$get[nd_pct])/100]]]
$if[$get[nd_def_efetiva]<0]
$let[nd_def_efetiva;0]
$endif
""")

# ---------------------------------------------------------------- !minion (view paginada) — token Q30om substitui o antigo
old = json.load(open(OLD))
old = old[0] if isinstance(old, list) else old
m = re.search(r"\$if\[\$message\[1\]==manual\]\n(.*?)\n\$image\[ \]\n\$endif", old["code"], re.S)
manual = m.group(1)
def btns(): return ("{button:Anterior:grey:◀:minionprev-$authorID}{button:Procurar:green:🔍:minionbusca-$authorID}"
                    "{button:Próximo:grey:▶:minionnext-$authorID}")
def curl_card(buttons): return ("{title:$get[v_titulo]}{description:$get[v_desc]}{color:$get[v_cor]}{thumbnail:$get[thumb]}"
                                "{image:$get[v_img]}{footer:$get[rodape]}" + (btns() if buttons else ""))
item("Q30om", "!minion", f"""
$let[titulo;Sistema de Minion's]
$color[#ffffff]
$thumbnail[https://lh3.googleusercontent.com/d/1rlzg50EA2VD_-skajKac8LUikIAlVFLU]

$if[$message[1]==manual]
{manual}
$image[https://lh3.googleusercontent.com/d/1PfOD2LOPR8zi5Sxc16L4tWLLTXEPh_Gj]
$else
$includeLibrary[mn_config]
$let[dono;$authorID]
$let[q;$message[1+]]
$if[$isUserMention[$message[1]]==true]
$let[dono;$mentioned[1]]
$let[q;$message[2+]]
$endif
$if[$toLowerCase[$get[q]]==manual]
$let[q;]
$endif
$includeLibrary[mn_lista]
$onlyIf[$get[total]>0;Nenhum minion ativo. Use `!setminion <slot> nome <nome>` (ou `!trocaminion <slot> <salvo>`).]
$let[pag;1]
$if[$get[q]!=]
$includeLibrary[mn_busca]
$endif
$onlyIf[$get[pag]!=0;Não achei nenhum minion ativo com `$get[q]`.]
$includeLibrary[mn_render]
$let[msg;$sendMessage[{curl_card(True)};yes]]
$setMessageVar[mnpag;$get[pag];$get[msg]]
$setMessageVar[mndono;$get[dono];$get[msg]]
$endif
""", filename="Minions status")

# botões: anterior / procurar / próximo — o dono vem no id (padrão do Status Secundário)
item("mnBtn", "/^minion[a-z]+-\\d+$/", f"""
$let[acao;$regexMatch[$buttonID;^minion([a-z]+)-\\d+$;;1]]
$let[owner;$regexMatch[$buttonID;-(\\d+)$;;1]]
$onlyIf[$authorID==$get[owner];{{content:❌ Só quem usou !minion pode clicar nestes botões.}}{{ephemeral}}]
$includeLibrary[mn_config]
$let[dono;$getmessagevar[mndono;$messageID]]
$if[$get[dono]==undefined||$get[dono]==]
$let[dono;$authorID]
$endif
$includeLibrary[mn_lista]
$onlyIf[$get[total]>0;Esse jogador não tem mais minions ativos.]
$let[pag;$getmessagevar[mnpag;$messageID]]
$if[$isNumber[$get[pag]]!=true||$get[pag]<1||$get[pag]>$get[total]]
$let[pag;1]
$endif
$if[$get[acao]==next]
$let[pag;$sum[$get[pag];1]]
$if[$get[pag]>$get[total]]
$let[pag;1]
$endif
$endif
$if[$get[acao]==prev]
$let[pag;$sub[$get[pag];1]]
$if[$get[pag]<1]
$let[pag;$get[total]]
$endif
$endif
$if[$get[acao]==busca]
$let[q;$awaitMessage[{{desc:🔍 **Digite o nome do minion** (ou o número do slot).}}{{color:#57F287}}{{footer:Você tem 45 segundos.}}{{delete:45s}};$authorID;45s]]
$onlyIf[$get[q]!=undefined&&$get[q]!=;Tempo esgotado: nenhuma busca feita.]
$includeLibrary[mn_busca]
$onlyIf[$get[pag]!=0;{{content:❌ Não achei nenhum minion ativo com `$get[q]`.}}{{ephemeral}}]
$endif
$setMessageVar[mnpag;$get[pag];$messageID]
$includeLibrary[mn_render]
$editMessage[$messageID;{curl_card(False)}]
""", ttype="button", filename="Minions botões")

# ---------------------------------------------------------------- !setminion — token 9cKPD substitui o antigo
item("9cKPD", "!setminion", """
$let[slot;$message[1]]
$let[c;$toLowerCase[$message[2]]]
$let[v;$message[3+]]
$let[dono;$authorID]
$if[$get[slot]==]
$title[Sistema de Minion - Menu]
$color[#fcd303]
$description[
> **Estrutura:**
- `!setminion <slot 1-6> <campo> <valor>`
- `!setminion <slot> salvo <nome>` — copia um minion **guardado** para o slot (o guardado não muda)

> **Campos:** Nome · Hp · Chakra · Defesa · Raca · Roll · Hab1 · Hab2 · Hab3 · Cor · Imagem · NoDef · Dano
- **Hp / Chakra / Defesa / Raca** recalculam os bônus de raça e enchem HP e Chakra.
- **Imagem:** use um link: `!setminion 1 imagem https://...`
- Raças: HP/Chakra/Defesa conforme a raça; **Inuzuka, Izunu e Tenro** têm Roll d13/d13/d12 e Dano Extra.
- Guardados (quantidade ilimitada): `!minionsalvo` · Trocar: `!trocaminion <slot> <nome>`
]
$else
$onlyIf[$isNumber[$get[slot]]==true&&$get[slot]>=1&&$get[slot]<=6;Slot inválido: use de 1 a 6. Veja `!setminion`.]
$includeLibrary[mn_config]
$if[$get[c]==salvo]
$let[chave;$replaceText[$toLowerCase[$get[v]]; ;_]]
$includeLibrary[mn_load_salvo]
$onlyIf[$get[sv_ok]==true;Não existe minion guardado `$get[chave]`. Veja `!minionsalvo`.]
$includeLibrary[mn_save_slot]
$let[ap_msg;📥 Slot $get[slot] agora usa uma **cópia** de `$get[chave]` (o guardado não foi alterado).]
$let[ap_erro;]
$else
$includeLibrary[mn_load_slot]
$let[eh_slot;true]
$includeLibrary[mn_aplicar]
$onlyIf[$get[ap_erro]==;❌ $get[ap_erro]]
$includeLibrary[mn_save_slot]
$endif
$includeLibrary[mn_view]
$title[***MINION $get[slot] ATUALIZADO***]
$color[$get[v_cor]]
$description[$get[ap_msg]\n\n$get[v_desc]]
$if[$get[v_img]!=]
$image[$get[v_img]]
$endif
$endif
""", filename="Minion Set's")

# ---------------------------------------------------------------- !minionsalvo (menu dos minions guardados, sem limite)
item("mnSlv", "!minionsalvo|!minionsalvos|!salvos", """
$let[sub;$toLowerCase[$message[1]]]
$let[dono;$authorID]
$includeLibrary[mn_config]
$let[ok;false]

$if[$get[sub]==||$get[sub]==lista]
$let[ok;true]
$createObject[$getuservar[minions_salvos;$get[dono]]]
$let[chaves;$getObjectKeys[]]
$arrayCreate[$get[chaves];,;ks]
$let[n;$arrayLength[ks]]
$let[pg;$message[2]]
$if[$isNumber[$get[pg]]!=true||$get[pg]<1]
$let[pg;1]
$endif
$let[ini;$sum[$math[($get[pg]-1)*15];1]]
$let[fim;$math[$get[pg]*15]]
$arraySlice[$get[ini];$get[fim];ks]
$let[pagina;$arrayJoin[,;ks]]
$let[linhas;$forEach[k;$get[pagina];,]{$let[ln;$getObjectProperty[$get[k];nome]]$let[lr;$replaceText[$getObjectProperty[$get[k];race];undefined;]]$let[lh;$getObjectProperty[$get[k];hpmax]]$let[lc;$getObjectProperty[$get[k];chmax]]$if[$get[lr]==]$let[lr;sem raça]$endif$if[$get[lh]==]$let[lh;—]$endif$if[$get[lc]==]$let[lc;—]$endif
> **$get[ln]** — $get[lr] · HP `$get[lh]` · Chakra `$get[lc]` · d$getObjectProperty[$get[k];roll]}]
$title[📦 Minions guardados ($get[n])]
$color[#fcd303]
$if[$get[n]==0||$get[chaves]==]
$description[Nenhum minion guardado ainda.\nCrie com `!minionsalvo criar <nome>` ou guarde um ativo com `!minionsalvo guardar <slot>`.]
$else
$description[$get[linhas]\n\n-# Página $get[pg] · `!minionsalvo lista <página>` · `!minionsalvo ver <nome>` · `!trocaminion <slot> <nome>`]
$endif
$endif

$if[$get[sub]==criar]
$let[ok;true]
$let[chave;$replaceText[$toLowerCase[$message[2+]]; ;_]]
$onlyIf[$get[chave]!=;Uso: `!minionsalvo criar <nome>`]
$createObject[$getuservar[minions_salvos;$get[dono]]]
$onlyIf[$objectKeyExists[$get[chave]]!=true;Já existe um minion guardado com esse nome.]
$let[f_nome;$message[2+]]
$let[f_hp;]
$let[f_hpmax;]
$let[f_ch;]
$let[f_chmax;]
$let[f_def;]
$let[f_race;]
$let[f_h1;]
$let[f_h2;]
$let[f_h3;]
$let[f_cor;]
$let[f_img;]
$let[f_roll;10]
$let[f_dano;1]
$let[f_nodef;]
$let[f_hpb;]
$let[f_chb;]
$let[f_defb;]
$includeLibrary[mn_save_salvo]
$title[📦 Minion guardado criado]
$color[#57F287]
$description[`$get[f_nome]` criado. Edite com `!minionsalvo $get[chave] <campo> <valor>` (Hp, Chakra, Defesa, Raca, Roll, Hab1-3, Cor, Imagem, NoDef, Dano).]
$endif

$if[$get[sub]==ver]
$let[ok;true]
$let[chave;$replaceText[$toLowerCase[$message[2+]]; ;_]]
$includeLibrary[mn_load_salvo]
$onlyIf[$get[sv_ok]==true;Não existe minion guardado `$get[chave]`.]
$includeLibrary[mn_view]
$title[📦 $get[v_titulo]]
$color[$get[v_cor]]
$thumbnail[$get[thumb]]
$description[$get[v_desc]]
$if[$get[v_img]!=]
$image[$get[v_img]]
$endif
$footer[Guardado · `!trocaminion <slot> $get[chave]` para usar]
$endif

$if[$get[sub]==apagar]
$let[ok;true]
$let[chave;$replaceText[$toLowerCase[$message[2+]]; ;_]]
$createObject[$getuservar[minions_salvos;$get[dono]]]
$onlyIf[$objectKeyExists[$get[chave]]==true;Não existe minion guardado `$get[chave]`.]
$objectRemove[$get[chave]]
$setuservar[minions_salvos;$getObject;$get[dono]]
$title[🗑️ Minion guardado apagado]
$color[#ED4245]
$description[`$get[chave]` saiu dos guardados. Cópias nos slots ativos continuam.]
$endif

$if[$get[sub]==guardar]
$let[ok;true]
$let[slot;$message[2]]
$onlyIf[$isNumber[$get[slot]]==true&&$get[slot]>=1&&$get[slot]<=6;Uso: `!minionsalvo guardar <slot 1-6>`]
$includeLibrary[mn_load_slot]
$onlyIf[$get[f_nome]!=;O slot $get[slot] está vazio.]
$let[chave;$replaceText[$toLowerCase[$get[f_nome]]; ;_]]
$includeLibrary[mn_save_salvo]
$title[📦 Minion guardado]
$color[#57F287]
$description[Slot $get[slot] salvo como `$get[chave]` (se já existia, foi **atualizado**).]
$endif

$if[$get[ok]!=true]
$let[chave;$replaceText[$get[sub]; ;_]]
$let[c;$toLowerCase[$message[2]]]
$let[v;$message[3+]]
$includeLibrary[mn_load_salvo]
$onlyIf[$get[sv_ok]==true;Não existe minion guardado `$get[chave]`. Use `!minionsalvo criar <nome>` ou veja `!minionsalvo`.]
$let[eh_slot;false]
$includeLibrary[mn_aplicar]
$onlyIf[$get[ap_erro]==;❌ $get[ap_erro]]
$includeLibrary[mn_save_salvo]
$includeLibrary[mn_view]
$title[📦 $get[v_titulo] — atualizado]
$color[$get[v_cor]]
$description[$get[ap_msg]\n\n$get[v_desc]]
$if[$get[v_img]!=]
$image[$get[v_img]]
$endif
$endif
""", filename="Minions guardados")

# ---------------------------------------------------------------- !trocaminion
item("mnTrc", "!trocaminion|!troca", """
$let[slot;$message[1]]
$let[chave;$replaceText[$toLowerCase[$message[2+]]; ;_]]
$let[dono;$authorID]
$onlyIf[$isNumber[$get[slot]]==true&&$get[slot]>=1&&$get[slot]<=6&&$get[chave]!=;Uso: `!trocaminion <slot 1-6> <nome do minion guardado>`]
$includeLibrary[mn_config]
$includeLibrary[mn_load_salvo]
$onlyIf[$get[sv_ok]==true;Não existe minion guardado `$get[chave]`. Veja `!minionsalvo`.]
$let[novo_nome;$get[f_nome]]
$let[arq;nenhum]
$createObject[$getuservar[minions_salvos;$get[dono]]]
$let[chave_novo;$get[chave]]
// guarda o minion que está hoje no slot (se ainda não existir nos guardados; o guardado nunca é sobrescrito)
$includeLibrary[mn_load_slot]
$if[$get[f_nome]!=]
$let[chave;$replaceText[$toLowerCase[$get[f_nome]]; ;_]]
$createObject[$getuservar[minions_salvos;$get[dono]]]
$if[$objectKeyExists[$get[chave]]!=true]
$includeLibrary[mn_save_salvo]
$let[arq;$get[f_nome]]
$endif
$endif
$let[chave;$get[chave_novo]]
$includeLibrary[mn_load_salvo]
$includeLibrary[mn_save_slot]
$includeLibrary[mn_view]
$title[🔄 Troca no slot $get[slot]]
$color[$get[v_cor]]
$if[$get[arq]==nenhum]
$let[aviso;Entrou **$get[novo_nome]**.]
$else
$let[aviso;Entrou **$get[novo_nome]**. O minion anterior (**$get[arq]**) foi para os guardados.]
$endif
$description[$get[aviso]\n\n$get[v_desc]]
$if[$get[v_img]!=]
$image[$get[v_img]]
$endif
""", filename="Troca de Minion")

json.dump(ITEMS, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(LEGADO, open(OUT.replace(".json", "_legado.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
if ZIP:
    json.dump(patch_old(ZIP), open(OUT.replace(".json", "_player.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(ITEMS), "itens ->", OUT)
