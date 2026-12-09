#!/usr/bin/env python3
"""Genera el wiki estático en español a partir del repositorio del sistema pf2e de Foundry VTT.

Uso:  python3 build.py --src ruta/al/pf2e --out docs
Sin dependencias externas (Python 3.9+).
"""
import argparse, glob, hashlib, html, json, os, re, shutil, unicodedata
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
I18N = os.path.join(HERE, "i18n", "es")

# ---------------------------------------------------------------- secciones
# slug, título, carpetas de packs, tipos de documento admitidos (None = todos)
SECTIONS = [
    ("clases", "Clases", ["classes"], None),
    ("rasgos-de-clase", "Rasgos de clase", ["class-features"], None),
    ("ascendencias", "Ascendencias", ["ancestries"], None),
    ("herencias", "Herencias", ["heritages"], None),
    ("rasgos-de-ascendencia", "Rasgos de ascendencia", ["ancestry-features"], None),
    ("trasfondos", "Trasfondos", ["backgrounds"], None),
    ("dotes", "Dotes", ["feats"], None),
    ("conjuros", "Conjuros", ["spells"], None),
    ("equipo", "Equipo", ["equipment"], None),
    ("acciones", "Acciones", ["actions"], None),
    ("condiciones", "Condiciones", ["conditions"], None),
    ("deidades", "Deidades", ["deities"], None),
    ("familiares", "Habilidades de familiar", ["familiar-abilities"], None),
    ("bendiciones-y-maldiciones", "Bendiciones y maldiciones", ["boons-and-curses"], None),
    ("bestiario", "Bestiario", "BESTIARY", ["npc"]),
    ("peligros", "Peligros", "BESTIARY", ["hazard"]),
]
JOURNAL_SECTIONS = {  # archivo de journal -> (slug, título)
    "gm-screen": ("reglas", "Reglas"), "remaster-changes": ("reglas", "Reglas"),
    "hero-point-deck": ("mazo-de-heroe", "Mazo de puntos de héroe"),
    "domains": ("dominios", "Dominios"), "archetypes": ("arquetipos", "Arquetipos"),
}
GROUP_LABEL = {"feat": "category", "equipment": "type", "npc": "pack"}

# ---------------------------------------------------------------- utilidades
def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "x"

def pascal(slug):
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[-_ ]", slug) if p)

def esc(s):
    return html.escape(str(s), quote=True)

def srchash(*parts):
    return hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:12]

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default

class I18n:
    def __init__(self):
        g = load_json(os.path.join(I18N, "glossary.json"), {})
        self.glossary = g
        self.terms = {en.lower(): es for cat in g.values() for en, es in cat.items()}
        self.traits = load_json(os.path.join(I18N, "traits.json"), {})
        self.content = {}
        for f in glob.glob(os.path.join(I18N, "content", "*.json")):
            self.content[os.path.basename(f)[:-5]] = load_json(f, {})

    def term(self, en, fallback=None):
        if not en:
            return en
        es = self.terms.get(str(en).lower())
        # "Rango (distancia)" -> "Rango" al usarlo en línea
        return re.sub(r" \((?!PG|CA|CD|PX|po|pp|pc|ppt)[^)]*\)$", "", es) if es else (fallback if fallback is not None else en)

    def entry(self, pack, _id):
        return self.content.get(pack, {}).get(_id)

# ---------------------------------------------------------------- carga de datos
class Data:
    def __init__(self, src):
        self.src = src
        sysjson = load_json(os.path.join(src, "system.pf2e.json")) or load_json(os.path.join(src, "static", "system.json"))
        self.pack_name = {os.path.basename(p["path"]): p["name"] for p in sysjson["packs"]}
        self.pack_type = {os.path.basename(p["path"]): p["type"] for p in sysjson["packs"]}
        self.lang = {}
        for f in ("en.json", "re-en.json", "action-en.json"):
            d = load_json(os.path.join(src, "static", "lang", f), {})
            self._merge(self.lang, d)
        en = self.lang.get("PF2E", {})
        self.trait_label = {k[5:]: v for k, v in en.items() if k.startswith("Trait") and isinstance(v, str)
                            and not k.startswith("TraitDescription")}
        self.trait_desc = {k[16:]: v for k, v in en.items() if k.startswith("TraitDescription") and isinstance(v, str)}

    def _merge(self, a, b):
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict):
                self._merge(a[k], v)
            else:
                a[k] = v

    def localize(self, key):
        cur = self.lang
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur if isinstance(cur, str) else None

    def pack_dir(self, folder):
        return os.path.join(self.src, "packs", "pf2e", folder) if os.path.isdir(os.path.join(self.src, "packs", "pf2e")) \
            else os.path.join(self.src, "packs", folder)

    def docs(self, folder):
        for f in sorted(glob.glob(os.path.join(self.pack_dir(folder), "**", "*.json"), recursive=True)):
            if os.path.basename(f).startswith("_"):
                continue
            d = load_json(f)
            if isinstance(d, dict) and "_id" in d:
                d["_path"] = os.path.relpath(f, self.pack_dir(folder))
                yield d

    def bestiary_folders(self):
        root = os.path.dirname(self.pack_dir("classes"))
        out = []
        for name in sorted(os.listdir(root)):
            if self.pack_type.get(name) == "Actor" and name not in ("iconics", "paizo-pregens", "vehicles"):
                out.append(name)
        return out

