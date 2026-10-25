"""Formato curl do CC: {desc:...}{color:...}{footer:texto:icone} -> dict de mensagem."""

EMBED_SIMPLE = {"title": "title", "description": "description", "desc": "description",
                "color": "color", "image": "image", "thumbnail": "thumbnail", "url": "title_url"}


def _split_icon(val):
    k = val.find(":http")
    return (val[:k], val[k + 1:]) if k != -1 else (val, "")


def parse_curl(s):
    spec = {"content": "", "embed": {}, "buttons": [], "edits": [], "delete": None,
            "fields": [], "flags": set(), "unknown": set()}
    content, i, n = [], 0, len(s)
    while i < n:
        if s[i] != "{":
            content.append(s[i])
            i += 1
            continue
        depth, j = 1, i + 1
        while j < n and depth:
            depth += (s[j] == "{") - (s[j] == "}")
            j += 1
        inner, i = s[i + 1:j - 1], j
        key, _, val = inner.partition(":")
        key = key.strip().lower()
        if key in EMBED_SIMPLE:
            spec["embed"][EMBED_SIMPLE[key]] = val.strip()
        elif key == "content":
            content.append(val)
        elif key == "footer":
            text, icon = _split_icon(val.strip())
            spec["embed"]["footer"], spec["embed"]["footer_icon"] = text.strip(), icon
        elif key == "field":
            p = val.split(":")
            spec["fields"].append((p[0], p[1] if len(p) > 1 else "", (p[2] if len(p) > 2 else "no").strip() in ("yes", "true")))
        elif key == "edit":
            ms, _, text = val.partition(":")
            spec["edits"].append((ms.strip(), text))
        elif key == "delete":
            spec["delete"] = val.strip()
        elif key == "button":
            p = (val.split(":") + [""] * 6)[:6]
            spec["buttons"].append({"label": p[0], "style": p[1] or "grey", "emoji": p[2], "id": p[3],
                                    "newline": p[4].strip() == "yes", "disabled": p[5].strip() == "yes"})
        elif key in ("ephemeral", "private", "silent", "pin", "deletecommand", "timestamp"):
            spec["flags"].add(key)
        else:
            spec["unknown"].add(key)
    spec["content"] = "".join(content).strip()
    return spec


def text_to_spec(s):
    """Texto simples ou curl -> spec (usado em $sendMessage, $stop, $onlyIf)."""
    return parse_curl(s) if "{" in s else {"content": s.strip(), "embed": {}, "buttons": [], "edits": [],
                                           "delete": None, "fields": [], "flags": set(), "unknown": set()}