# ---------------------------------------------------------------- wiki
class Wiki:
    def __init__(self, data, i18n, out):
        self.d, self.t, self.out = data, i18n, out
        self.entries = []            # dicts con: section, slug, doc, pack, kind
        self.by_uuid = {}            # "pack:id" / "pack:name" -> entry
        self.journal_pages = {}      # "entryId:pageId" / pageId -> entry
        self.untranslated = 0

    # ---------- traducción
    def tr_name(self, e):
        c = self.t.entry(e["pack"], e["doc"]["_id"])
        if c and c.get("name"):
            return c["name"]
        return self.t.term(e["doc"]["name"])

    def tr_desc(self, e, raw):
        c = self.t.entry(e["pack"], e["doc"]["_id"])
        if c and c.get("description"):
            return c["description"], True
        return raw, not raw.strip()

    def trait(self, slug):
        key = pascal(slug)
        t = self.t.traits.get(slug, {})
        en = self.d.trait_label.get(key, slug.replace("-", " ").title())
        return t.get("name") or self.t.term(en)

    # ---------- registro
    def collect(self):
        sec_titles = {}
        for slug, title, folders, types in SECTIONS:
            sec_titles[slug] = title
            if folders == "BESTIARY":
                folders = self.d.bestiary_folders()
            for folder in folders:
                pack = self.d.pack_name.get(folder, folder)
                for doc in self.d.docs(folder):
                    if types and doc.get("type") not in types:
                        continue
                    self.add(slug, doc, pack, folder)
        jdir = self.d.pack_dir("journals")
        for jf in sorted(glob.glob(os.path.join(jdir, "*.json"))):
            base = os.path.basename(jf)[:-5]
            j = load_json(jf)
            for p in j.get("pages", []):
                if p.get("type") != "text":
                    continue
                doc = {"_id": p["_id"], "name": p["name"], "type": "journal",
                       "system": {"description": {"value": (p.get("text") or {}).get("content") or ""}}, "_journal": base}
                if base == "classes" or base == "ancestries":
                    target = "clases" if base == "classes" else "ascendencias"
                    host = next((e for e in self.entries if e["section"] == target and e["doc"]["name"] == p["name"]), None)
                    if host:
                        host["guide"] = doc
                        self.journal_pages[f"{j['_id']}:{p['_id']}"] = host
                        self.journal_pages[p["_id"]] = host
                        continue
                    sec, title = ("reglas", "Reglas")
                else:
                    sec, title = JOURNAL_SECTIONS.get(base, ("reglas", "Reglas"))
                sec_titles[sec] = title
                e = self.add(sec, doc, "journals", "journals")
                self.journal_pages[f"{j['_id']}:{p['_id']}"] = e
                self.journal_pages[p["_id"]] = e
        self.sec_titles = sec_titles

    def add(self, section, doc, pack, folder):
        e = {"section": section, "doc": doc, "pack": pack, "folder": folder}
        self.entries.append(e)
        self.by_uuid[f"{pack}:{doc['_id']}"] = e
        self.by_uuid.setdefault(f"{pack}:{doc['name']}", e)
        self.by_uuid.setdefault(f"*:{doc['name'].lower()}", e)
        return e

    def assign_slugs(self):
        used = defaultdict(set)
        for e in self.entries:
            base = slugify(e["doc"]["name"])
            s = base if base not in used[e["section"]] else f"{base}-{e['doc']['_id'][:5].lower()}"
            used[e["section"]].add(s)
            e["slug"] = s
            e["url"] = f"{e['section']}/{s}.html"
            e["name_es"] = self.tr_name(e)

    def resolve(self, uuid):
        m = re.match(r"Compendium\.pf2e\.([^.]+)\.(?:Item|Actor|JournalEntry)\.([^.]+)(?:\.JournalEntryPage\.(.+))?$", uuid.strip())
        if m:
            pack, ident, page = m.groups()
            if page:
                return self.journal_pages.get(f"{ident}:{page}") or self.journal_pages.get(page)
            return self.by_uuid.get(f"{pack}:{ident}")
        m = re.match(r"JournalEntry\.([^.]+)\.JournalEntryPage\.(.+)", uuid.strip())
        if m:
            return self.journal_pages.get(f"{m.group(1)}:{m.group(2)}")
        return None

    def link(self, e, label=None):
        return f'<a href="{{ROOT}}{e["url"]}">{esc(label or e["name_es"])}</a>'

    # ---------- enriquecido del marcado de Foundry
    def enrich(self, text, depth=0):
        if not text:
            return ""
        text = re.sub(r"\[\[/(r|gmr|br|pr)\s+([^\]]*?)\]\](?:\{([^}]*)\})?",
                      lambda m: f'<span class="roll">{esc(m.group(3) or re.sub(r"#.*", "", m.group(2)).strip())}</span>', text)
        text = re.sub(r"\[\[/act\s+([a-z0-9-]+)[^\]]*\]\](?:\{([^}]*)\})?", self._act, text)
        out, i = [], 0
        for m in re.finditer(r"@(UUID|Embed|Check|Damage|Template|Localize|Compendium)\[", text):
            if m.start() < i:
                continue
            j, depth_b = m.end(), 1
            while j < len(text) and depth_b:
                depth_b += {"[": 1, "]": -1}.get(text[j], 0)
                j += 1
            inner = text[m.end():j - 1]
            label = None
            if j < len(text) and text[j] == "{":
                k = text.find("}", j)
                if k != -1:
                    label, j = text[j + 1:k], k + 1
            out.append(text[i:m.start()])
            out.append(self._tag(m.group(1), inner, label, depth))
            i = j
        out.append(text[i:])
        return "".join(out)

    def _act(self, m):
        slug, label = m.group(1), m.group(2)
        e = self.by_uuid.get(f"*:{slug.replace('-', ' ')}")
        name = label or (e["name_es"] if e else self.t.term(slug.replace("-", " ").title()))
        return self.link(e, name) if e else f"<strong>{esc(name)}</strong>"

    def _tag(self, kind, inner, label, depth):
        if kind in ("UUID", "Compendium"):
            uuid = inner if kind == "UUID" else "Compendium." + inner
            e = self.resolve(uuid)
            lab = self.t.term(label) if label else (e["name_es"] if e else uuid.rsplit(".", 1)[-1])
            return self.link(e, lab) if e else f"<em>{esc(lab)}</em>"
        if kind == "Embed":
            e = self.resolve(inner.split(" ")[0])
            if not e:
                return ""
            if depth > 1:
                return f"<p>{self.link(e)}</p>"
            desc, _ = self.tr_desc(e, (e["doc"].get("system", {}).get("description") or {}).get("value", ""))
            return f'<aside class="embed"><h4>{self.link(e)}</h4>{self.enrich(desc, depth + 1)}</aside>'
        if kind == "Localize":
            return self.enrich(self.d.localize(inner) or "", depth + 1)
        params = inner.split("|")
        if kind == "Check":
            first = params[0].split(":")[-1]
            opts = dict(p.split(":", 1) for p in params[1:] if ":" in p)
            basic = "basic" in params or opts.get("basic") == "true"
            dc = opts.get("dc", "")
            dc = f" CD {dc}" if dc.isdigit() else ""
            if label:
                return f'<span class="chk">{esc(label)}</span>'
            name = self.t.term(first.replace("-", " ").title())
            if first in ("fortitude", "reflex", "will"):
                txt = f"salvación {'básica ' if basic else ''}de {name}"
            elif first == "flat":
                txt = "prueba plana"
            else:
                txt = f"prueba de {name}"
            return f'<span class="chk">{esc(txt + dc)}</span>'
        if kind == "Damage":
            if label:
                return f'<span class="dmg">{esc(label)}</span>'
            f = params[0]
            f = re.sub(r"\[([a-z,\- ]+)\]", lambda m: " " + " ".join(self.t.term(x.strip().title()).lower() for x in reversed(m.group(1).split(","))), f)
            f = f.replace("(", "").replace(")", "").replace("{", "").replace("}", "")
            return f'<span class="dmg">{esc(f.strip())}</span>'
        if kind == "Template":
            opts = dict(p.split(":", 1) if ":" in p else ("type", p) for p in params)
            if label:
                return esc(label)
            return f'{esc(self.t.term(opts.get("type", "").title()).lower())} de {esc(opts.get("distance", "?"))} pies'
        return ""

    # ---------- metadatos por tipo
    def actions_glyph(self, s):
        at = (s.get("actionType") or {}).get("value")
        n = (s.get("actions") or {}).get("value")
        t = (s.get("time") or {}).get("value")
        if at == "reaction" or t == "reaction":
            return '<span class="glyph" title="Reacción">↺</span>'
        if at == "free" or t == "free":
            return '<span class="glyph" title="Acción gratuita">◇</span>'
        n = n or (t if t in ("1", "2", "3") else None)
        if n:
            return f'<span class="glyph" title="{n} acción(es)">{"◆" * int(n)}</span>'
        if t:
            return f'<span class="glyph-txt">{esc(self.units(t))}</span>'
        return ""

    def units(self, v):
        v = str(v)
        for a, b in (("feet", "pies"), ("foot", "pie"), ("minutes", "minutos"), ("minute", "minuto"), ("hours", "horas"),
                     ("hour", "hora"), ("rounds", "asaltos"), ("round", "asalto"), ("days", "días"), ("day", "día"),
                     ("creatures", "criaturas"), ("creature", "criatura"), ("until the start of your next turn", "hasta el inicio de tu siguiente turno"),
                     ("sustained up to", "mantenido hasta"), ("varies", "varía"), ("touch", "toque"), ("planetary", "planetario"),
                     ("unlimited", "ilimitado"), ("willing", "voluntaria"), (" to ", " a "), (" or ", " o "), ("you", "tú")):
            v = re.sub(rf"\b{a}\b", b, v)
        return v

    def traits_html(self, s):
        tr = s.get("traits") or {}
        out = []
        rar = tr.get("rarity")
        if rar and rar != "common":
            out.append(f'<a class="trait r-{rar}" href="{{ROOT}}rasgos/index.html#{rar}">{esc(self.t.term(rar.title()))}</a>')
        size = (tr.get("size") or {}).get("value")
        if size:
            sz = {"tiny": "Tiny", "sm": "Small", "med": "Medium", "lg": "Large", "huge": "Huge", "grg": "Gargantuan"}.get(size, size)
            out.append(f'<span class="trait r-size">{esc(self.t.term(sz))}</span>')
        for v in tr.get("value") or []:
            out.append(f'<a class="trait" href="{{ROOT}}rasgos/index.html#{esc(v)}">{esc(self.trait(v))}</a>')
        return f'<div class="traits">{"".join(out)}</div>' if out else ""

    def price(self, s):
        p = ((s.get("price") or {}).get("value")) or {}
        unit = {"pp": "ppt", "gp": "po", "sp": "pp", "cp": "pc"}
        return " ".join(f"{v} {unit[k]}" for k, v in p.items() if k in unit and v)

    def meta(self, e):
        s, typ, rows = e["doc"].get("system", {}), e["doc"].get("type"), []
        def row(k, v):
            if v not in (None, "", [], {}):
                rows.append((k, v))
        lvl = (s.get("level") or {}).get("value")
        attr = lambda x: self.t.term({"str": "Strength", "dex": "Dexterity", "con": "Constitution", "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma"}.get(x, x))
        boosts = lambda b: "; ".join(" o ".join(attr(a) for a in v.get("value", [])) if len(v.get("value", [])) < 6 else "Libre" for v in (b or {}).values() if v.get("value"))
        if typ == "feat":
            row("Nivel", lvl); row("Categoría", self.t.term({"ancestry": "Ancestry Feat", "class": "Class Feat", "skill": "Skill Feat", "general": "General Feat"}.get(s.get("category"), str(s.get("category", "")).title())))
            row("Prerrequisitos", "; ".join(self.enrich(p.get("value", "")) for p in (s.get("prerequisites") or {}).get("value", [])))
        if typ in ("feat", "action"):
            row("Frecuencia", (s.get("frequency") or {}).get("max") and f'{s["frequency"]["max"]} / {self.units(s["frequency"].get("per", ""))}')
            row("Desencadenante", self.enrich((s.get("trigger") or {}).get("value", "") if isinstance(s.get("trigger"), dict) else ""))
            row("Requisitos", self.enrich((s.get("requirements") or {}).get("value", "") if isinstance(s.get("requirements"), dict) else ""))
        if typ == "spell":
            tr = s.get("traits") or {}
            cantrip = "cantrip" in (tr.get("value") or [])
            row("Rango", f"Truco {lvl}" if cantrip else lvl)
            row("Tradiciones", ", ".join(self.t.term(x.title()) for x in tr.get("traditions") or []))
            row("Lanzamiento", self.actions_glyph(s))
            row("Distancia", self.units((s.get("range") or {}).get("value", "")))
            a = s.get("area")
            if a: row("Área", f'{self.t.term(str(a.get("type", "")).title()).lower()} de {a.get("value")} pies')
            row("Objetivos", self.units((s.get("target") or {}).get("value", "")))
            d = s.get("defense")
            if d and d.get("save"):
                row("Defensa", ("salvación básica de " if d["save"].get("basic") else "") + self.t.term(d["save"].get("statistic", "").title()))
            du = s.get("duration") or {}
            row("Duración", ("mantenido, " if du.get("sustained") else "") + self.units(du.get("value", "")))
        if typ in ("equipment", "consumable", "weapon", "armor", "shield", "treasure", "backpack", "ammo", "kit"):
            row("Nivel", lvl); row("Precio", self.price(s))
            b = (s.get("bulk") or {}).get("value")
            row("Impedimenta", "L" if b == 0.1 else ("—" if b == 0 else b))
            row("Uso", self.units(str((s.get("usage") or {}).get("value", "")).replace("-", " ")))
            if typ == "weapon":
                dm = s.get("damage") or {}
                row("Daño", f'{dm.get("dice", 1)}{dm.get("die", "")} {self.t.term(str(dm.get("damageType", "")).title()).lower()}')
                row("Categoría", self.t.term({"simple": "Simple Weapons", "martial": "Martial Weapons", "advanced": "Advanced Weapons"}.get(s.get("category"), s.get("category"))))
                row("Grupo", s.get("group")); row("Alcance de tiro", s.get("range") and f'{s["range"]} pies')
            if typ == "armor":
                row("Bon. CA", s.get("acBonus")); row("Tope Des", s.get("dexCap")); row("Fuerza", s.get("strength"))
                row("Penalizador", s.get("checkPenalty")); row("Pen. velocidad", s.get("speedPenalty"))
            if typ == "shield":
                row("Bon. CA", s.get("acBonus")); row("Dureza", s.get("hardness")); row("PG", (s.get("hp") or {}).get("max"))
        if typ == "ancestry":
            row("PG", s.get("hp")); row("Tamaño", self.t.term({"sm": "Small", "med": "Medium", "lg": "Large", "tiny": "Tiny"}.get(s.get("size"), s.get("size"))))
            row("Velocidad", s.get("speed") and f'{s["speed"]} pies'); row("Mejoras", boosts(s.get("boosts"))); row("Defectos", boosts(s.get("flaws")))
            row("Idiomas", ", ".join(x.title() for x in (s.get("languages") or {}).get("value", [])))
            row("Visión", self.t.term({"darkvision": "Darkvision", "low-light-vision": "Low-Light Vision"}.get(s.get("vision")), ""))
        if typ == "heritage":
            a = s.get("ancestry") or {}
            ae = self.resolve(a.get("uuid", "")) if a else None
            row("Ascendencia", self.link(ae) if ae else (a.get("name") or "Versátil"))
        if typ == "background":
            row("Mejoras", boosts(s.get("boosts")))
            ts = s.get("trainedSkills") or {}
            row("Habilidades", ", ".join([self.t.term(x.title()) for x in ts.get("value", [])] + [esc(x) for x in ts.get("lore", [])]))
            row("Dote", ", ".join(self.link_by(i) for i in (s.get("items") or {}).values()))
        if typ == "class":
            row("PG por nivel", s.get("hp")); row("Atributo clave", " o ".join(attr(a) for a in (s.get("keyAbility") or {}).get("value", [])))
            ranks = ["No entrenado", "Entrenado", "Experto", "Maestro", "Legendario"]
            row("Percepción", ranks[s.get("perception", 0)])
            sv = s.get("savingThrows") or {}
            row("Salvaciones", ", ".join(f'{self.t.term(k.title())}: {ranks[v]}' for k, v in sv.items()))
            ts = s.get("trainedSkills") or {}
            row("Habilidades", ", ".join(self.t.term(x.title()) for x in ts.get("value", [])) + f' + {ts.get("additional", 0)} + Int')
            lab = {"simple": "armas sencillas", "martial": "armas marciales", "advanced": "armas avanzadas", "unarmed": "ataques sin armas",
                   "unarmored": "sin armadura", "light": "armadura ligera", "medium": "armadura intermedia", "heavy": "armadura pesada"}
            row("Ataques", ", ".join(f'{lab.get(k, k)}: {ranks[v].lower()}' for k, v in (s.get("attacks") or {}).items() if isinstance(v, int) and v))
            row("Defensas", ", ".join(f'{lab.get(k, k)}: {ranks[v].lower()}' for k, v in (s.get("defenses") or {}).items() if v))
        if typ == "deity":
            row("Fuente divina", ", ".join({"heal": "curar", "harm": "dañar"}.get(x, x) for x in s.get("font") or []))
            row("Atributos", " o ".join(attr(a) for a in s.get("attribute") or []))
            row("Habilidad", ", ".join(self.t.term(x.title()) for x in s.get("skill") or []))
            row("Arma favorita", ", ".join(s.get("weapons") or []))
            dm = s.get("domains") or {}
            row("Dominios", ", ".join(x.title() for x in dm.get("primary", [])) + ((" (alternativos: " + ", ".join(x.title() for x in dm.get("alternate", [])) + ")") if dm.get("alternate") else ""))
            row("Conjuros de clérigo", "; ".join(f"{k}: {self.link_by({'uuid': v})}" for k, v in (s.get("spells") or {}).items()))
        pub = (s.get("publication") or {}).get("title")
        row("Fuente", esc(pub) if pub else None)
        if not rows:
            return ""
        return '<dl class="meta">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"

    def link_by(self, item):
        e = self.resolve(item.get("uuid", ""))
        return self.link(e) if e else esc(item.get("name") or item.get("uuid", "").rsplit(".", 1)[-1])

    # ---------- bloques especiales
    def statblock(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        a, items = s.get("attributes") or {}, doc.get("items") or []
        sgn = lambda v: f"+{v}" if isinstance(v, (int, float)) and v >= 0 else str(v)
        L = []
        per = s.get("perception") or {}
        senses = ", ".join(self.t.term(x.get("type", "").replace("-", " ").title()) + (f" ({self.t.term(x['acuity'].title()).lower()}) {x['range']} pies" if x.get("range") else "") for x in per.get("senses") or [])
        if "mod" in per:
            L.append(f"<p><b>Percepción</b> {sgn(per['mod'])}{'; ' + esc(senses) if senses else ''}</p>")
        langs = (s.get("details") or {}).get("languages") or {}
        if langs.get("value"):
            L.append(f"<p><b>Idiomas</b> {esc(', '.join(x.title() for x in langs['value']))}{'; ' + esc(langs.get('details')) if langs.get('details') else ''}</p>")
        sk = [f"{self.t.term(k.title())} {sgn(v.get('base', 0))}" for k, v in (s.get("skills") or {}).items()]
        sk += [f"{i['name']} {sgn(i['system'].get('mod', {}).get('value', 0))}" for i in items if i["type"] == "lore"]
        if sk:
            L.append(f"<p><b>Habilidades</b> {esc(', '.join(sk))}</p>")
        ab = s.get("abilities") or {}
        if ab:
            L.append("<p>" + ", ".join(f"<b>{self.t.term(k.title())}</b> {sgn(ab[k].get('mod', 0))}" for k in ("str", "dex", "con", "int", "wis", "cha") if k in ab) + "</p>")
        L.append("<hr>")
        sv = s.get("saves") or {}
        if (a.get("ac") or {}).get("value") is not None:
            L.append(f"<p><b>CA</b> {a['ac']['value']}; " + "; ".join(f"<b>{self.t.term(k.title())}</b> {sgn(v.get('value', 0))}" for k, v in sv.items()) +
                     (f"; {esc(a['allSaves']['value'])}" if (a.get("allSaves") or {}).get("value") else "") + "</p>")
        hp = a.get("hp") or {}
        iwr = []
        for key, lab in (("immunities", "Inmunidades"), ("weaknesses", "Debilidades"), ("resistances", "Resistencias")):
            v = a.get(key) or []
            if v:
                iwr.append(f"<b>{lab}</b> " + esc(", ".join(self.t.term(x.get("type", "").replace("-", " ").title()).lower() + (f" {x['value']}" if x.get("value") else "") for x in v)))
        if hp.get("max"):
            L.append(f"<p><b>PG</b> {hp['max']}{(' ' + esc(hp['details'])) if hp.get('details') else ''}{'; ' + '; '.join(iwr) if iwr else ''}</p>")
        if (a.get("stealth") or {}).get("value") is not None:
            L.append(f"<div><b>Sigilo</b> {sgn(a['stealth']['value'])} {self.enrich(a['stealth'].get('details') or '')}</div>")
        L.append("<hr>")
        sp = a.get("speed") or {}
        if sp.get("value") is not None:
            others = ", ".join(f"{self.t.term(o.get('type', '').title()).lower()} {o.get('value')} pies" for o in sp.get("otherSpeeds") or [])
            L.append(f"<p><b>Velocidad</b> {sp['value']} pies{', ' + esc(others) if others else ''}</p>")
        for i in items:
            si = i.get("system", {})
            if i["type"] == "melee":
                kind = "A distancia" if any(t.startswith("range") for t in (si.get("traits") or {}).get("value", [])) else "Cuerpo a cuerpo"
                dmg = ", ".join(f"{r.get('damage')} {self.t.term(str(r.get('damageType', '')).title()).lower()}" for r in (si.get("damageRolls") or {}).values())
                tr = ", ".join(self.trait(t) for t in (si.get("traits") or {}).get("value", []))
                L.append(f"<p><b>{kind}</b> ◆ {esc(i['name'])} {sgn((si.get('bonus') or {}).get('value', 0))}{' (' + esc(tr) + ')' if tr else ''}, <b>Daño</b> {esc(dmg)}</p>")
        for i in items:
            si = i.get("system", {})
            if i["type"] == "spellcastingEntry":
                dc = (si.get("spelldc") or {})
                spells = defaultdict(list)
                for sp_ in items:
                    if sp_["type"] == "spell" and (sp_["system"].get("location") or {}).get("value") == i["_id"]:
                        target = self.by_uuid.get(f"*:{sp_['name'].lower()}")
                        rank = (sp_["system"].get("level") or {}).get("value", 0)
                        if "cantrip" in ((sp_["system"].get("traits") or {}).get("value") or []):
                            rank = "Trucos"
                        spells[rank].append(self.link(target) if target else esc(sp_["name"]))
                order = sorted(spells.items(), key=lambda x: (x[0] == "Trucos", 0 if x[0] == "Trucos" else -int(x[0])))
                body = "; ".join(f"<b>{k if k == 'Trucos' else str(k) + '.º'}</b> {', '.join(v)}" for k, v in order)
                L.append(f"<p><b>{esc(i['name'])}</b> CD {dc.get('dc', '?')}, ataque {sgn(dc.get('value', 0))}; {body}</p>")
        for i in items:
            if i["type"] == "action":
                si = i["system"]
                c = self.t.entry(e["pack"], f'{doc["_id"]}.{i["_id"]}') or {}
                d = self.enrich(c.get("description") or (si.get("description") or {}).get("value", ""), 1)
                L.append(f'<div class="ability"><b>{esc(c.get("name") or i["name"])}</b> {self.actions_glyph(si)} {self.traits_html(si)}{d}</div>')
        det = s.get("details") or {}
        for k, lab in (("disable", "Desactivar"), ("routine", "Rutina"), ("reset", "Reinicio")):
            if det.get(k):
                L.append(f"<p><b>{lab}</b></p>{self.enrich(det[k])}")
        return '<section class="statblock" lang="en">' + "".join(L) + "</section>"

    def class_features(self, e):
        s = e["doc"].get("system", {})
        by_lvl = defaultdict(list)
        for it in (s.get("items") or {}).values():
            by_lvl[it.get("level", 1)].append(self.link_by(it))
        if not by_lvl:
            return ""
        rows = "".join(f"<tr><td>{l}</td><td>{', '.join(v)}</td></tr>" for l, v in sorted(by_lvl.items()))
        return f'<h2>Progresión</h2><div class="scroll"><table><thead><tr><th>Nivel</th><th>Rasgos de clase</th></tr></thead><tbody>{rows}</tbody></table></div>'

    def related(self, e):
        doc = e["doc"]
        if doc.get("type") == "ancestry":
            slug = doc.get("system", {}).get("slug") or slugify(doc["name"])
            hs = [x for x in self.entries if x["section"] == "herencias" and ((x["doc"]["system"].get("ancestry") or {}).get("slug") == slug)]
            fs = [x for x in self.entries if x["section"] == "dotes" and x["doc"]["system"].get("category") == "ancestry" and slug in ((x["doc"]["system"].get("traits") or {}).get("value") or [])]
            return self.link_list("Herencias", hs) + self.link_list("Dotes de ascendencia", fs, True)
        if doc.get("type") == "class":
            slug = doc.get("system", {}).get("slug") or slugify(doc["name"])
            fs = [x for x in self.entries if x["section"] == "dotes" and x["doc"]["system"].get("category") == "class" and slug in ((x["doc"]["system"].get("traits") or {}).get("value") or [])]
            return self.link_list("Dotes de clase", fs, True)
        return ""

    def link_list(self, title, es, lvl=False):
        if not es:
            return ""
        es = sorted(es, key=lambda x: ((x["doc"]["system"].get("level") or {}).get("value", 0), x["name_es"]))
        items = "".join(f'<li>{self.link(x)}{" <small>" + str(x["doc"]["system"]["level"]["value"]) + "</small>" if lvl else ""}</li>' for x in es)
        return f'<h2>{title}</h2><ul class="cols">{items}</ul>'

    # ---------- plantilla
    def page(self, title, body, depth, subtitle=""):
        root = "../" * depth
        nav = "".join(f'<li><a href="{root}{s}/index.html">{esc(t)}</a></li>' for s, t in self.nav)
        html_ = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(title)} · Pathfinder 2e Wiki</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Alegreya:wght@500;700&family=Alegreya+Sans:ital,wght@0,400;0,700;1,400&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}assets/wiki.css"><script defer src="{root}assets/wiki.js" data-root="{root}"></script></head>
<body><header class="top"><a class="brand" href="{root}index.html">Pathfinder 2e <span>wiki en español</span></a>
<button class="menu" aria-controls="side" aria-expanded="false">Menú</button></header>
<div class="layout"><nav id="side" class="side"><label class="search"><span class="sr">Buscar</span>
<input type="search" id="q" placeholder="Buscar en español o inglés…" autocomplete="off"></label><ol id="results" class="results"></ol>
<ul class="nav">{nav}</ul></nav>
<main><article><h1>{esc(title)}</h1>{f'<p class="orig" lang="en">{esc(subtitle)}</p>' if subtitle and subtitle != title else ''}{body}</article>
<footer>Contenido de <i>Pathfinder Segunda Edición</i> © Paizo Inc., bajo licencia ORC u OGL 1.0a según la obra (ver <a href="{root}licencias/index.html">licencias</a>).
Datos extraídos del sistema pf2e para Foundry VTT. Proyecto de fans no oficial.</footer></main></div></body></html>"""
        return html_.replace("{ROOT}", root)

    def write(self, rel, content):
        p = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)

    # ---------- generación
    def render_entry(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        raw = (s.get("description") or {}).get("value", "") if doc.get("type") != "npc" else (s.get("details") or {}).get("publicNotes", "")
        if doc.get("type") == "hazard":
            raw = (s.get("details") or {}).get("description", "")
        desc, ok = self.tr_desc(e, raw)
        if not ok:
            self.untranslated += 1
        head = f'<p class="kind">{self.actions_glyph(s)}</p>' if doc.get("type") in ("feat", "action") and self.actions_glyph(s) else ""
        level = self.lvl(e)
        en_attr = "" if ok else ' lang="en"'
        body = head + self.traits_html(s) + self.meta(e)
        if doc.get("type") in ("npc", "hazard"):
            body = f'<p class="kind">{"Peligro" if doc["type"] == "hazard" else "Criatura"} {level if level is not None else ""}</p>' + self.traits_html(s) + self.statblock(e)
        flag = "" if ok else '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
        body += flag + f'<div class="desc"{en_attr}>{self.enrich(desc)}</div>'
        if doc.get("type") == "class":
            body += self.class_features(e)
        if e.get("guide"):
            g = e["guide"]
            gtr = self.t.entry("journals", g["_id"])
            gd = gtr["description"] if gtr and gtr.get("description") else g["system"]["description"]["value"]
            g_attr = "" if gtr else ' lang="en"'
            body += f'<h2>Guía</h2><div class="desc"{g_attr}>{self.enrich(gd)}</div>'
        body += self.related(e)
        return self.page(e["name_es"], body, 1, doc["name"])

    def group(self, e):
        doc = e["doc"]; s = doc.get("system", {})
        if doc.get("type") == "feat":
            return self.t.term({"ancestry": "Ancestry Feat", "class": "Class Feat", "skill": "Skill Feat", "general": "General Feat"}.get(s.get("category"), str(s.get("category", "")).title()))
        if e["section"] == "equipo":
            return self.t.term({"equipment": "Equipment", "consumable": "Consumable", "weapon": "Weapon", "armor": "Armor", "shield": "Shield",
                                "treasure": "Treasure", "backpack": "Container", "ammo": "Ammunition", "kit": "Kit"}.get(doc["type"], doc["type"]))
        if e["section"] == "bestiario":
            return e["folder"].replace("-", " ").title()
        if e["section"] == "conjuros":
            return "Truco" if "cantrip" in ((s.get("traits") or {}).get("value") or []) else ("Foco" if e["doc"].get("_path", "").startswith("focus") else ("Ritual" if e["doc"].get("_path", "").startswith("ritual") else "Conjuro"))
        return ""

    def build(self):
        self.collect()
        self.assign_slugs()
        order = [s[0] for s in SECTIONS] + ["arquetipos", "dominios", "reglas", "mazo-de-heroe"]
        self.nav = [("reglas", "Reglas")] + [(s, self.sec_titles[s]) for s in order if s in self.sec_titles and s != "reglas"] + [("rasgos", "Rasgos"), ("glosario", "Glosario")]
        if os.path.isdir(self.out):
            shutil.rmtree(self.out)
        search = []
        by_sec = defaultdict(list)
        for e in self.entries:
            if e["doc"].get("type") == "journal" and e["section"] in ("clases", "ascendencias"):
                continue
            by_sec[e["section"]].append(e)
            self.write(e["url"], self.render_entry(e))
            search.append([e["name_es"], e["doc"]["name"], self.sec_titles.get(e["section"], ""), e["url"]])
        for sec, es in by_sec.items():
            self.write(f"{sec}/index.html", self.section_index(sec, es))
        self.write("rasgos/index.html", self.traits_page())
        self.write("glosario/index.html", self.glossary_page())
        self.write("licencias/index.html", self.licenses_page())
        self.write("index.html", self.home(by_sec))
        self.write("search.json", json.dumps(search, ensure_ascii=False, separators=(",", ":")))
        self.write(".nojekyll", "")
        for f in glob.glob(os.path.join(HERE, "assets", "*")):
            os.makedirs(os.path.join(self.out, "assets"), exist_ok=True)
            shutil.copy(f, os.path.join(self.out, "assets"))
        print(f"{len(self.entries)} entradas, {self.untranslated} sin traducir → {self.out}")

    def section_index(self, sec, es):
        title = self.sec_titles.get(sec, sec)
        es.sort(key=lambda x: (self.lvl(x) if self.lvl(x) is not None else -1, x["name_es"].lower()))
        groups = sorted({self.group(x) for x in es} - {""})
        rows = []
        for x in es:
            s = x["doc"].get("system", {})
            tr = ", ".join(self.trait(t) for t in ((s.get("traits") or {}).get("value") or [])[:6])
            rar = (s.get("traits") or {}).get("rarity") or "common"
            rows.append(f'<tr data-g="{esc(self.group(x))}"><td><a href="../{x["url"]}">{esc(x["name_es"])}</a>'
                        f'{"" if x["name_es"] == x["doc"]["name"] else "<small lang=en>" + esc(x["doc"]["name"]) + "</small>"}</td>'
                        f'<td>{"" if self.lvl(x) is None else self.lvl(x)}</td><td class="r-{rar}t">{esc(tr)}</td></tr>')
        sel = ""
        if groups:
            sel = '<select id="grp"><option value="">Todos los grupos</option>' + "".join(f"<option>{esc(g)}</option>" for g in groups) + "</select>"
        body = (f'<p>{len(es)} entradas.</p><div class="filters"><input id="filter" type="search" placeholder="Filtrar esta lista…">{sel}</div>'
                f'<div class="scroll"><table class="list"><thead><tr><th>Nombre</th><th>Nivel</th><th>Rasgos</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        return self.page(title, body, 1)

    def lvl(self, x):
        s = x["doc"].get("system", {})
        v = s.get("level") or (s.get("details") or {}).get("level")
        return v.get("value") if isinstance(v, dict) else None

    def traits_page(self):
        rows = []
        for key, en in sorted(self.d.trait_label.items(), key=lambda kv: kv[1].lower()):
            slug = re.sub(r"(?<=[a-z])(?=[A-Z])", "-", key).lower()
            t = self.t.traits.get(slug, {})
            desc = t.get("description") or self.d.trait_desc.get(key, "")
            rows.append(f'<tr id="{esc(slug)}"><td><b>{esc(self.trait(slug))}</b><small lang="en">{esc(en)}</small></td>'
                        f'<td{"" if t.get("description") else " lang=en"}>{self.enrich(desc)}</td></tr>')
        body = ('<p>Los rasgos son etiquetas que indican cómo interactúan las reglas con una dote, conjuro, objeto o criatura.</p>'
                '<div class="filters"><input id="filter" type="search" placeholder="Filtrar rasgos…"></div>'
                f'<div class="scroll"><table class="list"><thead><tr><th>Rasgo</th><th>Descripción</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        return self.page("Rasgos", body, 1)

    def glossary_page(self):
        parts = ['<p>Términos de reglas en inglés (como aparecen en Foundry y en los libros de Paizo) y la traducción que usa este wiki. '
                 'Los nombres de rasgos están en la página <a href="../rasgos/index.html">Rasgos</a>.</p>'
                 '<div class="filters"><input id="filter" type="search" placeholder="Filtrar términos…"></div>']
        for cat, terms in self.t.glossary.items():
            rows = "".join(f'<tr><td lang="en">{esc(en)}</td><td>{esc(es)}</td></tr>' for en, es in sorted(terms.items(), key=lambda kv: kv[0].lower()))
            parts.append(f'<h2>{esc(cat)}</h2><div class="scroll"><table class="list gloss"><thead><tr><th>Inglés</th><th>Español</th></tr></thead><tbody>{rows}</tbody></table></div>')
        tr = [(self.d.trait_label.get(pascal(k), k), v["name"]) for k, v in self.t.traits.items() if v.get("name")]
        if tr:
            rows = "".join(f'<tr><td lang="en">{esc(a)}</td><td>{esc(b)}</td></tr>' for a, b in sorted(tr))
            parts.append(f'<h2>Rasgos</h2><div class="scroll"><table class="list gloss"><thead><tr><th>Inglés</th><th>Español</th></tr></thead><tbody>{rows}</tbody></table></div>')
        return self.page("Glosario inglés–español", "".join(parts), 1)

    def licenses_page(self):
        body = ""
        for f in sorted(glob.glob(os.path.join(self.d.src, "static", "licenses", "*.md"))):
            body += f'<h2>{esc(os.path.basename(f)[:-3])}</h2><pre class="lic">{esc(open(f, encoding="utf-8").read())}</pre>'
        return self.page("Licencias", "<p>Este wiki reproduce contenido publicado por Paizo bajo las siguientes licencias.</p>" + body, 1)

    def home(self, by_sec):
        cards = "".join(f'<li><a href="{s}/index.html">{esc(t)}</a> <small>{len(by_sec.get(s, []))}</small></li>' for s, t in self.nav if s in by_sec)
        body = ('<p class="lede">Referencia completa de reglas de Pathfinder Segunda Edición (Remaster): clases, ascendencias, dotes, conjuros, '
                'equipo, criaturas y reglas, con los términos en inglés siempre a mano.</p>'
                f'<ul class="home">{cards}<li><a href="rasgos/index.html">Rasgos</a></li><li><a href="glosario/index.html">Glosario</a></li></ul>')
        return self.page("Pathfinder 2e", body, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="Ruta al repositorio pf2e (carpeta con system.pf2e.json y packs/)")
    ap.add_argument("--out", default=os.path.join(HERE, "docs"))
    a = ap.parse_args()
    Wiki(Data(a.src), I18n(), a.out).build()


if __name__ == "__main__":
    main()
