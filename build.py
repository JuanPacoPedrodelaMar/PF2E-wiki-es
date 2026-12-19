#!/usr/bin/env python3
"""Genera el wiki estático en español a partir del repositorio del sistema pf2e de Foundry VTT.

Uso:  python3 build.py --src ruta/al/pf2e --out docs
Sin dependencias externas (Python 3.9+).
"""
import argparse, difflib, glob, hashlib, html, io, json, os, re, shutil, tarfile, unicodedata, urllib.request, zipfile
import xml.etree.ElementTree as ET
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
    ("herencias-versatiles", "Herencias versátiles", [], None),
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
SECTION_EN = {"clases": "Classes", "rasgos-de-clase": "Class Features", "ascendencias": "Ancestries", "herencias": "Heritages",
              "herencias-versatiles": "Versatile Heritages", "rasgos-de-ascendencia": "Ancestry Features", "trasfondos": "Backgrounds",
              "dotes": "Feats", "conjuros": "Spells", "equipo": "Equipment", "acciones": "Actions", "condiciones": "Conditions",
              "deidades": "Deities", "peligros": "Hazards",
              "reglas": "Rules", "dominios": "Domains", "arquetipos": "Archetypes", "mazo-de-heroe": "Hero Point Deck"}
# Ascendencias renombradas en el Remaster: nombre actual -> nombre anterior (para la nota y para corregir nombres antiguos)
# Ascendencias renombradas en el Remaster: nombre actual (inglés) -> nombre en la primera edición de Pathfinder
RENAMED_ANCESTRIES = {"Athamaru": "Locathah", "Kholo": "Gnoll", "Azarketi": "Gillmen", "Tripkee": "Grippli", "Goblin": "Trasgo"}
# Términos que este wiki unifica: ascendencia (inglés) -> (término usado aquí, término anterior que usan algunos libros)
TERM_NOTES = {"Fleshwarp": ("carnidisforme", "modelado"), "Jotunborn": ("Jotunborn", "nacido de los gigantes"),
              "Awakened Animal": ("animal consciente", "animal despertado"), "Sprite": ("duende", "hada")}
HERITAGE_RENAMES = {"Tejedor de Jotunborn": "Jotunborn Tejedor", "Sabio Nacido de los gigantes": "Jotunborn Sabio",
                    "Nacido de los gigantes saltaplanos": "Jotunborn Saltaplanos", "Guerrero de Jotunborn": "Jotunborn Guerrero",
                    "Guardián de Jotunborn": "Jotunborn Guardián"}
NAME_OVERRIDES = {"Sprite": "Duende", "Fleshwarp": "Carnidisforme", "Awakened Animal": "Animal consciente"}   # ascendencias (nombre en inglés)
TRAIT_DESC_OVERRIDES = {"Fetchling": "Una criatura con este rasgo es miembro de la ascendencia fetchling. Los fetchlings fueron humanos en otro tiempo, pero generaciones de vida en el Inframundo los han transformado."}
TRAIT_OVERRIDES = {"fetchling": "Fetchling", "fleshwarp": "Carnidisforme", "jotunborn": "Jotunborn", "awakened-animal": "Animal consciente", "sprite": "Duende"}
TEXT_FIXES = [(re.compile(r"\b([Nn])acid([oa])s de los gigantes\b"), lambda m: "Jotunborn"),
              (re.compile(r"\b[Nn]acid[oa] de los gigantes\b"), lambda m: "Jotunborn"),
              (re.compile(r"\b([Aa])nimal(es)? despertad([oa])s?\b"), lambda m: m.group(1) + ("nimales conscientes" if m.group(2) else "nimal consciente")),
              (re.compile(r"\b([Cc])arnedisforme(s?)\b"), lambda m: m.group(1) + "arnidisforme" + m.group(2)),
              (re.compile(r"\b([Ll]os|[Uu]nos|[Ee]stos|[Ll]as|[Uu]nas) ([Cc]arnidisforme)\b"), lambda m: m.group(1) + " " + m.group(2) + "s"),
              (re.compile(r"\bLocathah\b"), lambda m: "Athamaru"), (re.compile(r"\blocathah\b"), lambda m: "athamaru"),
              (re.compile(r"\bDromaars\b"), lambda m: "Dromaar"),
              (re.compile(r"\b([Mm])uñecote(s?)\b"), lambda m: m.group(1) + "uñeco" + m.group(2))]
FLESHWARP_FIX = re.compile(r"\b([Mm])odelad([oa])(s?)\b")

def fix_text(t, fleshwarp=False):
    for old, new in HERITAGE_RENAMES.items():
        t = t.replace(old, new)
    for rx, rep in TEXT_FIXES:
        t = rx.sub(rep, t)
    if fleshwarp:
        t = FLESHWARP_FIX.sub(lambda m: ("C" if m.group(1) == "M" else "c") + "arnidisforme" + m.group(3), t)
    return t

# Nombres elegidos para este wiki (tienen prioridad sobre la traducción de la comunidad)
WIKI_TERMS = {"Background": "Trasfondo", "Backgrounds": "Trasfondos", "Rules": "Reglas"}
CLASS_TRADITIONS = {"wizard": ["arcane"], "magus": ["arcane"], "cleric": ["divine"], "oracle": ["divine"], "animist": ["divine"],
                    "bard": ["occult"], "psychic": ["occult"], "necromancer": ["occult"], "druid": ["primal"],
                    "sorcerer": ["arcane", "divine", "occult", "primal"], "witch": ["arcane", "divine", "occult", "primal"],
                    "summoner": ["arcane", "divine", "occult", "primal"]}
TRAD_SLUG = {"arcane": "lista-arcana", "divine": "lista-divina", "occult": "lista-ocultista", "primal": "lista-primigenia"}
ELEMENTAL_SLUG = "lista-elemental"
CORE_BESTIARIES = {"pathfinder-monster-core", "pathfinder-monster-core-2", "pathfinder-bestiary", "pathfinder-bestiary-2", "pathfinder-bestiary-3"}
NPC_PACKS = {"npc-gallery", "pathfinder-npc-core"}

def fix_names(t, fleshwarp=False):
    return fix_text(t, fleshwarp)

ACTIONS_GLYPH = {"one-action": "◆", "two-actions": "◆◆", "three-actions": "◆◆◆", "reaction": "↺", "free-action": "◇"}
VH_PARENTS = {"aiuvarin": ["elf"], "dromaar": ["orc"]}   # herencias versátiles que también usan las dotes de otra ascendencia
RESERVED_SLUGS = {"index", "aptitudes", "especificos", "dotes", "avance", "especializados"}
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

ES_REPO = "https://codeload.github.com/allnnde/pf2e-esp-translation/tar.gz/main"

def fetch_es(dest):
    """Descarga la traducción de la comunidad (solo lo necesario) y devuelve su ruta."""
    print("Descargando la traducción de la comunidad…")
    with urllib.request.urlopen(ES_REPO, timeout=300) as r:
        data = r.read()
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            rel = m.name.split("/", 1)[-1]
            if m.isfile() and (rel.startswith("translation/es/") or rel == "src/Glosario_Pathfinder.xlsx"):
                out = os.path.join(dest, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, "wb") as f:
                    f.write(tar.extractfile(m).read())
    return dest

def read_xlsx(path):
    """Lee la primera hoja de un .xlsx sin dependencias. Devuelve filas como dict columna->valor."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheet = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
        rows = []
        for row in ET.fromstring(z.read(sheet)).iter(f"{{{ns['m']}}}row"):
            vals = {}
            for c in row.findall("m:c", ns):
                col = re.sub(r"\d", "", c.get("r", ""))
                v = c.find("m:v", ns)
                if c.get("t") == "s" and v is not None:
                    vals[col] = shared[int(v.text)]
                elif c.get("t") == "inlineStr":
                    vals[col] = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
                elif v is not None:
                    vals[col] = v.text
            rows.append(vals)
        return rows

# Notas de legalidad del juego organizado ("PFS Note"): se omiten, el resto del contenido se mantiene
PFS_NOTE = re.compile(r"<p>(?:(?!</p>).)*?<(strong|em)>\s*(?:PFS Note|Nota(?: de)?(?: la)? (?:PFS|SP))\s*:?\s*</\1>.*?</p>", re.S | re.I)
TRAIL_HR = re.compile(r"(?:<p>\s*)?<hr\s*/?>(?:\s*</p>)?\s*$", re.I)

TAGS_UL = re.compile(r'<ul class="tags[^"]*">(.*?)</ul>', re.S)
TAG_LI = re.compile(r'<li class="tag([^"]*)">(.*?)</li>', re.S)

def split_tags(html_text):
    """Separa la lista de etiquetas de Foundry (<ul class="tags">) del texto. Devuelve (texto, [(clases, etiqueta)])."""
    tags = []
    for m in TAGS_UL.finditer(html_text or ""):
        tags += [(c.strip(), re.sub(r"<[^>]+>", "", t).strip()) for c, t in TAG_LI.findall(m.group(1))]
    return TAGS_UL.sub("", html_text or ""), tags

def strip_pfs(text):
    out = PFS_NOTE.sub("", text or "")
    return TRAIL_HR.sub("", out.rstrip()) if out != text else out

# ---------------------------------------------------------------- compañeros animales (data/companions.txt)

RARITIES = {"Uncommon": "uncommon", "Rare": "rare", "Unique": "unique"}
ACTIONS = {"[one-action]": "1", "[two-actions]": "2", "[three-actions]": "3", "[reaction]": "reaction", "[free-action]": "free"}
FIELDS = ("Access", "Size", "Melee", "Ranged", "Hit Points", "Skill", "Senses", "Speed", "Special", "Support Benefit", "Advanced Maneuver")
PFS_RX = re.compile(r"^PFS (Standard|Limited|Restricted)\s*$")


def parse_companions(path):
    lines = [l.rstrip() for l in open(path, encoding="utf-8").read().replace("\r", "").split("\n")]
    # introducción: hasta la primera marca PFS
    first = next(i for i, l in enumerate(lines) if PFS_RX.match(l))
    intro = " ".join(l for l in lines[:first] if l.strip() and not l.startswith(("Click here", "Source", "Companions")))
    blocks, cur = [], None
    for l in lines[first:]:
        if PFS_RX.match(l):
            cur = []
            blocks.append(cur)
        else:
            cur.append(l)
    return intro, [parse_block(b) for b in blocks]


def parse_block(b):
    b = [l for l in b]
    c = {"name": b[0].strip(), "level": None, "legacy": False, "spoiler": False, "rarity": "common", "traits": [], "source": None,
         "description": [], "access": None, "size": None, "melee": [], "ranged": [], "abilities": None, "hp": None, "skill": None,
         "senses": None, "speed": None, "special": [], "support": None, "maneuver": None}
    i = 1
    # líneas previas: nivel, aviso de spoilers, contenido heredado y rasgos
    while i < len(b) and not b[i].startswith("Source "):
        l = b[i].strip()
        if re.fullmatch(r"Level \d+", l):
            c["level"] = int(l.split()[1])
        elif l == "Legacy Content":
            c["legacy"] = True
        elif l.startswith("This Animal Companion may contain spoilers"):
            c["spoiler"] = True
        elif l:
            words = l.split()
            for w in words:
                if w in RARITIES:
                    c["rarity"] = RARITIES[w]
                else:
                    c["traits"].append(w.lower())
        i += 1
    c["source"] = b[i][len("Source "):].strip(); i += 1
    # descripción (hasta el primer campo de estadísticas; se omiten las notas PFS)
    state = "desc"
    cur = c["description"]
    while i < len(b):
        l = b[i]
        key = next((f for f in FIELDS if l.startswith(f + " ") or l == f), None)
        if l.startswith("PFS Note"):
            i += 1
            continue
        if re.match(r"^(Str|Dex) [+-]", l):
            c["abilities"] = {a.split()[0].lower(): int(a.split()[1].replace("−", "-")) for a in l.split(", ")}
            state = "stats"; i += 1; continue
        if key and (state in ("desc", "stats", "special") or key == "Advanced Maneuver"):
            val = l[len(key):].strip()
            if key == "Access": c["access"] = val; state = "stats"
            elif key == "Size": c["size"] = None if val.startswith("(none") else val; state = "stats"
            elif key == "Melee": c["melee"].append(val); state = "stats"
            elif key == "Ranged": c["ranged"].append(val); state = "stats"
            elif key == "Hit Points": c["hp"] = val; state = "stats"
            elif key == "Skill": c["skill"] = val; state = "stats"
            elif key == "Senses": c["senses"] = val; state = "stats"
            elif key == "Speed": c["speed"] = val; state = "stats"
            elif key == "Special": c["special"] = [val]; state = "special"
            elif key == "Support Benefit": c["support"] = [val]; state = "support"
            elif key == "Advanced Maneuver":
                c["maneuver"] = parse_maneuver(b[i + 1:]); break
            i += 1; continue
        if state == "desc":
            if l.strip():
                cur.append(l.strip())
        elif state == "special":
            if l.strip(): c["special"].append(l.strip())
        elif state == "support":
            if l.strip(): c["support"].append(l.strip())
        i += 1
    return c


def parse_maneuver(rest):
    rest = [l for l in rest]
    m = {"name": rest[0].strip(), "actions": None, "traits": [], "source": None, "frequency": None, "requirements": None, "trigger": None, "text": []}
    i = 1
    # (la siguiente línea repite el nombre; a veces con una errata): acciones, rasgos y fuente
    while i < len(rest) and not rest[i].startswith("Source "):
        l = rest[i].strip()
        if l in ACTIONS:
            m["actions"] = ACTIONS[l]
        elif l:
            m["traits"] += [w.lower() for w in l.split()]
        i += 1
    if i < len(rest):
        m["source"] = rest[i][len("Source "):].strip(); i += 1
    for l in rest[i:]:
        s = l.strip()
        if not s or s.startswith("PFS Note"):
            continue
        for k, f in (("Frequency", "frequency"), ("Requirements", "requirements"), ("Trigger", "trigger")):
            if s.startswith(k + " ") and m[f] is None and not m["text"]:
                m[f] = s[len(k) + 1:]; break
        else:
            m["text"].append(s)
    return m


# ---------------------------------------------------------------- familiares (data/familiars.txt)
FAM_ALIGN = {"LG", "NG", "CG", "LN", "N", "CN", "LE", "NE", "CE"}
FAM_PFS = re.compile(r"^PFS (Standard|Limited|Restricted)\s*$")


def parse_familiars(path):
    """Devuelve (grupos de aptitudes, familiares específicos). El archivo mezcla varias páginas de AoN (con sus menús)."""
    L = [l.rstrip() for l in open(path, encoding="utf-8").read().replace("\r", "").split("\n")]
    # --- aptitudes: «Nombre (Libro pg. N): texto»; los bloques son «Familiar Abilities» y «Master Abilities»
    groups, cur = {"familiar": [], "master": []}, None
    for l in L[:140]:
        if l.strip() == "Familiar Abilities" and cur is None and groups["familiar"] == []:
            cur = "familiar"; continue
        if l.strip() == "Master Abilities":
            cur = "master"; continue
        if l.startswith("Archives of Nethys"):
            break
        m = re.match(r"^(.+?) \(([^)]*pg\. \d+)\):", l)
        if m and cur:
            groups[cur].append(m.group(1).strip())
    # --- familiares específicos: cada uno lleva «Source …» y «Required Number of Abilities …» (no todos tienen marca PFS)
    start = next(i for i, l in enumerate(L) if l.startswith("Source Player Core 2 pg. 170") and i > 100)
    R = L[start:]
    firsts = []
    for r, l in enumerate(R):
        if l.startswith("Required Number of Abilities"):
            s = r - 1
            while s >= 0 and not R[s].startswith("Source "):
                s -= 1
            j = s - 1
            if j >= 0 and (_is_traits(R[j]) or R[j].strip() == "Legacy Content") and not FAM_PFS.match(R[j - 1]):
                j -= 1
            if j >= 0 and R[j].strip() == "Legacy Content":
                j -= 1
            if j >= 0 and _is_traits(R[j]) and j >= 1 and R[j - 1].strip() == "Legacy Content":
                j -= 2
            firsts.append(j)
    blocks = []
    for n, a in enumerate(firsts):
        end = firsts[n + 1] if n + 1 < len(firsts) else len(R)
        blocks.append([l for l in R[a:end] if not FAM_PFS.match(l)])
    return groups, [parse_familiar_block(b) for b in blocks]


def _is_action(l):
    return l.strip().startswith("[") and l.strip().endswith("]")


def _is_traits(l):
    s = l.strip()
    return bool(s) and all(re.fullmatch(r"[A-Z][A-Za-z'-]*", w) for w in s.split()) and len(s.split()) <= 10


def parse_familiar_block(b):
    f = {"name": b[0].strip(), "legacy": False, "rarity": "common", "traits": [], "source": None, "access": None, "required": None,
         "granted": None, "description": [], "abilities": []}
    i = 1
    while i < len(b) and not b[i].startswith("Source "):
        l = b[i].strip()
        if l == "Legacy Content":
            f["legacy"] = True
        elif l:
            for w in l.split():
                if w in RARITIES: f["rarity"] = RARITIES[w]
                elif w not in FAM_ALIGN: f["traits"].append(w.lower())
        i += 1
    f["source"] = b[i][len("Source "):].strip(); i += 1
    rest = b[i:]
    # cabecera: acceso, número de aptitudes requeridas, aptitudes concedidas
    j = 0
    while j < len(rest):
        l = rest[j]
        if l.startswith("Access "): f["access"] = l[7:].strip()
        elif l.startswith("Required Number of Abilities"): f["required"] = l[len("Required Number of Abilities"):].strip()
        elif l.startswith("Granted Abilities"): f["granted"] = l[len("Granted Abilities"):].strip(); j += 1; break
        elif l.strip() and f["required"] is not None: break
        j += 1
    rest = rest[j:]
    # localiza las aptitudes propias: cada una termina en una línea «Source …» precedida por nombre [+ acciones] [+ rasgos]
    starts = []
    for k, l in enumerate(rest):
        if l.startswith("Source "):
            t = k - 1
            tr = acts = None
            if t >= 0 and _is_traits(rest[t]) and not (t >= 1 and _is_action(rest[t - 1])) and (t < 1 or rest[t - 1].strip().endswith((".", ":")) or not rest[t - 1].strip()):
                name_i = t          # solo nombre (parece rasgo, pero va seguido de Source)
            else:
                if t >= 0 and _is_traits(rest[t]) and t >= 1 and (_is_action(rest[t - 1]) or True):
                    tr = rest[t].strip(); t -= 1
                if t >= 0 and _is_action(rest[t]):
                    acts = rest[t].strip(); t -= 1
                name_i = t
            starts.append((name_i, k, acts, tr))
    first = starts[0][0] if starts else len(rest)
    f["description"] = [x.strip() for x in rest[:first] if x.strip()]
    for n, (name_i, k, acts, tr) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(rest)
        a = {"name": rest[name_i].strip(), "actions": ACTIONS.get(acts) if acts else None, "traits": [w.lower() for w in (tr or "").split()],
             "source": rest[k][len("Source "):].strip(), "text": [x.strip() for x in rest[k + 1:end] if x.strip()]}
        f["abilities"].append(a)
    return f


EN_W = set("the and of you your to is with that for are an on as or by this from can be it its which when".split())
ES_W = set("el la los las de del que y en tu tus un una por con para es se al lo su sus como si o".split())

def is_spanish(html_text):
    words = re.findall(r"[a-záéíóúñü]+", re.sub(r"<[^>]+>|@\w+\[[^\]]*\]", " ", html_text or "").lower())
    en = sum(w in EN_W for w in words); es = sum(w in ES_W for w in words)
    return es >= en or len(words) < 4

def _merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _merge(a[k], v)
        else:
            a[k] = v

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default

class I18n:
    def __init__(self, es_dir=None, en_lang=None):
        # Única fuente de términos: el proyecto de traducción de la comunidad
        self.variants = defaultdict(lambda: defaultdict(float))   # inglés (minúsculas) -> {variante española: peso}
        self.en_display, self.cats, self.used = {}, defaultdict(set), set()
        self.traits = load_json(os.path.join(I18N, "traits.json"), {})
        self.content = {}
        for f in glob.glob(os.path.join(I18N, "content", "*.json")):
            self.content[os.path.basename(f)[:-5]] = load_json(f, {})
        # Traducción de la comunidad (github.com/allnnde/pf2e-esp-translation, licencia ORC)
        self.babele, self.lang_es, self.dictionary, self.community, self.pack_label = {}, {}, {}, [], {}
        if es_dir:
            base = os.path.join(es_dir, "translation", "es")
            for f in glob.glob(os.path.join(base, "compendium", "*.json")) + glob.glob(os.path.join(base, "modules", "compendium", "*.json")):
                pack = os.path.basename(f)[:-5]
                pack = pack[5:] if pack.startswith("pf2e.") else pack
                self.babele.setdefault(pack, {}).update((load_json(f, {}) or {}).get("entries", {}))
            for f in ("es.json", "re-es.json", "action-es.json"):
                _merge(self.lang_es, load_json(os.path.join(base, f), {}))
            self.pack_label = {}
            for f in glob.glob(os.path.join(base, "compendium", "*.json")):
                lab = ((load_json(f, {}) or {}).get("label") or "").strip()
                if lab:
                    self.pack_label[os.path.basename(f)[5:-5]] = lab
            self.dictionary = {k: {a.lower(): b for a, b in v.items()} for k, v in (load_json(os.path.join(base, "dictionary.json"), {}) or {}).items()}
            try:
                for row in read_xlsx(os.path.join(es_dir, "src", "Glosario_Pathfinder.xlsx"))[1:]:
                    if row.get("A") and row.get("B"):
                        self.community.append((row["A"].strip(), row["B"].strip(), (row.get("D") or "").strip("[]").replace("]|[", ", ")))
            except Exception as ex:
                print("Glosario de la comunidad no cargado:", ex)
        self._build_variants(en_lang or {})
        # Traducciones corregidas a mano (tienen prioridad sobre el texto de la comunidad): clave «compendio:Nombre en inglés»
        self.overrides = {}
        for f in sorted(glob.glob(os.path.join(HERE, "data", "es-overrides", "*.json"))):
            self.overrides.update(load_json(f, {}) or {})
        self.trait_es = {k[5:]: v for k, v in (self.lang_es.get("PF2E") or {}).items() if k.startswith("Trait") and isinstance(v, str) and not k.startswith("TraitDescription")}
        self.trait_desc_es = {k[16:]: v for k, v in (self.lang_es.get("PF2E") or {}).items() if k.startswith("TraitDescription") and isinstance(v, str)}
        self.trait_desc_es.update(TRAIT_DESC_OVERRIDES)

    def _add(self, en, es, weight, cat):
        en, es = (en or "").strip(), (es or "").strip()
        if not en or not es or len(en) > 80:
            return
        k = en.lower()
        if k not in self.en_display or (self.en_display[k] == k and en != k):
            self.en_display[k] = en  # preferimos la forma con mayúsculas
        self.variants[k][es] += weight
        if cat:
            cat = re.split(r"[|/,]", cat)[0].strip(" []")
            cat = "Otros términos" if not cat or cat.lower() == "sin identificar" else cat[:1].upper() + cat[1:]
            self.cats[k].add(cat)

    def _build_variants(self, en_lang):
        # 1) glosario de la comunidad
        for en, es, cat in self.community:
            for v in re.split(r"\s*[;|]\s*", es):
                self._add(en, v, 10, cat or "Glosario de la comunidad")
        # 2) nombres de los compendios de reglas
        for pack, cat in (("conditionitems", "Condiciones"), ("actionspf2e", "Acciones"), ("classes", "Clases"), ("ancestries", "Ascendencias"),
                          ("heritages", "Herencias"), ("bestiary-ability-glossary-srd", "Habilidades de criaturas"), ("classfeatures", None),
                          ("ancestryfeatures", None), ("familiar-abilities", None)):
            for en, v in self.babele.get(pack, {}).items():
                if isinstance(v, dict) and v.get("name") and not v["name"].startswith("<"):
                    self._add(en, v["name"], 100, cat)
        # 3) traducción de la interfaz de Foundry (mismas claves en inglés y en español)
        rules = re.compile(r"^PF2E\.(ProficiencyLevel|Skill|Ability|Attribute|Saves?|ActorSize|Damage|Condition|Rarity|Tradition|MagicTradition|"
                           r"Weapon|Armor|Sense|Speed|Movement|PreparationType|Item\.Deity|Actions?\b|NPC\.(Attack|Abilities)|HitPoints|ArmorClass|Perception)")
        def walk(a, b, path):
            for k, v in a.items():
                if k not in b:
                    continue
                q = f"{path}.{k}" if path else k
                if isinstance(v, dict) and isinstance(b[k], dict):
                    walk(v, b[k], q)
                elif isinstance(v, str) and isinstance(b[k], str) and len(v.split()) <= 5 and not re.search(r"[{<%\[]", v + b[k]):
                    self._add(v, b[k], 1, "Términos de reglas de Foundry" if rules.match(q) and v.lower() != b[k].lower() else None)
        walk(en_lang, self.lang_es, "")
        for en, es in WIKI_TERMS.items():
            self._add(en, es, 10000, None)
        # nombres de compendios y de diarios
        for pack, lab in self.pack_label.items():
            self._add(pack, lab, 0, None)
        for en, v in (self.babele.get("journals") or {}).items():
            if isinstance(v, dict) and v.get("name"):
                self._add(en, v["name"], 100, None)
        # expresión que la comunidad usa en sus textos (diario «Ancestries», herencias)
        if self.babele:
            self._add("Versatile Heritages", "Herencias versátiles", 1, None)

    def term(self, en, fallback=None):
        """Traducción preferida de un término de reglas en inglés (de la comunidad)."""
        if not en:
            return en
        k = str(en).strip().lower()
        v = self.variants.get(k)
        if not v:
            return fallback if fallback is not None else en
        self.used.add(k)
        best = max(v.items(), key=lambda kv: (kv[1], kv[0][:1].isupper() == str(en)[:1].isupper()))[0]
        return best[:1].upper() + best[1:] if str(en)[:1].isupper() else best

    def all_variants(self, k):
        seen, out = set(), []
        for es, _ in sorted(self.variants[k].items(), key=lambda kv: -kv[1]):
            if es.lower() not in seen:
                seen.add(es.lower()); out.append(es)
        return out

    def localize(self, key):
        cur = self.lang_es
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return None
            cur = cur[part]
        return cur if isinstance(cur, str) else None

    def dict_value(self, cat, v):
        return self.dictionary.get(cat, {}).get(str(v).strip().lower())

    def entry(self, pack, _id):
        return self.content.get(pack, {}).get(_id)

# ---------------------------------------------------------------- carga de datos
class Data:
    def __init__(self, src):
        self.src = src
        sysjson = load_json(os.path.join(src, "system.pf2e.json")) or load_json(os.path.join(src, "static", "system.json"))
        self.pack_name = {os.path.basename(p["path"]): p["name"] for p in sysjson["packs"]}
        self.pack_label_en = {p["name"]: re.sub(r"\s*\(.*\)$", "", p.get("label", "")) for p in sysjson["packs"]}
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

    def doc_of(self, pack, _id):
        if not hasattr(self, "_docs"):
            self._docs = {}
        if pack not in self._docs:
            folder = next((f for f, n in self.pack_name.items() if n == pack), None)
            self._docs[pack] = {d["_id"]: d for d in self.docs(folder)} if folder else {}
        return self._docs[pack].get(_id)

    def bestiary_folders(self):
        root = os.path.dirname(self.pack_dir("classes"))
        out = []
        for name in sorted(os.listdir(root)):
            if self.pack_type.get(name) == "Actor" and name not in ("iconics", "paizo-pregens", "vehicles"):
                out.append(name)
        return out

# ---------------------------------------------------------------- wiki
LABEL_EN = {'Rareza': 'Rarity', 'Alcance de tiro': 'Range', 'Arma favorita': 'Favored Weapon(s)', 'Ascendencia': 'Ancestry', 'Ataques': 'Attacks', 'Atributo clave': 'Key Attribute', 'Atributos': 'Attribute', 'Bon. CA': 'AC Bonus', 'Categoría': 'Category', 'Conjuros de clérigo': 'Cleric Spells', 'Coste': 'Cost', 'Daño': 'Damage', 'Defectos': 'Flaws', 'Defensa': 'Defense', 'Defensas': 'Defenses', 'Desencadenante': 'Trigger', 'Distancia': 'Range', 'Dominios': 'Domains', 'Dote': 'Feat', 'Duración': 'Duration', 'Dureza': 'Hardness', 'Frecuencia': 'Frequency', 'Fuente divina': 'Divine Font', 'Fuerza': 'Strength', 'Grupo': 'Group', 'Habilidad': 'Skill', 'Habilidades': 'Skills', 'Idiomas': 'Languages', 'Impedimenta': 'Bulk', 'Lanzamiento': 'Cast', 'Mejoras': 'Boosts', 'Nivel': 'Level', 'Objetivos': 'Targets', 'PG por nivel': 'Hit Points', 'PG': 'HP', 'Pen. velocidad': 'Speed Penalty', 'Penalizador': 'Check Penalty', 'Percepción': 'Perception', 'Precio': 'Price', 'Prerrequisitos': 'Prerequisites', 'Rango': 'Rank', 'Requisitos': 'Requirements', 'Salvaciones': 'Saves', 'Tamaño': 'Size', 'Tope Des': 'Dex Modifier Cap', 'Tradiciones': 'Traditions', 'Uso': 'Usage', 'Velocidad': 'Speed', 'Visión': 'Vision', 'Área': 'Area', 'Fuente': 'Publication', 'CA': 'AC', 'Sigilo': 'Stealth', 'Inmunidades': 'Immunities', 'Debilidades': 'Weaknesses', 'Resistencias': 'Resistances', 'Desactivar': 'Disable', 'Rutina': 'Routine', 'Reinicio': 'Reset', 'Cuerpo a cuerpo': 'Melee', 'A distancia': 'Ranged', 'Trucos': 'Cantrips', 'Rasgos': 'Traits'}

class Wiki:
    def __init__(self, data, i18n, out):
        self.d, self.t, self.out = data, i18n, out
        self.entries = []            # dicts con: section, slug, doc, pack, kind
        self.by_uuid = {}            # "pack:id" / "pack:name" -> entry
        self.journal_pages = {}      # "entryId:pageId" / pageId -> entry
        self.untranslated = 0
        self.notes = load_json(os.path.join(HERE, "data", "category-notes.json"), {}) or {}
        self.comp_options = {}

    # ---------- traducción
    def L(self, label_es):
        """Etiqueta de reglas: se busca su término inglés en las fuentes de la comunidad."""
        en = LABEL_EN.get(label_es, label_es)
        return self.t.term(en, label_es)

    def bab(self, e, doc=None):
        b = self._bab(e, doc)
        ov = self.t.overrides.get(f'{"journals" if (doc or e["doc"]).get("type") == "journal" else e["pack"]}:{(doc or e["doc"])["name"]}')
        return dict(b, **ov) if ov else b

    def _bab(self, e, doc=None):
        """Entrada de la traducción de la comunidad, normalizada a {name, description, ...}."""
        doc = doc or e["doc"]
        if doc.get("type") == "journal":
            j = self.t.babele.get("journals", {}).get(doc.get("_jname") or "", {})
            p = (j.get("pages") or {}).get(doc["name"])
            return {"name": p.get("name"), "description": p.get("text")} if p else {}
        b = self.t.babele.get(e["pack"], {}).get(doc["name"])
        if not b and doc.get("type") in ("npc", "hazard"):
            # la misma criatura suele estar traducida en otro bestiario (p. ej. el Manual de monstruos)
            b = next((v[doc["name"]] for k, v in self.t.babele.items() if doc["name"] in v and ("bestiary" in k or "core" in k or k == "hazards")), None)
        b = dict(b or {})
        if doc.get("type") == "npc" and b.get("publicNotes"):
            b["description"] = b["publicNotes"]
        return b

    def in_fleshwarp(self, e):
        d = e["doc"]
        return d.get("name") == "Fleshwarp" or "fleshwarp" in ((d.get("system") or {}).get("traits") or {}).get("value", []) \
            or ((d.get("system") or {}).get("ancestry") or {}).get("slug") == "fleshwarp"

    def tr_name(self, e):
        if e["section"] == "ascendencias" and e["doc"]["name"] in NAME_OVERRIDES:
            return NAME_OVERRIDES[e["doc"]["name"]]
        fw = self.in_fleshwarp(e)
        if e["doc"].get("type") in ("companion", "familiar"):
            n = (e["doc"]["system"].get("_name_es") or "").strip()
            return fix_names(n[:1].upper() + n[1:]) if n else e["doc"]["name"]
        c = self.t.entry(e["pack"], e["doc"]["_id"])
        if c and c.get("name"):
            return c["name"]
        b = (self.bab(e).get("name") or "").strip()
        if b and not b.startswith("<"):
            return fix_names(b[:1].upper() + b[1:], fw)
        return fix_names(self.t.term(e["doc"]["name"].strip()), fw)

    def tr_desc(self, e, raw):
        c = self.t.entry(e["pack"], e["doc"]["_id"])
        if c and c.get("description"):
            return c["description"], True
        b = self.bab(e).get("description")
        if b and is_spanish(b):
            return b, True
        keys = re.findall(r"@Localize\[([^\]]+)\]", raw)
        if keys and all(self.t.localize(k) for k in keys) and not re.sub(r"<[^>]+>|@Localize\[[^\]]+\]", "", raw).strip():
            return raw, True  # texto que Foundry ya trae traducido en los archivos de idioma
        return raw, not raw.strip()

    def item_tr(self, e, item):
        """Traducción de un objeto incrustado en una criatura (acciones, Golpes, conjuros...)."""
        c = self.t.entry(e["pack"], f'{e["doc"]["_id"]}.{item["_id"]}')
        if c and c.get("description"):
            return c
        kind = {"melee": "strike-ranged" if any(t.startswith("range") for t in ((item["system"].get("traits") or {}).get("value") or [])) else "strike-melee"}.get(item["type"], item["type"])
        its = self.bab(e).get("items")
        b = (its.get(f'{kind}->{item["name"]}') if isinstance(its, dict) else None) or {}
        if not isinstance(b, dict):
            b = {}
        if str(b.get("name", "")).startswith("<Compendium>"):
            # la habilidad reutiliza el texto de una entrada del glosario de habilidades de monstruos
            m = re.search(r"Compendium\.pf2e\.([^.]+)\.Item\.([A-Za-z0-9]+)", b["name"])
            ref = self.d.doc_of(m.group(1), m.group(2)) if m else None
            out = {}
            if ref:
                rb = self.t.babele.get(m.group(1), {}).get(ref["name"]) or {}
                ref_desc = (ref["system"].get("description") or {}).get("value", "")
                own_desc = (item["system"].get("description") or {}).get("value", "")
                if not own_desc.strip() or own_desc.strip() == ref_desc.strip():
                    out["description"] = rb.get("description")
                if item["name"].lower().startswith(ref["name"].lower()):
                    es = rb.get("name") or self.t.term(ref["name"])
                    rest = item["name"][len(ref["name"]):].strip()
                    out["name"] = es + (" " + self.units(rest) if rest else "")
            b = out
        if not b and item["type"] == "action":
            for pk in ("bestiary-ability-glossary-srd", "bestiary-family-ability-glossary"):
                g = self.t.babele.get(pk, {}).get(item["name"])
                if g:
                    b = dict(g)
                    src = (item.get("_stats") or {}).get("compendiumSource") or ""
                    if pk not in src:  # solo reutilizamos la descripción si la habilidad procede de ese glosario
                        b.pop("description", None)
                    break
        if not b.get("name"):
            b = dict(b, name=self.t.term(item["name"]))
        return b

    def trait(self, slug):
        key = pascal(slug)
        t = self.t.traits.get(slug, {})
        en = self.d.trait_label.get(key, slug.replace("-", " ").title())
        if slug == "legacy":
            return self.t.term("Legacy", "Legado")
        if slug in TRAIT_OVERRIDES:
            return TRAIT_OVERRIDES[slug]
        out = fix_names(t.get("name") or self.t.trait_es.get(key) or self.t.term(en))
        return out[:1].upper() + out[1:]

    # ---------- registro
    def collect(self):
        sec_titles = {}
        for slug, title, folders, types in SECTIONS:
            sec_titles[slug] = self.section_title(slug, folders, title)
            if folders == "BESTIARY":
                folders = self.d.bestiary_folders()
            for folder in folders:
                pack = self.d.pack_name.get(folder, folder)
                for doc in self.d.docs(folder):
                    if types and doc.get("type") not in types:
                        continue
                    sec = "herencias-versatiles" if folder == "heritages" and not (doc.get("system") or {}).get("ancestry") else slug
                    self.add(sec, doc, pack, folder)
        sec_titles["herencias-versatiles"] = self.t.term("Versatile Heritages", "Herencias versátiles")
        self.load_companions(sec_titles)
        jdir = self.d.pack_dir("journals")
        for jf in sorted(glob.glob(os.path.join(jdir, "*.json"))):
            base = os.path.basename(jf)[:-5]
            j = load_json(jf)
            for p in j.get("pages", []):
                if p.get("type") != "text" or p.get("name", "").strip().lower() == "index":
                    continue
                doc = {"_id": p["_id"], "name": p["name"], "type": "journal",
                       "system": {"description": {"value": (p.get("text") or {}).get("content") or ""}}, "_journal": base, "_jname": j.get("name")}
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
                sec_titles[sec] = self.section_title(sec, None, title)
                e = self.add(sec, doc, "journals", "journals")
                self.journal_pages[f"{j['_id']}:{p['_id']}"] = e
                self.journal_pages[p["_id"]] = e
        self.sec_titles = sec_titles

    def section_en(self, slug):
        """Nombre original en inglés de cada categoría."""
        fixed = {"bestiario": "Bestiaries", "herencias-versatiles": "Versatile Heritages", "companeros": "Companions", "familiares": "Familiars",
                 "rasgos": "Traits", "glosario": "Glossary", "buscar": "Search", "peligros": "Hazards"}
        if slug in fixed:
            return fixed[slug]
        for sl, _, folders, _ in SECTIONS:
            if sl == slug and isinstance(folders, list) and folders:
                return self.d.pack_label_en.get(self.d.pack_name.get(folders[0], folders[0])) or SECTION_EN.get(slug, "")
        return SECTION_EN.get(slug, "")

    def load_companions(self, sec_titles):
        path = os.path.join(HERE, "data", "companions.txt")
        if not os.path.exists(path):
            return
        sec_titles["companeros"] = "Compañeros"
        self.companion_intro, comps = parse_companions(path)
        AC = self.t.babele.get("pf2e-animal-companions.AC-Ancestries-and-Class", {})
        for c in comps:
            m = AC.get(c["name"]) or {}
            body = m.get("description") or ""
            es_ok = bool(body) and is_spanish(body)
            pubtitle = re.sub(r"\s+pg\.\s*\d+.*$", "", c["source"])
            page = re.search(r"pg\.\s*(\d+)", c["source"])
            doc = {"_id": slugify(c["name"]), "name": c["name"], "type": "companion",
                   "system": {"traits": {"rarity": c["rarity"], "value": [t for t in c["traits"]]}, "description": {"value": ""},
                              "publication": {"title": pubtitle, "remaster": not c["legacy"]}, "_c": c, "_page": page.group(1) if page else None,
                              "_body": body if es_ok else "", "_name_es": (m.get("name") or "").strip() if es_ok or m.get("name") else ""},
                   "_ok": es_ok}
            if c["level"] is not None:
                doc["system"]["level"] = {"value": c["level"]}
            first = re.match(r"<p>(.*?)</p>", body, re.S) if es_ok else None
            doc["system"]["description"]["value"] = f"<p>{first.group(1)}</p>" if first else "".join(f"<p>{esc(x)}</p>" for x in c["description"])
            self.add("companeros", doc, "companions", "companions")
        opts = load_json(os.path.join(HERE, "data", "companion-options.json"), {}) or {}
        self.comp_options = opts
        for x in opts.get("extras", []):
            m = AC.get(x["name"]) or {}
            pubtitle = re.sub(r"\s+pg\.\s*\d+.*$", "", x["source"]); page = re.search(r"pg\.\s*(\d+)", x["source"])
            c = {"extra": True, "name": x["name"], "level": None, "legacy": x["legacy"], "spoiler": False, "rarity": x["rarity"], "traits": x["traits"],
                 "source": x["source"], "base": x["base"], "immunities": x["immunities"], "weaknesses": x["weaknesses"], "abilities": x["abilities"]}
            doc = {"_id": slugify(x["name"]), "name": x["name"], "type": "companion",
                   "system": {"traits": {"rarity": x["rarity"], "value": list(x["traits"])}, "publication": {"title": pubtitle, "remaster": not x["legacy"]},
                              "description": {"value": f"<p>{esc(x['abilities'][0]['text'])}</p>"}, "_c": c, "_page": page.group(1) if page else None,
                              "_body": "", "_name_es": (m.get("name") or "").strip()}, "_ok": False}
            self.add("companeros", doc, "companions", "companions")
        self.load_familiars(sec_titles)

    def fam_name_es(self, en):
        """Nombre en español de un familiar específico: el que ya use la comunidad para esa criatura; si no, el inglés."""
        for pk in ("pathfinder-monster-core", "pathfinder-monster-core-2", "pathfinder-bestiary", "pathfinder-bestiary-2", "pathfinder-bestiary-3",
                   "book-of-the-dead-bestiary", "ancestries", "heritages"):
            v = self.t.babele.get(pk, {}).get(en)
            if isinstance(v, dict) and (v.get("name") or "").strip() and not v["name"].startswith("<"):
                return v["name"].strip()[:1].upper() + v["name"].strip()[1:]
        for pk, packv in self.t.babele.items():
            v = packv.get(en) if isinstance(packv, dict) else None
            if isinstance(v, dict) and (v.get("name") or "").strip() and not v["name"].startswith("<") and "bestiary" in pk:
                return v["name"].strip()[:1].upper() + v["name"].strip()[1:]
        return en

    def load_familiars(self, sec_titles):
        path = os.path.join(HERE, "data", "familiars.txt")
        sec_titles["familiares"] = "Familiares"
        self.fam_groups, self.fam_specific_intro, self.fam_intro = {"familiar": [], "master": []}, [], []
        if not os.path.exists(path):
            return
        lines = [l.rstrip() for l in open(path, encoding="utf-8").read().replace("\r", "").split("\n")]
        i = next((k for k, l in enumerate(lines) if l.startswith("Familiars are mystically bonded")), None)
        if i is not None:
            self.fam_intro = [lines[i].strip()]
            src = lines[i - 1][7:].strip() if lines[i - 1].startswith("Source ") else "Player Core pg. 212"
            self.notes["familiares"] = {"source": src, "text": self.fam_intro}
        j = next((k for k, l in enumerate(lines) if l.startswith("Source Player Core 2 pg. 170") and k > 100), None)
        if j is not None:
            for l in lines[j + 1:]:
                if FAM_PFS.match(l):
                    break
                if l.strip():
                    self.fam_specific_intro.append(l.strip())
            self.notes["especificos"] = {"source": "Player Core 2 pg. 170", "text": self.fam_specific_intro}
        self.fam_groups, specifics = parse_familiars(path)
        for f in specifics:
            pubtitle = re.sub(r"\s+pg\.\s*\d+.*$", "", f["source"]); page = re.search(r"pg\.\s*(\d+)", f["source"])
            doc = {"_id": slugify(f["name"]), "name": f["name"], "type": "familiar",
                   "system": {"traits": {"rarity": f["rarity"], "value": list(f["traits"])}, "publication": {"title": pubtitle, "remaster": not f["legacy"]},
                              "description": {"value": "".join(f"<p>{esc(x)}</p>" for x in f["description"][:1])}, "_f": f,
                              "_page": page.group(1) if page else None, "_name_es": self.fam_name_es(f["name"])}, "_ok": False}
            self.add("familiares", doc, "familiars", "familiars")

    def section_title(self, slug, folders, fallback):
        if slug in ("trasfondos", "reglas"):
            return self.t.term(SECTION_EN[slug])
        if slug == "bestiario":
            return self.t.term("Bestiaries", fallback)
        if isinstance(folders, list) and folders:
            lab = self.t.pack_label.get(self.d.pack_name.get(folders[0], folders[0]))
            if lab:
                return lab
        return self.t.term(SECTION_EN.get(slug, fallback), fallback)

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
            s = base if base not in used[e["section"]] and base not in RESERVED_SLUGS else f"{base}-{e['doc']['_id'][:5].lower()}"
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
        text = self.fix_ellipsis_lists(fix_text(strip_pfs(text), getattr(self, "_fw", False)))
        text = re.sub(r'<span class="pf2-icon">([123rf])</span>', lambda m: {"1": "◆", "2": "◆◆", "3": "◆◆◆", "r": "↺", "f": "◇"}[m.group(1)], text)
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
            if label and e and label.strip().lower() == e["doc"]["name"].strip().lower():
                label = None  # etiqueta = nombre inglés del destino: usamos su nombre en español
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
            return self.enrich(self.t.localize(inner) or self.d.localize(inner) or "", depth + 1)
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

    def units(self, v, cat=None):
        v = str(v)
        for c in ([cat] if cat else []) + ["duration", "range", "time"]:
            hit = self.t.dict_value(c, v)
            if hit:
                return hit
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
        pub = s.get("publication") or (s.get("details") or {}).get("publication") or {}
        if pub.get("remaster") is False:
            out.append(f'<a class="trait r-legacy" href="{{ROOT}}rasgos/index.html#legacy" title="Contenido anterior al Remaster">{esc(self.trait("legacy"))}</a>')
        return f'<div class="traits">{"".join(out)}</div>' if out else ""

    def price(self, s):
        p = ((s.get("price") or {}).get("value")) or {}
        unit = {"pp": "ppt", "gp": "po", "sp": "pp", "cp": "pc"}
        return " ".join(f"{v} {unit[k]}" for k, v in p.items() if k in unit and v)

    def meta(self, e):
        s, typ, rows = e["doc"].get("system", {}), e["doc"].get("type"), []
        def row(k, v):
            if v not in (None, "", [], {}):
                rows.append((self.L(k), v))
        lvl = (s.get("level") or {}).get("value")
        attr = lambda x: self.t.term({"str": "Strength", "dex": "Dexterity", "con": "Constitution", "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma"}.get(x, x))
        boosts = lambda b: "; ".join(" o ".join(attr(a) for a in v.get("value", [])) if len(v.get("value", [])) < 6 else self.t.term("Free") for v in (b or {}).values() if v.get("value"))
        if typ == "feat":
            row("Nivel", lvl); row("Categoría", self.t.term({"ancestry": "Ancestry Feat", "class": "Class Feat", "skill": "Skill Feat", "general": "General Feat"}.get(s.get("category"), str(s.get("category", "")).title())))
            row("Prerrequisitos", self.prereq_html(e))
        if typ in ("feat", "action"):
            row("Frecuencia", (s.get("frequency") or {}).get("max") and f'{s["frequency"]["max"]} / {self.units(s["frequency"].get("per", ""))}')
            row("Desencadenante", self.enrich((s.get("trigger") or {}).get("value", "") if isinstance(s.get("trigger"), dict) else ""))
            row("Requisitos", self.enrich((s.get("requirements") or {}).get("value", "") if isinstance(s.get("requirements"), dict) else ""))
        if typ == "spell":
            tr = s.get("traits") or {}
            cantrip = "cantrip" in (tr.get("value") or [])
            row("Rango", f'{self.t.term("Cantrip")} {lvl}' if cantrip else lvl)
            row("Tradiciones", ", ".join(self.t.term(x.title()) for x in tr.get("traditions") or []))
            row("Lanzamiento", self.actions_glyph(s)); bs = self.bab(e)
            row("Distancia", bs.get("range") or self.units((s.get("range") or {}).get("value", ""), "range"))
            a = s.get("area")
            if a: row("Área", f'{self.t.term(str(a.get("type", "")).title()).lower()} de {a.get("value")} pies')
            row("Objetivos", bs.get("target") or self.units((s.get("target") or {}).get("value", "")))
            d = s.get("defense")
            if d and d.get("save"):
                row("Defensa", ("salvación básica de " if d["save"].get("basic") else "") + self.t.term(d["save"].get("statistic", "").title()))
            du = s.get("duration") or {}
            row("Duración", ("mantenido, " if du.get("sustained") else "") + (bs.get("duration") or self.units(du.get("value", ""), "duration")))
            row("Coste", bs.get("cost")); row("Requisitos", bs.get("requirements") if isinstance(bs.get("requirements"), str) else None)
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
            ranks = [self.t.localize(f"PF2E.ProficiencyLevel{i}") or r for i, r in enumerate(["Untrained", "Trained", "Expert", "Master", "Legendary"])]
            row("Percepción", ranks[s.get("perception", 0)])
            sv = s.get("savingThrows") or {}
            row("Salvaciones", ", ".join(f'{self.t.term(k.title())}: {ranks[v]}' for k, v in sv.items()))
            ts = s.get("trainedSkills") or {}
            row("Habilidades", ", ".join(self.t.term(x.title()) for x in ts.get("value", [])) + f' + {ts.get("additional", 0)} + Int')
            lab = {k: self.t.term(v).lower() for k, v in {"simple": "Simple Weapons", "martial": "Martial Weapons", "advanced": "Advanced Weapons",
                   "unarmed": "Unarmed Attacks", "unarmored": "Unarmored Defense", "light": "Light Armor", "medium": "Medium Armor", "heavy": "Heavy Armor"}.items()}
            row("Ataques", ", ".join(f'{lab.get(k, k)}: {ranks[v].lower()}' for k, v in (s.get("attacks") or {}).items() if isinstance(v, int) and v))
            row("Defensas", ", ".join(f'{lab.get(k, k)}: {ranks[v].lower()}' for k, v in (s.get("defenses") or {}).items() if v))
        if typ == "deity":
            row("Fuente divina", ", ".join({"heal": "curar", "harm": "dañar"}.get(x, x) for x in s.get("font") or []))
            row("Atributos", " o ".join(attr(a) for a in s.get("attribute") or []))
            row("Habilidad", ", ".join(self.t.term(x.title()) for x in s.get("skill") or []))
            row("Arma favorita", ", ".join(s.get("weapons") or []))
            dm = s.get("domains") or {}
            row(self.t.localize("PF2E.Item.Deity.Domains.Primary") or "Dominios", ", ".join(x.title() for x in dm.get("primary", [])) + ((" (alternativos: " + ", ".join(x.title() for x in dm.get("alternate", [])) + ")") if dm.get("alternate") else ""))
            row("Conjuros de clérigo", "; ".join(f"{k}: {self.link_by({'uuid': v})}" for k, v in (s.get("spells") or {}).items()))
        if e.get("dedication"):
            ded = e["dedication"]
            row("Prerrequisitos", self.prereq_html(ded))
            rows.append((self.t.term("Dedication"), self.link(ded)))
        pub = (s.get("publication") or s.get("details", {}).get("publication") or {}).get("title")
        if pub:
            rows.insert(0, (self.L("Fuente"), f'<i class="srcv">{esc(self.t.dict_value("source", pub) or pub)}</i>'))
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
        L, bs = [], self.bab(e)
        per = s.get("perception") or {}
        senses = ", ".join(self.t.term(x.get("type", "").replace("-", " ").title()) + (f" ({self.t.term(x['acuity'].title()).lower()}) {x['range']} pies" if x.get("range") else "") for x in per.get("senses") or [])
        if "mod" in per:
            senses = ", ".join(x for x in (senses, bs.get("senses")) if x)
            L.append(f"<p><b>{self.L('Percepción')}</b> {sgn(per['mod'])}{'; ' + esc(senses) if senses else ''}</p>")
        langs = (s.get("details") or {}).get("languages") or {}
        if langs.get("value"):
            L.append(f"<p><b>{self.L('Idiomas')}</b> {esc(', '.join(x.title() for x in langs['value']))}{'; ' + esc(bs.get('languages') or langs.get('details')) if langs.get('details') else ''}</p>")
        sk = [f"{self.t.term(k.title())} {sgn(v.get('base', 0))}" for k, v in (s.get("skills") or {}).items()]
        sk += [f"{self.item_tr(e, i).get('name') or i['name']} {sgn(i['system'].get('mod', {}).get('value', 0))}" for i in items if i["type"] == "lore"]
        if sk:
            L.append(f"<p><b>{self.L('Habilidades')}</b> {esc(', '.join(sk))}</p>")
        ab = s.get("abilities") or {}
        if ab:
            L.append("<p>" + ", ".join(f"<b>{self.t.term(k.title())}</b> {sgn(ab[k].get('mod', 0))}" for k in ("str", "dex", "con", "int", "wis", "cha") if k in ab) + "</p>")
        L.append("<hr>")
        sv = s.get("saves") or {}
        if (a.get("ac") or {}).get("value") is not None:
            L.append(f"<p><b>{self.L('CA')}</b> {a['ac']['value']}{' ' + esc(bs['acDetails']) if bs.get('acDetails') else ''}; " + "; ".join(f"<b>{self.t.term(k.title())}</b> {sgn(v.get('value', 0))}" for k, v in sv.items()) +
                     (f"; {esc(bs.get('saveDetails') or a['allSaves']['value'])}" if (a.get("allSaves") or {}).get("value") else "") + "</p>")
        hp = a.get("hp") or {}
        iwr = []
        for key, lab in (("immunities", self.L("Inmunidades")), ("weaknesses", self.L("Debilidades")), ("resistances", self.L("Resistencias"))):
            v = a.get(key) or []
            if v:
                iwr.append(f"<b>{lab}</b> " + esc(", ".join(self.t.term(x.get("type", "").replace("-", " ").title()).lower() + (f" {x['value']}" if x.get("value") else "") for x in v)))
        if hp.get("max"):
            L.append(f"<p><b>{self.L('PG')}</b> {hp['max']}{(' ' + esc(bs.get('hpDetails') or hp['details'])) if hp.get('details') else ''}{'; ' + '; '.join(iwr) if iwr else ''}</p>")
        if (a.get("stealth") or {}).get("value") is not None:
            L.append(f"<div><b>{self.L('Sigilo')}</b> {sgn(a['stealth']['value'])} {self.enrich(bs.get('stealth') or a['stealth'].get('details') or '')}</div>")
        L.append("<hr>")
        sp = a.get("speed") or {}
        if sp.get("value") is not None:
            others = ", ".join(f"{self.t.term(o.get('type', '').title()).lower()} {o.get('value')} pies" for o in sp.get("otherSpeeds") or [])
            L.append(f"<p><b>{self.L('Velocidad')}</b> {sp['value']} pies{', ' + esc(others) if others else ''}{'; ' + esc(bs['speed']) if bs.get('speed') else ''}</p>")
        for i in items:
            si = i.get("system", {})
            if i["type"] == "melee":
                kind = self.L("A distancia") if any(t.startswith("range") for t in (si.get("traits") or {}).get("value", [])) else self.L("Cuerpo a cuerpo")
                dmg = ", ".join(f"{r.get('damage')} {self.t.term(str(r.get('damageType', '')).title()).lower()}" for r in (si.get("damageRolls") or {}).values())
                tr = ", ".join(self.trait(t) for t in (si.get("traits") or {}).get("value", []))
                L.append(f"<p><b>{kind}</b> ◆ {esc(self.item_tr(e, i).get('name') or i['name'])} {sgn((si.get('bonus') or {}).get('value', 0))}{' (' + esc(tr) + ')' if tr else ''}, <b>{self.L('Daño')}</b> {esc(dmg)}</p>")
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
                            rank = self.L("Trucos")
                        spells[rank].append(self.link(target) if target else esc(self.item_tr(e, sp_).get("name") or sp_["name"]))
                order = sorted(spells.items(), key=lambda x: (isinstance(x[0], str), 0 if isinstance(x[0], str) else -int(x[0])))
                body = "; ".join(f"<b>{k if isinstance(k, str) else str(k) + '.º'}</b> {', '.join(v)}" for k, v in order)
                L.append(f"<p><b>{esc(self.item_tr(e, i).get('name') or i['name'])}</b> CD {dc.get('dc', '?')}, ataque {sgn(dc.get('value', 0))}; {body}</p>")
        for i in items:
            if i["type"] == "action":
                si = i["system"]
                c = self.item_tr(e, i)
                en_d = (si.get("description") or {}).get("value", "")
                d = self.enrich(c.get("description") or en_d, 1)
                lang = "" if c.get("description") or not re.sub(r"<[^>]+>", "", en_d).strip() else ' lang="en"'
                L.append(f'<div class="ability"{lang}><b>{esc(c.get("name") or i["name"])}</b> {self.actions_glyph(si)} {self.traits_html(si)}{d}</div>')
        det = s.get("details") or {}
        for k, lab in (("disable", self.L("Desactivar")), ("routine", self.L("Rutina")), ("reset", self.L("Reinicio"))):
            if det.get(k):
                L.append(f"<p><b>{lab}</b></p>{self.enrich(bs.get(k) or det[k])}")
        return '<section class="statblock">' + "".join(L) + "</section>"

    def class_features(self, e):
        s = e["doc"].get("system", {})
        by_lvl = defaultdict(list)
        for it in (s.get("items") or {}).values():
            by_lvl[it.get("level", 1)].append(self.link_by(it))
        if not by_lvl:
            return ""
        rows = "".join(f"<tr><td>{l}</td><td>{', '.join(v)}</td></tr>" for l, v in sorted(by_lvl.items()))
        return self.bar("Progresión", "secbar") + f'<div class="scroll"><table class="list"><thead><tr><th>Nivel</th><th>Rasgos de clase</th></tr></thead><tbody>{rows}</tbody></table></div>'

    # ---------- relaciones (prerrequisitos, herencias, dotes)
    def index_relations(self):
        self.by_en = {}
        for e in self.entries:
            if e["section"] in ("dotes", "herencias", "rasgos-de-clase", "rasgos-de-ascendencia", "ascendencias", "clases", "trasfondos", "deidades"):
                self.by_en.setdefault(e["doc"]["name"].lower(), e)
        self.leads, self.pre_links = defaultdict(list), {}
        for e in self.entries:
            if e["section"] != "dotes":
                continue
            links = {}
            for i, p in enumerate((e["doc"]["system"].get("prerequisites") or {}).get("value", [])):
                txt = (p.get("value") or "").strip().lower()
                t = self.by_en.get(txt) or self.by_en.get(re.sub(r" (heritage|ancestry|background)$", "", txt))
                if t and t is not e:
                    links[i] = t
                    self.leads[id(t)].append(e)
            self.pre_links[id(e)] = links
        self.link_archetypes()
        self.anc_by_slug = {(e["doc"]["system"].get("slug") or slugify(e["doc"]["name"])): e for e in self.entries if e["section"] == "ascendencias"}
        cls_slugs = {e["doc"]["system"].get("slug") or slugify(e["doc"]["name"]) for e in self.entries if e["section"] == "clases"}
        pass
        self.anc_feats, self.cls_feats, self.heritages = defaultdict(list), defaultdict(list), defaultdict(list)
        for e in self.entries:
            s = e["doc"].get("system", {})
            tr = (s.get("traits") or {}).get("value") or []
            if e["section"] == "dotes" and s.get("category") in ("ancestry", "class"):
                for t in tr:
                    (self.anc_feats if s["category"] == "ancestry" else self.cls_feats)[t].append(e)
            if e["section"] == "herencias":
                self.heritages[(s.get("ancestry") or {}).get("slug") or "versatil"].append(e)
        anc = {slugify(e["doc"]["name"]) for e in self.entries if e["section"] == "ascendencias"} | \
              {e["doc"]["system"].get("slug") for e in self.entries if e["section"] == "ascendencias"}
        vh = {slugify(e["doc"]["name"]) for e in self.entries if e["section"] == "herencias-versatiles"}
        self.universal = [e for e in self.entries if e["section"] == "dotes" and e["doc"]["system"].get("category") == "ancestry"
                          and not set((e["doc"]["system"].get("traits") or {}).get("value") or []) & (anc | vh)]

    def link_archetypes(self):
        for e in self.entries:
            if e["section"] != "arquetipos":
                continue
            raw = e["doc"]["system"]["description"]["value"]
            _, tags = split_tags(raw)
            ded = self.by_en.get(e["doc"]["name"].lower() + " dedication")
            if not ded:
                for m in re.finditer(r"@UUID\[([^\]]+)\]", raw):
                    t = self.resolve(m.group(1))
                    if t and t["section"] == "dotes" and "dedication" in self.tr_slugs(t):
                        ded = t
                        break
            rar = next((c.split()[-1] for c, _ in tags if c.startswith("rarity")), None)
            s = e["doc"]["system"]
            if ded:
                e["dedication"] = ded
                ds = ded["doc"]["system"]
                s["traits"] = {"rarity": rar or (ds.get("traits") or {}).get("rarity", "common"),
                               "value": [t for t in (ds.get("traits") or {}).get("value", []) if t not in ("archetype", "dedication")]}
                s["level"] = dict(ds.get("level") or {})
                s["publication"] = ds.get("publication")
            elif rar:
                s["traits"] = {"rarity": rar, "value": []}

    def sort_tables(self, html_text):
        def one(m):
            rows = re.findall(r"<tr>.*?</tr>", m.group(0), re.S)
            head = [r for r in rows if "<th" in r]
            body = sorted((r for r in rows if "<th" not in r), key=lambda r: self.norm(re.sub(r"<[^>]+>", "", r.split("</td>")[0])).strip())
            inner = "".join(head + body)
            return re.sub(r"<tr>.*</tr>", lambda _: inner, m.group(0), count=1, flags=re.S)
        return re.sub(r"<table.*?</table>", one, html_text, flags=re.S)

    TRAD_RX = re.compile(r"((?:conjuros?|hechizos?|magia|tradición|tradition|spells?|magic)\s+(?:arcan[oa]s?|divin[oa]s?|ocultistas?|primigeni[oa]s?|arcane|divine|occult|primal)"
                         r"|(?:arcane|divine|occult|primal)\s+(?:spells?|tradition|magic))", re.I)
    TRAD_KEY = (("arcan", "arcane"), ("divin", "divine"), ("ocult", "occult"), ("primigen", "primal"), ("primal", "primal"))

    def link_traditions(self, html_text, done):
        """Enlaza la primera mención de cada tradición mágica con su lista de conjuros."""
        out = []
        for tok in re.findall(r"<a\b.*?</a>|<[^>]+>|[^<]+", html_text, re.S):
            if tok.startswith("<"):
                out.append(tok); continue
            def rep(m):
                low = m.group(1).lower()
                trad = next((t for k, t in self.TRAD_KEY if k in low), None)
                if not trad or trad in done:
                    return m.group(0)
                done.add(trad)
                return f'<a href="{{ROOT}}conjuros/{TRAD_SLUG[trad]}.html">{m.group(1)}</a>'
            out.append(self.TRAD_RX.sub(rep, tok))
        return "".join(out)

    def class_spell_links(self, e, done):
        slug = e["doc"]["system"].get("slug") or slugify(e["doc"]["name"])
        links = [f'<a href="{{ROOT}}conjuros/{TRAD_SLUG[t]}.html">{esc(self.t.term(t.title()))}</a>' for t in CLASS_TRADITIONS.get(slug, []) if t not in done]
        if not links:
            return ""
        return f'<p class="spelllinks"><b>{esc(self.t.term("Spell List", "Lista de conjuros"))}:</b> {" · ".join(links)}</p>'

    def archetype_feats(self, ded):
        """Dote de dedicación y todas las dotes que dependen de ella (en cadena)."""
        out, todo, seen = [], [ded], {id(ded)}
        while todo:
            cur = todo.pop()
            for f in self.leads.get(id(cur), []):
                if id(f) not in seen:
                    seen.add(id(f)); out.append(f); todo.append(f)
        return out

    def prereq_html(self, e):
        s = e["doc"]["system"]
        pre = self.bab(e).get("prerequisites") or (s.get("prerequisites") or {}).get("value", [])
        links = self.pre_links.get(id(e), {})
        return "; ".join(self.link(links[i]) if i in links else self.enrich(p.get("value", "")) for i, p in enumerate(pre) if isinstance(p, dict))

    def bar(self, title, cls="subbar"):
        return f'<h2 class="{cls}">{title}</h2>'

    def link_list(self, title, es, lvl=False):
        if not es:
            return ""
        es = sorted(es, key=lambda x: self.norm(x["name_es"]))
        fmt = lambda xs: ", ".join(self.link(x) + (f' <small>{self.lvl(x)}</small>' if lvl and self.lvl(x) is not None else "") for x in xs)
        done, todo = [x for x in es if x.get("ok", True)], [x for x in es if not x.get("ok", True)]
        out = self.bar(title) + (f'<p class="links">{fmt(done)}</p>' if done else "")
        return out + (f'<p class="links pend"><b>Por traducir:</b> {fmt(todo)}</p>' if todo else "")

    def feat_table(self, es, sec_slug=None):
        return self.list_block(es)

    RAR = {"common": 0, "uncommon": 1, "rare": 2, "unique": 3}
    @property
    def RAR_ES(self):
        return [self.t.term(x) for x in ("Common", "Uncommon", "Rare", "Unique")]

    def norm(self, t):
        return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()

    def legacy(self, x):
        s = x["doc"].get("system") or {}
        pub = s.get("publication") or (s.get("details") or {}).get("publication") or {}
        return pub.get("remaster") is False

    def tr_slugs(self, x):
        v = list(((x["doc"].get("system") or {}).get("traits") or {}).get("value") or [])
        return v + ["legacy"] if self.legacy(x) else v

    def rarity(self, x):
        return ((x["doc"].get("system") or {}).get("traits") or {}).get("rarity") or "common"

    def finder(self, es, groups=False, placeholder="Buscar en esta lista…"):
        """Barra de búsqueda con filtros de rareza, rasgos y grupo."""
        traits = sorted({t for x in es for t in self.tr_slugs(x)}, key=lambda t: self.norm(self.trait(t)))
        rar = sorted({self.rarity(x) for x in es}, key=lambda r: self.RAR.get(r, 9))
        gs = sorted({self.group(x) for x in es} - {""}) if groups else []
        ks = sorted({self.kind_of(x) for x in es} - {""})
        sel = lambda cls, first, opts: f'<select class="{cls}"><option value="">{first}</option>' + "".join(f'<option value="{esc(v)}">{esc(l)}</option>' for v, l in opts) + "</select>"
        return ('<div class="finderbar"><input class="fq" type="search" placeholder="' + placeholder + '" autocomplete="off">'
                + (sel("fr", "Cualquier rareza", [(r, self.RAR_ES[self.RAR.get(r, 0)]) for r in rar]) if len(rar) > 1 else "")
                + (sel("ft", "Añadir rasgo…", [(t, self.trait(t)) for t in traits]) if traits else "")
                + (sel("fk", "Monstruos y PNJ", [(k, k) for k in ks]) if len(ks) > 1 else "")
                + (sel("fg", "Todos los grupos", [(g, g) for g in gs]) if gs else "")
                + '</div><div class="chips"></div><p class="fcount" aria-live="polite"></p>')

    def kind_of(self, x):
        if x["section"] != "bestiario":
            return ""
        f = x["folder"]
        npc = f in NPC_PACKS or (f not in CORE_BESTIARIES and "humanoid" in self.tr_slugs(x))
        return self.t.term("NPC") if npc else "Monstruo"

    def attrs(self, x):
        return (f'data-k="{esc(self.kind_of(x))}" data-n="{esc(self.norm(x["name_es"] + " " + x["doc"]["name"]))}" data-t="{esc(" ".join(self.tr_slugs(x)))}" '
                f'data-r="{self.rarity(x)}" data-g="{esc(self.group(x))}"')

    def row(self, x, compact, show_lvl=True, show_tr=True):
        lvl = self.lvl(x)
        en = "" if x["name_es"] == x["doc"]["name"] else f'<small lang="en">{esc(x["doc"]["name"])}</small>'
        pills = self.pills(x, 5)
        last = (f'<td>{esc(self.RAR_ES[self.RAR.get(self.rarity(x), 0)])}</td>' if compact else f"<td>{pills}</td>") if show_tr else ""
        return (f'<tr {self.attrs(x)}><td><a href="{{ROOT}}{x["url"]}">{esc(x["name_es"])}</a>{en}</td>'
                + (f'<td data-v="{-99 if lvl is None else lvl}">{"-" if lvl is None else lvl}</td>' if show_lvl else "") + f'{last}</tr>')

    def src_title(self, t):
        return self.t.dict_value("source", t) or self.t.dict_value("source", "Pathfinder " + t) or t

    def src_line(self, source):
        pub = re.sub(r"\s+pg\.\s*\d+.*$", "", source or ""); pg = re.search(r"pg\.\s*(\d+)", source or "")
        return f'<i class="srcv">{esc(self.src_title(pub))}{(" pág. " + pg.group(1)) if pg else ""}</i>'

    def labeled_lines(self, lines):
        """Párrafos en inglés con las etiquetas de reglas (Frecuencia, Requisitos, grados de éxito…) en español."""
        T, out = self.t.term, []
        for line in lines:
            m = re.match(r"^(Critical Success|Critical Failure|Success|Failure|Frequency|Requirements|Trigger|Effect|Cost) (.*)$", line)
            out.append(f"<p><b>{esc(T(m.group(1)))}</b> {esc(m.group(2))}</p>" if m else f"<p>{esc(line)}</p>")
        return "".join(out)

    def path_tabs(self, cur, items):
        return '<nav class="cattabs">' + "".join(f'<a href="{{ROOT}}{pth}"{" aria-current=page" if pth == cur else ""}>{esc(lab)}</a>' for pth, lab in items) + "</nav>"

    def fam_tabs(self, cur):
        return self.path_tabs(cur, [("familiares/index.html", "Familiares"), ("familiares/aptitudes.html", self.t.pack_label.get("familiar-abilities") or "Aptitudes de familiar"),
                                    ("familiares/especificos.html", self.t.term("Specific Familiars", "Familiares específicos")), ("familiares/dotes.html", "Dotes de familiar")])

    def comp_tabs(self, cur):
        return self.path_tabs(cur, [("companeros/index.html", "Compañeros"), ("companeros/avance.html", "Opciones de avance"),
                                    ("companeros/especializados.html", "Compañeros especializados"), ("companeros/dotes.html", "Dotes de compañero")])

    def catintro(self, key):
        n = (self.notes or {}).get(key)
        if not n:
            return ""
        src = f'<p class="src"><b>{self.L("Fuente")}</b> {self.src_line(n["source"])}</p>' if n.get("source") else ""
        elem = next((e for e in self.entries if e["section"] == "arquetipos" and e["doc"]["name"].startswith("Elementalist")), None)
        paras = []
        for t_ in n["text"]:
            h = esc(t_)
            if key == "lista-elemental" and elem:
                h = h.replace("elementalist", f'<a href="{{ROOT}}{elem["url"]}">elementalist</a>', 1)
            paras.append(f'<p lang="en">{h}</p>')
        return f'<div class="catintro">{src}{"".join(paras)}</div>'

    def pills(self, x, n=8, dash=True):
        r = self.rarity(x)
        out = [f'<span class="trait sm r-{r}">{esc(self.RAR_ES[self.RAR.get(r, 0)])}</span>'] if r != "common" else []
        out += [f'<span class="trait sm{" r-legacy" if t == "legacy" else ""}">{esc(self.trait(t))}</span>' for t in self.tr_slugs(x)[:n]]
        return f'<span class="traits inl">{"".join(out)}</span>' if out else ('<span class="none">-</span>' if dash else "")

    def list_block(self, es, compact=False, groups=False):
        es = sorted(es, key=lambda x: self.norm(x["name_es"]))
        show_lvl = any(self.lvl(x) is not None for x in es)
        show_tr = compact or any(self.tr_slugs(x) or self.rarity(x) != "common" for x in es)
        head = f'<thead><tr><th>Nombre</th>{"<th>" + self.L("Nivel") + "</th>" if show_lvl else ""}{"<th>" + (self.L("Rareza") if compact else self.L("Rasgos")) + "</th>" if show_tr else ""}</tr></thead>'
        done, todo = [x for x in es if x.get("ok", True)], [x for x in es if not x.get("ok", True)]
        if todo and not done:
            done, todo = todo, []
        tbl = lambda xs: f'<div class="scroll"><table class="list sortable">{head}<tbody>{"".join(self.row(x, compact, show_lvl, show_tr) for x in xs)}</tbody></table></div>'
        out = f'<div class="finder">{self.finder(es, groups)}' + (tbl(done) if done else "")
        if todo:
            out += (f'<div class="pendgroup">{self.bar("Por traducir (Untranslated)", "pendbar")}<p class="note">Estas entradas aún no tienen traducción '
                    f'al español; se muestran en inglés mientras tanto.</p>{tbl(todo)}</div>')
        return out + "</div>"

    def summary(self, x):
        desc, ok = self.tr_desc(x, self.raw_desc(x))
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|@\w+\[[^\]]*\](\{[^}]*\})?|\[\[[^\]]*\]\]", " ", desc or "")).strip()
        m = re.match(r"(.{40,220}?[.!?])(\s|$)", t)
        return (m.group(1) if m else t[:200]).strip()

    def card(self, x):
        en = "" if x["name_es"] == x["doc"]["name"] else f'<small lang="en">{esc(x["doc"]["name"])}</small>'
        lang = "" if x.get("ok", True) else ' lang="en"'
        return (f'<div class="card" {self.attrs(x)}><a class="cardtitle" href="{{ROOT}}{x["url"]}">{esc(x["name_es"])}</a>{en}'
                f'{self.pills(x, 12, dash=False)}<p{lang}>{esc(self.summary(x))}</p></div>')

    def card_index(self, es, cats):
        """cats: [(título, función)] — cada entrada va al primer grupo que la acepta; lo no traducido va al final."""
        es = sorted(es, key=lambda x: self.norm(x["name_es"]))
        done, todo = [x for x in es if x.get("ok", True)], [x for x in es if not x.get("ok", True)]
        out, used = [f'<div class="finder">{self.finder(es)}'], set()
        if todo and not done:   # nada está traducido todavía: se muestra todo agrupado, con un único aviso
            out.append('<p class="note">Estas entradas aún no tienen traducción al español; se muestran en inglés mientras tanto.</p>')
            done, todo = todo, []
        for title, fn in cats:
            grp = [x for x in done if id(x) not in used and fn(x)]
            used |= {id(x) for x in grp}
            if grp:
                out.append(f'<section class="cardgroup">{self.bar(title, "secbar")}<div class="cards">{"".join(self.card(x) for x in grp)}</div></section>')
        if todo:
            out.append(f'<section class="cardgroup pendgroup">{self.bar("Por traducir (Untranslated)", "pendbar")}<p class="note">Aún sin traducción al español; '
                       f'se muestran en inglés mientras tanto.</p><div class="cards">{"".join(self.card(x) for x in todo)}</div></section>')
        return "".join(out) + "</div>"

    def by_rarity(self):
        return [(f"{self.t.term(r.title())} ({r.title()})", (lambda r: lambda x: self.rarity(x) == r)(r)) for r in ("common", "uncommon", "rare", "unique")]

    def heritage_block(self, h):
        s = h["doc"].get("system", {})
        desc, ok = self.tr_desc(h, (s.get("description") or {}).get("value", ""))
        lang = "" if ok else ' lang="en"'
        pub = (s.get("publication") or {}).get("title")
        src = f'<p class="src"><b>{self.L("Fuente")}</b> <i>{esc(self.t.dict_value("source", pub) or pub)}</i></p>' if pub else ""
        lead = sorted(self.leads.get(id(h), []), key=lambda x: self.norm(x["name_es"]))
        req = (f'<p class="minireq"><b>Dotes que requieren {esc(h["name_es"])}:</b> ' + ", ".join(self.link(x) for x in lead) + "</p>") if lead else ""
        en = "" if h["name_es"] == h["doc"]["name"] else f'<small class="en" lang="en">{esc(h["doc"]["name"])}</small>'
        return (f'<section class="sub"><h3 class="subbar"><a href="{{ROOT}}{h["url"]}">{esc(h["name_es"])}</a>{en}</h3>'
                f'{self.traits_html(s)}{src}<div class="desc"{lang}>{self.enrich(desc)}</div>{req}</section>')

    def tabs(self, items, cls="tabs"):
        return f'<nav class="{cls}">' + "".join(f'<a href="{a if "/" in a or a.startswith("{") else "#" + a}">{esc(b)}</a>' for a, b in items) + "</nav>"

    def cat_tabs(self, current):
        items = [("ascendencias", "Ascendencias"), ("herencias-versatiles", "Herencias versátiles")]
        return '<nav class="cattabs">' + "".join(f'<a href="{{ROOT}}{a}/index.html"{" aria-current=page" if a == current else ""}>{b}</a>' for a, b in items) + "</nav>"

    def related(self, e):
        doc = e["doc"]
        slug = doc.get("system", {}).get("slug") or slugify(doc["name"])
        if doc.get("type") == "ancestry":
            hs = sorted(self.heritages.get(slug, []), key=lambda x: (not x.get("ok", True), x["name_es"]))
            done = "".join(self.heritage_block(h) for h in hs if h.get("ok", True))
            todo = "".join(self.heritage_block(h) for h in hs if not h.get("ok", True))
            return (f'<section id="dotes">{self.bar("Dotes de " + esc(e["name_es"]), "secbar")}{self.feat_table(self.anc_feats.get(slug, []))}</section>'
                    f'<section id="herencias">{self.bar("Herencias de " + esc(e["name_es"]), "secbar")}{done}'
                    + (f'{self.bar("Por traducir", "pendbar")}{todo}' if todo else "") + "</section>")
        if doc.get("type") == "class":
            return f'<section id="dotes">{self.bar(self.t.term("Class Feats", "Dotes de clase"), "secbar")}{self.feat_table(self.cls_feats.get(slug, []))}</section>'
        lead = self.leads.get(id(e), [])
        if e["section"] == "herencias-versatiles":
            fs = self.anc_feats.get(slugify(doc["name"]), [])
            return (f'<section id="dotes">{self.bar("Dotes de " + esc(e["name_es"]), "secbar")}{self.feat_table(fs)}</section>' if fs else "") + \
                self.link_list(f"Dotes que requieren {esc(e['name_es'])}…", lead)
        if doc.get("type") == "heritage":
            return self.link_list(f"Dotes que requieren {esc(e['name_es'])}…", lead)
        return self.link_list(f"{esc(e['name_es'])} conduce a…", lead)

    def traits_footer(self, s):
        vals = (s.get("traits") or {}).get("value") or []
        if not vals:
            return ""
        out = []
        for v in vals:
            key = pascal(v)
            t = self.t.traits.get(v, {})
            d = t.get("description") or self.t.trait_desc_es.get(key) or self.d.trait_desc.get(key)
            if d:
                out.append(f'<dt><a href="{{ROOT}}rasgos/index.html#{esc(v)}">{esc(self.trait(v))}</a></dt><dd>{self.enrich(d, 2)}</dd>')
        return (self.bar(self.L("Rasgos")) + '<dl class="traitdefs">' + "".join(out) + "</dl>") if out else ""

    KIND = {"feat": "Feat", "spell": "Spell", "npc": "Creature", "hazard": "Hazard", "heritage": "Heritage", "ancestry": "Ancestry",
            "class": "Class", "background": "Background", "deity": "Deity", "condition": "Condition", "action": "Action", "weapon": "Item",
            "armor": "Item", "shield": "Item", "equipment": "Item", "consumable": "Item", "treasure": "Item", "backpack": "Item",
            "ammo": "Item", "kit": "Item", "companion": "Companion", "familiar": "Familiar"}

    def kind_label(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        k = self.KIND.get(doc.get("type"), "")
        if e["section"] == "rasgos-de-clase":
            k = "Class Feature"
        if doc.get("type") == "spell":
            tr = (s.get("traits") or {}).get("value") or []
            k = "Cantrip" if "cantrip" in tr else ("Focus" if "focus" in tr else ("Ritual" if s.get("ritual") else "Spell"))
        k = self.t.term(k) if k else k
        lvl = self.lvl(e)
        return f"{k} {lvl}" if k and lvl is not None and doc.get("type") not in ("ancestry", "class", "background", "deity", "condition", "heritage") else k

    # ---------- plantilla
    def page(self, title, body, depth, subtitle="", kind="", glyph=""):
        root = "../" * depth
        nav = "".join(f'<li><a href="{root}{s}/index.html">{esc(t)} <small lang="en">({esc(self.section_en(s))})</small></a></li>' for s, t in self.nav)
        html_ = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>{esc(title)} · Pathfinder 2e Wiki</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Alegreya+Sans:ital,wght@0,400;0,700;0,800;1,400&display=swap" rel="stylesheet">
<script>try{{document.documentElement.dataset.theme=localStorage.getItem("pf2e-wiki-theme")||"dark"}}catch(e){{document.documentElement.dataset.theme="dark"}}</script>
<link rel="stylesheet" href="{root}assets/wiki.css"><script defer src="{root}assets/wiki.js" data-root="{root}"></script></head>
<body><header class="top"><button class="menu" aria-controls="side" aria-expanded="false" aria-label="Menú">☰</button>
<a class="brand" href="{root}index.html">Pathfinder 2e <span>wiki en español</span></a>
<button class="theme" aria-label="Cambiar entre modo oscuro y claro" title="Modo oscuro / claro">◐</button></header>
<div class="layout"><nav id="side" class="side" aria-label="Secciones"><label class="search"><span class="sr">Buscar</span>
<input type="search" id="q" placeholder="Buscar en español o inglés…" autocomplete="off"></label><ol id="results" class="results"></ol>
<ul class="nav">{nav}</ul></nav><div class="scrim" hidden></div>
<main><article><header class="titlebar"><h1>{esc(title)}{(" " + glyph) if glyph else ""}</h1>{f'<span class="kindlbl">{esc(kind)}</span>' if kind else ""}</header>
{f'<p class="orig" lang="en">{esc(subtitle)}</p>' if subtitle and subtitle != title else ''}{body}</article>
<footer>Contenido de <i>Pathfinder Segunda Edición</i> © Paizo Inc., bajo licencia ORC u OGL 1.0a según la obra (ver <a href="{root}licencias/index.html">licencias</a>).
Datos del sistema pf2e para Foundry VTT; traducción al español del proyecto comunitario <a href="https://github.com/allnnde/pf2e-esp-translation">pf2e-esp-translation</a>. Proyecto de fans no oficial.</footer></main></div>
<button class="fab" aria-label="Abrir menú y buscador">☰</button></body></html>"""
        return html_.replace("{ROOT}", root)

    def write(self, rel, content):
        p = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)

    # ---------- generación
    def raw_desc(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        if doc.get("type") == "npc":
            return (s.get("details") or {}).get("publicNotes", "")
        if doc.get("type") == "hazard":
            return (s.get("details") or {}).get("description", "")
        return (s.get("description") or {}).get("value", "")

    SIZE_TERMS = {"Tiny": "Tiny", "Small": "Small", "Medium": "Medium", "Large": "Large", "Huge": "Huge", "Gargantuan": "Gargantuan"}

    def tx(self, text):
        """Traduce términos sueltos de reglas dentro de una línea de estadísticas en inglés (solo se usa como respaldo)."""
        out = text
        for en in sorted(set(re.findall(r"[A-Za-z][A-Za-z-]+(?: [a-z]+)?", text)), key=len, reverse=True):
            es = self.t.variants.get(en.lower()) and self.t.term(en.lower())
            if es and len(en) > 3 and en.lower() in ("fly", "climb", "swim", "burrow", "darkvision", "low-light vision", "scent", "imprecise", "precise", "echolocation",
                                                     "piercing", "slashing", "bludgeoning", "feet", "finesse", "agile", "reach", "persistent", "poison", "bleed", "fire",
                                                     "mental", "electricity", "stealth", "survival", "intimidation", "athletics", "acrobatics", "thievery", "performance",
                                                     "diplomacy", "small", "medium", "large", "huge", "tiny", "mount", "nonlethal", "magical", "mindless",
                                                     "cold", "acid", "sonic", "force", "vitality", "void", "spirit", "precision", "holy", "unholy"):
                out = re.sub(rf"\b{re.escape(en)}\b", es, out)
        return out.replace(" or ", " o ")

    def dedupe_guide(self, e, guide_es, guide_en, desc, desc_ok):
        """La guía repite al principio el texto de la descripción (con otra traducción): se conserva solo uno."""
        plain = lambda h: re.sub(r"\s+", " ", re.sub(r"<[^>]+>|@\w+\[[^\]]*\](\{[^}]*\})?", " ", h or "")).strip().lower()
        item_en = plain(e["doc"]["system"].get("description", {}).get("value", ""))
        lead = re.match(r"((?:\s*<p>.*?</p>)+)", guide_en or "", re.S)
        paras = re.findall(r"<p>.*?</p>", lead.group(1), re.S) if lead else []
        n = 0
        for para in paras:
            t = plain(para)
            if t and (t in item_en or len(os.path.commonprefix([t, item_en])) >= 45
                      or difflib.SequenceMatcher(None, t[:220], item_en[:240]).ratio() > 0.7
                      or any(difflib.SequenceMatcher(None, t[:160], q[:160]).ratio() > 0.7 for q in re.split(r"(?<=[.!?]) ", item_en) if len(q) > 60)):
                n += 1
            else:
                break
        if desc_ok or not is_spanish(guide_es):
            for _ in range(n):
                guide_es = re.sub(r"^\s*(?:<hr\s*/?>\s*)?<p[^>]*>.*?</p>", "", guide_es, count=1, flags=re.S)
            # además, los párrafos de la introducción de la guía que ya aparecen en la descripción mostrada (en español)
            shown = plain(desc)
            k = guide_es.find("<h2")
            lead, rest = (guide_es[:k], guide_es[k:]) if k >= 0 else (guide_es, "")
            shown_sents = [q.lower()[:150] for q in re.split(r"(?<=[.!?»]) ", shown) if len(q) > 50]
            def keep(m):
                t = plain(m.group(1))
                if len(t) > 40 and t[:50] in shown:
                    return ""
                # frases de la guía que ya están (con otra redacción) en la descripción mostrada
                kept = [q for q in re.split(r"(?<=[.!?»]) ", m.group(1))
                        if not (len(plain(q)) > 50 and any(difflib.SequenceMatcher(None, plain(q).lower()[:150], r).ratio() > 0.72 for r in shown_sents))]
                return m.group(0) if len(kept) == len(re.split(r"(?<=[.!?»]) ", m.group(1))) else (f"<p>{' '.join(kept)}</p>" if kept else "")
            guide_es = re.sub(r"<p[^>]*>(.*?)</p>", keep, lead, flags=re.S) + rest
        return guide_es, False

    @staticmethod
    def fix_ellipsis_lists(h):
        """«Podrías…» / «Los demás probablemente…»: el primer punto de la lista llegó como párrafo suelto."""
        return re.sub(r"(<h2[^>]*>[^<]*(?:…|\.\.\.)\s*</h2>)\s*<p>(.*?)</p>\s*<ul>", r"\1<ul><li>\2</li>", h, flags=re.S)

    def comp_fallback(self, c):
        """Ficha del compañero a partir de los datos en inglés (cuando la comunidad aún no la ha traducido)."""
        T = self.t.term
        p = [f"<p>{esc(x)}</p>" for x in c["description"]]
        if c["access"]:
            p.append(f'<p><b>{T("Access", "Acceso")}</b> {esc(c["access"])}</p>')
        if c["size"]:
            p.append(f'<p><b>{T("Size")}</b> {esc(self.tx(c["size"]))}</p>')
        for m in c["melee"]:
            a = ACTIONS_GLYPH.get(re.match(r"\[(.*?)\]", m).group(1), "◆") if m.startswith("[") else "◆"
            p.append(f'<p><b>{T("Melee")}</b> {a} {esc(self.tx(re.sub(r"^\[.*?\]\s*", "", m)).replace("Damage", T("Damage")))}</p>')
        ab = c["abilities"]
        p.append("<p>" + ", ".join(f'<b>{T(k.title())}</b> {"+" if v >= 0 else "–"}{abs(v)}' for k, v in ab.items()) + "</p>")
        p.append(f'<p><b>{T("Hit Points")}</b> {esc(c["hp"])}</p>')
        if c["skill"]:
            p.append(f'<p><b>{T("Skill")}</b> {esc(self.tx(c["skill"]))}</p>')
        p.append(f'<p><b>{T("Senses")}</b> {esc(self.tx(c["senses"]))}</p>')
        p.append(f'<p><b>{T("Speed")}</b> {esc(self.tx(c["speed"]))}</p>')
        for i, sp in enumerate(c["special"]):
            p.append(f'<p>{"<b>" + T("Special") + "</b> " if i == 0 else ""}{esc(sp)}</p>')
        p.append(f'<p><b>{T("Support Benefit", "Support Benefit")}</b> {esc(" ".join(c["support"]))}</p>')
        return "".join(p)

    def maneuver_html(self, c, lvl_note=""):
        mv = c["maneuver"]
        MV = self.t.babele.get("pf2e-animal-companions.AC-Advanced-Maneuvers", {}).get(mv["name"]) or {}
        es_ok = bool(MV.get("description")) and is_spanish(MV["description"])
        name = (MV.get("name") or mv["name"]).strip() if es_ok else mv["name"]
        name = name[:1].upper() + name[1:]
        glyph = {"1": "◆", "2": "◆◆", "3": "◆◆◆", "reaction": "↺", "free": "◇"}.get(mv["actions"], "")
        pills = "".join(f'<a class="trait sm" href="{{ROOT}}rasgos/index.html#{esc(t)}">{esc(self.trait(t))}</a>' for t in mv["traits"])
        src = f'<p class="src"><b>{self.L("Fuente")}</b> {self.src_line(mv["source"])}</p>' if mv["source"] else ""
        if es_ok:
            text = MV["description"]
        else:
            parts = []
            for k, f in (("Frequency", "frequency"), ("Requirements", "requirements"), ("Trigger", "trigger")):
                if mv[f]:
                    parts.append(f"{k} {mv[f]}")
            text = self.labeled_lines(parts + mv["text"])
        lang = "" if es_ok else ' lang="en"'
        flag = "" if es_ok else '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
        return (self.bar(f'{esc(self.t.term("Advanced Maneuver", "Maniobra avanzada"))} <small lang="en">(Advanced Maneuver)</small>', "secbar")
                + f'<section class="embed"><h4>{esc(name)} <span class="glyph">{glyph}</span></h4>'
                + (f'<div class="traits">{pills}</div>' if pills else "") + src + flag + f'<div class="desc"{lang}>{self.enrich(text)}</div></section>')

    def render_companion(self, e):
        doc, s = e["doc"], e["doc"]["system"]
        c, es_ok = s["_c"], doc["_ok"]
        rows = [(self.L("Fuente"), self.src_line(c["source"]))]
        if c.get("extra"):
            return self.render_extra_companion(e, rows)
        if c["level"] is not None:
            rows.append((self.L("Nivel"), str(c["level"])))
        meta = '<dl class="meta">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"
        if es_ok:
            html_ = re.sub(r"<p>\s*<strong>Maniobra avanzada\s*</strong>.*?</p>", "", s["_body"], flags=re.S)
            body_html = f'<div class="desc">{self.enrich(html_)}</div>'
            flag = ""
        else:
            self.untranslated += 1
            body_html = f'<div class="desc" lang="en">{self.enrich(self.comp_fallback(c))}</div>'
            flag = '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
        spoiler = '<p class="note-box">Este compañero puede contener spoilers de una Senda de Aventuras.</p>' if c["spoiler"] else ""
        body = self.comp_tabs("") + self.traits_html(s) + meta + '<hr class="rule">' + spoiler + flag + body_html + self.maneuver_html(c)
        body += self.traits_footer(s)
        return self.page(e["name_es"], body, 1, doc["name"], self.kind_label(e))

    def render_extra_companion(self, e, rows):
        """Compañero único basado en otro (p. ej. Leopardo ardiente): base, inmunidades, debilidades y aptitudes propias."""
        doc, s = e["doc"], e["doc"]["system"]; c = s["_c"]; T = self.t.term
        base = next((x for x in self.entries if x["section"] == "companeros" and x["doc"]["name"] == c["base"] and x["doc"].get("type") == "companion"), None)
        rows.append((f'{T("Animal Companion", "Compañero animal")} ({T("Base", "base")})', self.link(base) if base else esc(c["base"])))
        meta = '<dl class="meta">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"
        stats = (f'<p><b>{T("Immunities", "Inmunidades")}</b> {esc(self.tx(c["immunities"]))}; <b>{T("Weaknesses", "Debilidades")}</b> {esc(self.tx(c["weaknesses"]))}</p>')
        abil = ""
        for a in c["abilities"]:
            tr = f' <span class="trait sm">{" ".join(esc(self.trait(t)) for t in a["traits"])}</span>' if a["traits"] else ""
            abil += f'<p><b>{esc(a["name"])}</b>{tr} {esc(a["text"])}</p>'
        self.untranslated += 1
        body = (self.comp_tabs("") + self.traits_html(s) + meta + '<hr class="rule">'
                + '<p class="pending">Texto original en inglés, pendiente de traducción.</p>' + f'<div class="desc" lang="en">{stats}{abil}</div>')
        return self.page(e["name_es"], body, 1, doc["name"], self.kind_label(e))

    # ---------- familiares
    def fam_abilities_index(self):
        if not hasattr(self, "_fam_ab"):
            self._fam_ab = {e["doc"]["name"].lower(): e for e in self.entries if e["section"] == "familiares" and e["doc"].get("type") != "familiar"}
            self._spell_en = {e["doc"]["name"].lower(): e for e in self.entries if e["section"] == "conjuros"}
        return self._fam_ab

    def granted_html(self, text):
        ab = self.fam_abilities_index()
        parts, depth, cur = [], 0, ""
        for ch in text or "":
            depth += ch == "("; depth -= ch == ")"
            if ch == "," and depth == 0:
                parts.append(cur.strip()); cur = ""
            else:
                cur += ch
        if cur.strip():
            parts.append(cur.strip())
        out = []
        for part in parts:
            m = re.match(r"^(.*?)\s*\((.*)\)$", part)
            base, args = (m.group(1), m.group(2)) if m else (part, "")
            e = ab.get(base.lower())
            h = self.link(e) if e else esc(base)
            if args:
                shown = []
                for a in (x.strip() for x in args.split(",")):
                    sp = self._spell_en.get(a.lower())
                    shown.append(self.link(sp) if sp else esc(self.t.term(a.title(), a) if a.lower() in self.t.variants or a.title().lower() in self.t.variants else a))
                h += " (" + ", ".join(shown) + ")"
            out.append(h)
        return ", ".join(out)

    def fam_ability_html(self, a):
        glyph = {"1": "◆", "2": "◆◆", "3": "◆◆◆", "reaction": "↺", "free": "◇"}.get(a["actions"], "")
        pills = "".join(f'<a class="trait sm" href="{{ROOT}}rasgos/index.html#{esc(t)}">{esc(self.trait(t))}</a>' for t in a["traits"])
        src = f'<p class="src"><b>{self.L("Fuente")}</b> {self.src_line(a["source"])}</p>' if a["source"] else ""
        return (f'<section class="embed"><h4>{esc(a["name"])} <span class="glyph">{glyph}</span></h4>' + (f'<div class="traits">{pills}</div>' if pills else "")
                + src + f'<div class="desc" lang="en">{self.labeled_lines(a["text"])}</div></section>')

    def render_familiar(self, e):
        doc, s = e["doc"], e["doc"]["system"]; f = s["_f"]
        rows = [(self.L("Fuente"), self.src_line(f["source"]))]
        if f["access"]:
            rows.append((self.t.term("Access", "Acceso"), esc(f["access"])))
        rows.append(("Aptitudes requeridas", esc(f["required"])))
        rows.append(("Aptitudes concedidas", self.granted_html(f["granted"])))
        meta = '<dl class="meta">' + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"
        self.untranslated += 1
        desc = "".join(f"<p>{esc(x)}</p>" for x in f["description"])
        body = (self.fam_tabs("") + self.traits_html(s) + meta + '<hr class="rule">' + '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
                + f'<div class="desc" lang="en">{desc}</div>' + "".join(self.fam_ability_html(a) for a in f["abilities"]) + self.traits_footer(s))
        return self.page(e["name_es"], body, 1, doc["name"], self.kind_label(e))

    def render_entry(self, e):
        self._fw = self.in_fleshwarp(e)
        try:
            return self._render_entry(e)
        finally:
            self._fw = False

    @staticmethod
    def split_vh(html_text):
        """Divide la descripción de una herencia versátil en (introducción, guía, texto de la herencia)."""
        parts = re.split(r"(?=<h[1-6][^>]*>)", html_text or "")
        head, guide, herit = parts[0], [], []
        for part in parts[1:]:
            m = re.match(r"<h[1-6][^>]*>(.*?)</h[1-6]>", part, re.S)
            title = re.sub(r"<[^>]+>", "", m.group(1)) if m else ""
            if re.search(r"Herencia|Heritage", title, re.I):
                herit.append(part[m.end():] if m else part)
            else:
                guide.append(part)
        if not herit:      # sin sección propia: todo el texto es la herencia (y no hay guía)
            return "", "", html_text or ""
        return head, "".join(guide), "".join(herit)

    def render_vh(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        desc, ok = self.tr_desc(e, self.raw_desc(e))
        head, guide, herit = self.split_vh(desc)
        lang = "" if ok else ' lang="en"'
        flag = "" if ok else '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
        note = ('<p class="note-box"><b>Nota:</b> «Naari» es el nombre actual de la herencia versátil previamente llamada «Ifrit». '
                'Ambos nombres se refieren a la misma herencia.</p>') if doc["name"] == "Naari" else ""
        feats = list(self.anc_feats.get(slugify(doc["name"]), []))
        parents = [(a, self.anc_by_slug.get(a)) for a in VH_PARENTS.get(slugify(doc["name"]), [])]
        for a, pe in parents:
            if pe:
                feats += [x for x in self.anc_feats.get(a, []) if x not in feats]
        parent_note = ("<p class=\"note-box\">Esta herencia también puede elegir las dotes de la ascendencia " + " y ".join(self.link(pe) for a, pe in parents if pe) + ".</p>") if any(pe for a, pe in parents) else ""
        lead = sorted(self.leads.get(id(e), []), key=lambda x: self.norm(x["name_es"]))
        tabs = ([("detalles", "Detalles")] + ([("guia", "Guía")] if guide.strip() else []) + ([("dotes", "Dotes")] if feats else [])
                + ([("{ROOT}ascendencias/dotes-universales.html", "Dotes universales")] if self.universal else []) + [("herencias", "Herencias")])
        detalles = (f'<section id="detalles">{self.traits_html(s)}{self.meta(e)}<hr class="rule">{flag}{note}'
                    + (f'<div class="desc"{lang}>{self.enrich(head)}</div>' if head.strip() else "") + "</section>")
        guia = (f'<section id="guia">{self.bar("Guía", "secbar")}<div class="desc"{lang}>{self.enrich(guide)}</div></section>' if guide.strip() else "")
        dotes = (f'<section id="dotes">{self.bar("Dotes de " + esc(e["name_es"]), "secbar")}{parent_note}{self.feat_table(feats)}</section>' if feats else "")
        req = (f'<p class="minireq"><b>Dotes que requieren {esc(e["name_es"])}:</b> ' + ", ".join(self.link(x) for x in lead) + "</p>") if lead else ""
        en = "" if e["name_es"] == doc["name"] else f'<small class="en" lang="en">{esc(doc["name"])}</small>'
        herencias = (f'<section id="herencias">{self.bar("Herencias", "secbar")}<section class="sub"><h3 class="subbar">{esc(e["name_es"])}{en}</h3>'
                     f'<div class="desc"{lang}>{self.enrich(herit)}</div>{req}</section></section>')
        body = self.cat_tabs("herencias-versatiles") + self.tabs(tabs) + detalles + guia + dotes + herencias + self.traits_footer(s)
        return self.page(e["name_es"], body, 1, doc["name"], self.kind_label(e))

    def _render_entry(self, e):
        doc, s = e["doc"], e["doc"].get("system", {})
        typ = doc.get("type")
        if e["section"] == "herencias-versatiles" and typ == "heritage":
            return self.render_vh(e)
        if typ == "companion":
            return self.render_companion(e)
        if typ == "familiar":
            return self.render_familiar(e)
        desc, ok = self.tr_desc(e, self.raw_desc(e))
        if not ok:
            self.untranslated += 1
        en_attr = "" if ok else ' lang="en"'
        flag = "" if ok else '<p class="pending">Texto original en inglés, pendiente de traducción.</p>'
        glyph = self.actions_glyph(s) if typ in ("feat", "action") else ""
        jtags = ""
        if typ == "journal":
            desc, tags = split_tags(desc)
            if tags and not (s.get("traits") or {}).get("value") and not e.get("dedication"):
                jtags = '<div class="traits">' + "".join(
                    f'<span class="trait{" r-" + c.split()[-1] if c.startswith("rarity") else ""}">{esc(t)}</span>' for c, t in tags) + "</div>"
        note = ""
        if typ == "ancestry" and doc["name"] in RENAMED_ANCESTRIES:
            old = RENAMED_ANCESTRIES[doc["name"]]
            note += (f'<p class="note-box"><b>Nota:</b> «{esc(e["name_es"])}» es el nombre actual de la raza llamada «{esc(old)}» '
                     f'en la primera edición de Pathfinder. Ambos nombres se refieren a la misma especie.</p>')
        if typ == "ancestry" and doc["name"] in TERM_NOTES:
            new, old = TERM_NOTES[doc["name"]]
            note += (f'<p class="note-box"><b>Nota:</b> El término {esc(new)} se utiliza para referirse al ancestro que en algunos libros '
                     f'se traduce como {esc(old)}.</p>')
        if e["section"] == "herencias-versatiles" and doc["name"] == "Naari":
            note += ('<p class="note-box"><b>Nota:</b> «Naari» es el nombre actual de la herencia versátil previamente llamada «Ifrit». '
                     'Ambos nombres se refieren a la misma herencia.</p>')
        dsc = flag + note + f'<div class="desc"{en_attr}>{self.enrich(desc)}</div>'
        if typ in ("npc", "hazard"):
            body = self.traits_html(s) + dsc + self.statblock(e)
        else:
            body = (jtags or self.traits_html(s)) + self.meta(e) + '<hr class="rule">' + dsc
        if typ in ("ancestry", "class"):
            if typ == "ancestry":
                tabs = [("detalles", "Detalles")] + ([("guia", "Guía")] if e.get("guide") else []) + [("dotes", "Dotes")] + \
                       ([("{ROOT}ascendencias/dotes-universales.html", "Dotes universales")] if self.universal else []) + [("herencias", "Herencias")]
            else:
                tabs = [("detalles", "Detalles"), ("progresion", "Progresión")] + ([("guia", "Guía")] if e.get("guide") else []) + [("dotes", "Dotes")]
                if doc["name"] == "Summoner":
                    tabs.insert(-1, (f"{{ROOT}}clases/{e['slug']}-eidolones.html", "Eidolones"))
            body = (self.cat_tabs("ascendencias") if typ == "ancestry" else "") + self.tabs(tabs) + f'<section id="detalles">{body}</section>'
            if typ == "class":
                body += f'<section id="progresion">{self.class_features(e)}</section>'
        guide = ""
        if e.get("guide"):
            g = e["guide"]
            gtr = self.t.entry("journals", g["_id"]) or self.bab(e, g)
            gd = gtr["description"] if gtr and gtr.get("description") else g["system"]["description"]["value"]
            gd, drop_desc = self.dedupe_guide(e, gd, g["system"]["description"]["value"], desc, ok)
            if drop_desc:
                body = body.replace(dsc, flag + note, 1)
            if typ == "class" and doc["name"] == "Summoner":
                # los tipos de eidolon van a su propia página; aquí queda un enlace
                m_ = re.search(r"<h[1-4][^>]*>\s*(?:Eidolones|Eidolons)\s*</h[1-4]>", gd)
                if m_:
                    eid_tail, gd = gd[m_.end():], gd[:m_.start()]
                    sub = f"clases/{e['slug']}-eidolones.html"
                    self.write(sub, self.page(f"Eidolones del {e['name_es'].lower()}", f'<p><a href="{{ROOT}}{e["url"]}">← {esc(e["name_es"])}</a></p>'
                                              + f'<div class="desc">{self.enrich(eid_tail)}</div>', 1, "(Summoner Eidolons)"))
                    gd += f'<p class="note-box">Los tipos de eidolon están en su propia página: <a href="{{ROOT}}{sub}">Eidolones del {esc(e["name_es"].lower())}</a>.</p>'
            if typ == "ancestry":  # la lista de herencias ya está en su propia sección
                gd = re.sub(r"(?:<hr\s*/?>\s*)?<h2>[^<]*(?:Herencia|Heritage)[^<]*</h2>.*?(?=<h2>|$)", "", gd, flags=re.S | re.I)
            g_attr = "" if gtr else ' lang="en"'
            guide = f'<section id="guia">{self.bar("Guía", "secbar")}<div class="desc"{g_attr}>{self.enrich(gd)}</div></section>'
        if typ in ("ancestry", "class"):
            body += guide
            guide = ""
        body += self.related(e)
        if e.get("dedication"):
            fs = self.archetype_feats(e["dedication"])
            body += self.bar(f'{self.t.term("Archetype Feats", "Dotes de arquetipo")} <small lang="en">(Archetype Feats)</small>', "secbar") + \
                self.list_block([e["dedication"]] + fs, compact=True)
        body += guide
        if e["section"] == "herencias-versatiles":
            body = self.cat_tabs("herencias-versatiles") + body
        if e["section"] == "familiares":
            body = self.fam_tabs("") + body
        if typ not in ("ancestry", "class", "npc", "hazard"):
            body += self.traits_footer(s)
        if typ == "class":
            done = set()
            body = self.link_traditions(body, done)
            extra = self.class_spell_links(e, done)
            if extra:
                body = body.replace('<section id="progresion">', extra + '<section id="progresion">', 1)
        # enlaces a la propia página (p. ej. «Elfo» al final de la descripción): fuera
        me = re.escape("{ROOT}" + e["url"])
        link_rx = re.compile(rf'<a href="{me}">(.*?)</a>', re.S)
        def drop_self(m):
            blk = m.group(0)
            if not link_rx.search(blk):
                return blk
            return "" if not re.sub(r"<[^>]+>|\s|&nbsp;", "", link_rx.sub("", blk)) else link_rx.sub(r"\1", blk)
        body = re.sub(r"<p>.*?</p>", drop_self, body, flags=re.S)
        body = link_rx.sub(r"\1", body)
        if e["section"] in ("arquetipos", "rasgos-de-clase", "dotes") and ("lista de conjuros elemental" in body.lower() or "lista elemental" in body.lower()):
            body = re.sub(r"(?<![>\w])((?:la )?lista (?:universal de |de )?conjuros elementales|lista elemental)",
                          lambda m: f'<a href="{{ROOT}}conjuros/{ELEMENTAL_SLUG}.html">{m.group(1)}</a>', body, count=1, flags=re.I)
        if typ == "journal" and doc["name"] == "Basic Actions":
            body = self.sort_tables(body)
        kind = self.kind_label(e)
        if e.get("dedication") and self.lvl(e) is not None:
            kind = f'{self.t.term("Dedication")} {self.lvl(e)}'
        return self.page(e["name_es"], body, 1, doc["name"], kind, glyph)

    def group(self, e):
        doc = e["doc"]; s = doc.get("system", {})
        if "_g" in e:
            return e["_g"]
        if e.get("_cgroup"):
            sec = e["_cgroup"]
            return f'{self.sec_titles.get(sec, sec)} ({self.section_en(sec)})'
        if doc.get("type") == "feat" and e["section"] == "dotes" and False:
            pass
        if doc.get("type") == "feat":
            en = {"ancestry": "Ancestry Feat", "class": "Class Feat", "skill": "Skill Feat", "general": "General Feat"}.get(s.get("category"), str(s.get("category", "")).title())
            return f"{self.t.term(en)} ({en})"
        if doc.get("type") == "feat":
            return self.t.term({"ancestry": "Ancestry Feat", "class": "Class Feat", "skill": "Skill Feat", "general": "General Feat"}.get(s.get("category"), str(s.get("category", "")).title()))
        if e["section"] == "equipo":
            en = {"equipment": "Equipment", "consumable": "Consumable", "weapon": "Weapon", "armor": "Armor", "shield": "Shield",
                  "treasure": "Treasure", "backpack": "Container", "ammo": "Ammunition", "kit": "Kit"}.get(doc["type"], doc["type"])
            return f"{self.t.term(en)} ({en})"
        if e["section"] == "equipo":
            return self.t.term({"equipment": "Equipment", "consumable": "Consumable", "weapon": "Weapon", "armor": "Armor", "shield": "Shield",
                                "treasure": "Treasure", "backpack": "Container", "ammo": "Ammunition", "kit": "Kit"}.get(doc["type"], doc["type"]))
        if e["section"] == "bestiario":
            return e["folder"].replace("-", " ").title()
        if e["section"] == "conjuros":
            return self.t.term("Cantrip" if "cantrip" in ((s.get("traits") or {}).get("value") or []) else ("Focus" if e["doc"].get("_path", "").startswith("focus") else ("Ritual" if e["doc"].get("_path", "").startswith("ritual") else "Spell")))
        return ""

    def build(self):
        self.collect()
        self.assign_slugs()
        self.index_relations()
        for e in self.entries:
            e["ok"] = e["doc"]["_ok"] if "_ok" in e["doc"] else self.tr_desc(e, self.raw_desc(e))[1]
        self.sec_titles.setdefault("companeros", "Compañeros")
        order = [s[0] for s in SECTIONS] + ["companeros", "arquetipos", "dominios", "reglas", "mazo-de-heroe"]
        self.sec_titles["rasgos"], self.sec_titles["glosario"] = self.L("Rasgos"), "Glosario"
        rest = [(s, self.sec_titles[s]) for s in order + ["rasgos", "glosario"] if s in self.sec_titles]
        self.nav = [("buscar", "Buscar")] + sorted(rest, key=lambda x: self.norm(x[1]))
        if os.path.isdir(self.out):
            shutil.rmtree(self.out)
        search = []
        by_sec = defaultdict(list)
        for e in self.entries:
            if e["doc"].get("type") == "journal" and e["section"] in ("clases", "ascendencias"):
                continue
            by_sec[e["section"]].append(e)
            self.write(e["url"], self.render_entry(e))
            search.append(e)
        self.spell_pages(by_sec.get("conjuros", []))
        for sec, es in by_sec.items():
            if sec in ("conjuros", "familiares"):
                continue
            self.write(f"{sec}/index.html", self.section_index(sec, es))
        comp_rx = re.compile(r"\b(animal companions?|companions?|eidolons?|mounts?)\b", re.I)
        fam_rx = re.compile(r"\bfamiliars?\b", re.I)
        def related_feat(e, rx):
            return e["section"] in ("dotes", "rasgos-de-clase") and (rx.search(e["doc"]["name"]) or any(
                rx.search(p.get("value", "")) for p in ((e["doc"]["system"].get("prerequisites") or {}).get("value") or []) if isinstance(p, dict)))
        comp_feats = [e for e in self.entries if related_feat(e, comp_rx)]
        fam_feats = [e for e in self.entries if related_feat(e, fam_rx)]
        for e in comp_feats + fam_feats:
            e["_cgroup"] = e["section"]
        self.write_companion_pages(by_sec.get("companeros", []), comp_feats)
        self.write_familiar_pages(fam_feats)
        for e in comp_feats + fam_feats:
            e.pop("_cgroup", None)
        if self.universal:
            self.write("ascendencias/dotes-universales.html", self.page("Dotes universales de ascendencia", self.cat_tabs("ascendencias")
                       + "<p>Dotes de ascendencia que no pertenecen a ninguna ascendencia o herencia versátil concreta.</p>" + self.list_block(self.universal, compact=True), 1))
        self.write("buscar/index.html", self.search_page())
        self.write("rasgos/index.html", self.traits_page())
        self.write("licencias/index.html", self.licenses_page())
        self.write("index.html", self.home(by_sec))
        self.write("search.json", self.search_index(search))
        self.write("glosario/index.html", self.glossary_page())
        self.write(".nojekyll", "")
        for f in glob.glob(os.path.join(HERE, "assets", "*")):
            os.makedirs(os.path.join(self.out, "assets"), exist_ok=True)
            shutil.copy(f, os.path.join(self.out, "assets"))
        print(f"{len(self.entries)} entradas, {self.untranslated} sin traducir → {self.out}")

    def opt_blocks(self, entries, kind):
        AC = self.t.babele.get("pf2e-animal-companions.AC-Feats", {})
        blocks = []
        for x in entries:
            v = AC.get(x["name"] if kind == "spec" else x.get("module")) or {}
            name = (v.get("name") or "").strip()
            if kind == "adv" and name:
                name = re.sub(r"^[Cc]ompañero (animal )?", "", name)
            name = (name[:1].upper() + name[1:]) if name else x["name"]
            body = v.get("description") or ""
            es_ok = kind == "spec" and bool(body) and is_spanish(body)
            blocks.append((x, name, body if es_ok else "", es_ok))
        return sorted(blocks, key=lambda b: self.norm(b[1]))

    def opt_html(self, x, name, body, es_ok):
        s_ = {"traits": {"rarity": x["rarity"], "value": []}, "publication": {"remaster": not x["legacy"]}}
        en = "" if name == x["name"] else f'<small class="en" lang="en">{esc(x["name"])}</small>'
        meta = f'<p class="src"><b>{self.L("Fuente")}</b> {self.src_line(x["source"])}</p>'
        if x.get("access"):
            meta += f'<p class="src"><b>{esc(self.t.term("Access", "Acceso"))}</b> {esc(self.t.term(x["access"]))}</p>'
        if es_ok:
            text = f'<div class="desc">{self.enrich(body)}</div>'
        else:
            paras = "".join(f"<p>{esc(p)}</p>" for p in x.get("paragraphs", []))
            if x.get("lead"):
                paras += f"<p>{esc(x['lead'])}</p><ul>" + "".join(f"<li>{esc(b)}</li>" for b in x["bullets"]) + "</ul>"
            self.untranslated += 1
            text = f'<p class="pending">Texto original en inglés, pendiente de traducción.</p><div class="desc" lang="en">{paras}</div>'
        return f'<section class="sub" id="{slugify(x["name"])}"><h3 class="subbar">{esc(name)}{en}</h3>{self.traits_html(s_)}{meta}{text}</section>'

    def write_companion_pages(self, companions, comp_feats):
        opts = self.comp_options
        for key, kind, fname, title, en in (("advancement", "adv", "avance", "Opciones de avance", "Advancement Options"),
                                            ("specializations", "spec", "especializados", "Compañeros especializados", "Specialized Animal Companions")):
            o = opts.get(key)
            if not o:
                continue
            blocks = self.opt_blocks(o["entries"], kind)
            done, todo = [b for b in blocks if b[3]], [b for b in blocks if not b[3]]
            if done and todo:
                body_blocks = "".join(self.opt_html(*b) for b in done) + self.bar("Por traducir (Untranslated)", "pendbar") + "".join(self.opt_html(*b) for b in todo)
            else:
                body_blocks = "".join(self.opt_html(*b) for b in blocks)
            intro = (f'<div class="catintro"><p class="src"><b>{self.L("Fuente")}</b> {self.src_line(o["source"])}</p>'
                     f'<p lang="en">{esc(o["intro"])}</p></div>')
            self.write(f"companeros/{fname}.html", self.page(title, self.comp_tabs(f"companeros/{fname}.html") + intro + body_blocks, 1, f"({en})"))
        self.write("companeros/dotes.html", self.page("Dotes de compañero", self.comp_tabs("companeros/dotes.html")
                   + f"<p>{len(comp_feats)} dotes y rasgos de clase relacionados con compañeros animales, eidolones y monturas.</p>"
                   + self.list_block(comp_feats, groups=True), 1, "(Companion Feats)"))

    def write_familiar_pages(self, fam_feats):
        abil = [e for e in self.entries if e["section"] == "familiares" and e["doc"].get("type") != "familiar"]
        spec = [e for e in self.entries if e["section"] == "familiares" and e["doc"].get("type") == "familiar"]
        ab = self.fam_abilities_index()
        used, groups = set(), []
        for key, title, en in (("familiar", "Aptitudes de familiar", "Familiar Abilities"), ("master", "Aptitudes del maestro", "Master Abilities")):
            es = [ab[n.lower()] for n in self.fam_groups.get(key, []) if n.lower() in ab]
            used |= {id(x) for x in es}
            groups.append((title, en, es))
        groups.append(("Otras aptitudes", "Other Abilities", [x for x in abil if id(x) not in used]))
        def table(es):
            rows = "".join(f'<tr {self.attrs(x)}><td><a href="{{ROOT}}{x["url"]}">{esc(x["name_es"])}</a>'
                           + ("" if x["name_es"] == x["doc"]["name"] else f'<small lang="en">{esc(x["doc"]["name"])}</small>')
                           + f'</td><td>{esc(self.summary(x))}</td></tr>' for x in sorted(es, key=lambda x: self.norm(x["name_es"])))
            return f'<div class="scroll"><table class="list"><thead><tr><th>Nombre</th><th>Resumen</th></tr></thead><tbody>{rows}</tbody></table></div>'
        body = self.fam_tabs("familiares/aptitudes.html") + f'<div class="finder">{self.finder(abil)}'
        for title, en, es in groups:
            if es:
                body += f'<section class="cardgroup">{self.bar(f"{esc(title)} <small lang=\"en\">({en})</small>", "secbar")}{table(es)}</section>'
        self.write("familiares/aptitudes.html", self.page(self.t.pack_label.get("familiar-abilities") or "Aptitudes de familiar", body + "</div>", 1, "(Familiar Abilities)"))
        # familiares específicos
        body = self.fam_tabs("familiares/especificos.html") + self.catintro("especificos") + f"<p>{len(spec)} familiares específicos.</p>" + self.card_index(spec, self.by_rarity())
        self.write("familiares/especificos.html", self.page(self.t.term("Specific Familiars", "Familiares específicos"), body, 1, "(Specific Familiars)"))
        # dotes de familiar
        self.write("familiares/dotes.html", self.page("Dotes de familiar", self.fam_tabs("familiares/dotes.html")
                   + f"<p>{len(fam_feats)} dotes y rasgos de clase relacionados con familiares.</p>" + self.list_block(fam_feats, groups=True), 1, "(Familiar Feats)"))
        # página principal
        btn = lambda path, t, en, n: f'<li><a href="{{ROOT}}{path}">{esc(t)}</a><small><span lang="en">{esc(en)}</span> · {n} entradas</small></li>'
        hub = (self.fam_tabs("familiares/index.html") + self.catintro("familiares") + '<ul class="home">'
               + btn("familiares/aptitudes.html", self.t.pack_label.get("familiar-abilities") or "Aptitudes de familiar", "Familiar Abilities", len(abil))
               + btn("familiares/especificos.html", self.t.term("Specific Familiars", "Familiares específicos"), "Specific Familiars", len(spec))
               + btn("familiares/dotes.html", "Dotes de familiar", "Familiar Feats", len(fam_feats)) + "</ul>")
        self.write("familiares/index.html", self.page("Familiares", hub, 1, "(Familiars)"))

    def section_index(self, sec, es):
        title = self.sec_titles.get(sec, sec)
        intro = f'<p>{len(es)} entradas.</p>'
        if sec == "mazo-de-heroe":
            intro = self.catintro("mazo-de-heroe") + intro
        if sec == "companeros":
            intro = self.comp_tabs("companeros/index.html") + (f'<p>{len(es)} opciones de compañero (animales, elementales, no muertos y otras criaturas que acompañan a los aventureros). '
                     'Las opciones sin nivel están disponibles desde el principio; las que indican nivel requieren haber alcanzado ese nivel.</p>')
        if sec == "ascendencias":
            core = lambda x: ((x["doc"]["system"].get("publication") or {}).get("title") or "") == "Pathfinder Player Core"
            body = self.cat_tabs(sec) + intro + self.card_index(es, [("Ascendencias básicas (Core Ancestries)", core)] + self.by_rarity())
        elif sec in ("clases", "herencias-versatiles"):
            body = (self.cat_tabs(sec) if sec != "clases" else "") + intro + self.card_index(es, self.by_rarity())
        else:
            body = intro + self.list_block(es, groups=True)
        return self.page(title, body, 1, f"({self.section_en(sec)})")

    def spell_pages(self, spells):
        trad = [(TRAD_SLUG[t], self.t.term(t.title()), f"{t.title()} Spells",
                 [x for x in spells if t in ((x["doc"]["system"].get("traits") or {}).get("traditions") or [])]) for t in TRAD_SLUG]
        # lista elemental: no está en los datos de Foundry; se carga de data/elemental-spell-list.txt (nombres de Secrets of Magic)
        keyn = lambda n: self.norm(n.replace("’", "'")).strip()
        wanted = [keyn(l) for l in open(os.path.join(HERE, "data", "elemental-spell-list.txt"), encoding="utf-8").read().splitlines() if l.strip() and not l.startswith("#")]
        byname = defaultdict(list)
        for x in spells:
            byname[keyn(x["doc"]["name"])].append(x)
        elem = [x for n in wanted for x in byname.get(n, [])]
        missing = [n for n in wanted if n not in byname]
        if missing:
            print(f"Lista elemental: {len(missing)} nombres sin conjuro en los datos: {missing}")
        trad.insert(2, (ELEMENTAL_SLUG, self.t.term("Elemental"), "Elemental Spells", elem))
        focus = [x for x in spells if "focus" in self.tr_slugs(x)]
        rit = [x for x in spells if x["doc"].get("_path", "").startswith("ritual")]
        other = [("lista-foco", self.t.term("Focus Spells", "Conjuros de foco"), "Focus Spells", focus),
                 ("lista-rituales", self.t.term("Rituals", "Rituales"), "Rituals", rit),
                 ("lista-todos", "Todos los conjuros", "All Spells", spells)]
        cls = {e["doc"]["system"].get("slug") or slugify(e["doc"]["name"]): e for e in self.entries if e["section"] == "clases"}
        for sl, title, en, es in trad + other:
            if sl == "lista-foco":  # los conjuros de foco se pueden filtrar por clase
                for x in es:
                    c = next((cls[t] for t in self.tr_slugs(x) if t in cls), None)
                    x["_g"] = f'{c["name_es"]} ({c["doc"]["name"]})' if c else ""
            intro = self.catintro(sl) + f"<p>{len(es)} entradas.</p>"
            if False:
                src = self.t.dict_value("source", "Pathfinder Secrets of Magic") or "Pathfinder Secrets of Magic"
                intro += (f'<p class="note-box">Fuente: <i class="srcv">{esc(src)}</i>, pág. 203. La usa el arquetipo '
                          f'<a href="{{ROOT}}arquetipos/elementalist-class-archetype.html">{esc(self.t.term("Elementalist", "Elementalista"))}</a>. '
                          'Incluye los conjuros de los libros de tapa dura hasta esa publicación; puedes hablar con tu DJ para añadir conjuros de otras fuentes. '
                          'Como regla general, los conjuros con los rasgos aire, tierra, fuego o agua pertenecen a la lista.</p>')
            self.write(f"conjuros/{sl}.html", self.page(title, intro + self.list_block(es, groups=True), 1, f"({en})"))
            for x in es:
                x.pop("_g", None)
        def btns(items):
            return '<ul class="home">' + "".join(f'<li><a href="{sl}.html">{esc(t)}</a><small><span lang="en">{esc(en)}</span> · {len(es)} entradas</small></li>'
                                               for sl, t, en, es in items) + "</ul>"
        body = (self.bar("Listas de conjuros <small lang=\"en\">(Spell Lists)</small>", "secbar") + btns(trad)
                + self.bar("Otras listas <small lang=\"en\">(Other Lists)</small>", "secbar") + btns(other))
        body = self.catintro("conjuros") + body
        self.write("conjuros/index.html", self.page(self.sec_titles.get("conjuros", "Conjuros"), body, 1, f'({self.section_en("conjuros")})'))

    def search_index(self, entries):
        secs = sorted({self.sec_titles.get(e["section"], "") for e in entries})
        slugs = sorted({t for e in entries for t in self.tr_slugs(e)})
        si, ti = {s: i for i, s in enumerate(secs)}, {t: i for i, t in enumerate(slugs)}
        rows = []
        for e in entries:
            rows.append([e["name_es"], e["doc"]["name"], si[self.sec_titles.get(e["section"], "")], e["url"], [ti[t] for t in self.tr_slugs(e)],
                         self.RAR.get(self.rarity(e), 0), self.lvl(e), 1 if e.get("ok", True) else 0, self.summary(e)[:140]])
        return json.dumps({"s": secs, "t": [self.trait(t) for t in slugs], "k": slugs, "e": rows}, ensure_ascii=False, separators=(",", ":"))

    def search_page(self):
        body = ('<div class="finderbar big"><input id="gq" type="search" placeholder="Busca en todo el wiki, en español o inglés…" autocomplete="off" autofocus>'
                '<select id="gs"><option value="">Todas las secciones</option></select>'
                '<select id="gr"><option value="">Cualquier rareza</option><option value="0">Común</option><option value="1">Poco común</option>'
                '<option value="2">Raro</option><option value="3">Único</option></select>'
                '<select id="gt"><option value="">Añadir rasgo…</option></select>'
                '<label class="lvl">Nivel <input id="gmin" type="number" min="-1" max="25" placeholder="mín"> – <input id="gmax" type="number" min="-1" max="25" placeholder="máx"></label></div>'
                '<div class="chips" id="gchips"></div><p id="gcount" class="fcount" aria-live="polite"></p><ol id="gres" class="gres"></ol>'
                '<button id="gmore" class="more" hidden>Mostrar más</button>')
        return self.page("Buscar", body, 1)

    def lvl(self, x):
        s = x["doc"].get("system", {})
        v = s.get("level") or (s.get("details") or {}).get("level")
        return v.get("value") if isinstance(v, dict) else None

    def traits_page(self):
        rows = []
        for key, en in sorted(self.d.trait_label.items(), key=lambda kv: self.norm(self.trait(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", kv[0]).lower()))):
            key_es_desc = self.t.trait_desc_es.get(key)
            slug = re.sub(r"(?<=[a-z])(?=[A-Z])", "-", key).lower()
            t = self.t.traits.get(slug, {})
            desc = t.get("description") or key_es_desc or self.d.trait_desc.get(key, "")
            es_ok = bool(t.get("description") or key_es_desc)
            rows.append(f'<tr id="{esc(slug)}"><td><b>{esc(self.trait(slug))}</b><small lang="en">{esc(en)}</small></td>'
                        f'<td{"" if es_ok else " lang=en"}>{self.enrich(desc)}</td></tr>')
        rows.insert(0, f'<tr id="legacy"><td><b>{esc(self.trait("legacy"))}</b><small lang="en">Legacy</small></td>'
                       '<td>Contenido publicado antes del Remaster de Pathfinder Segunda Edición. Puede usar nombres o reglas antiguas.</td></tr>')
        body = ('<p>Los rasgos son etiquetas que indican cómo interactúan las reglas con una dote, conjuro, objeto o criatura.</p>'
                '<div class="filters"><input class="tfilter" type="search" placeholder="Filtrar rasgos…"></div>'
                f'<div class="scroll"><table class="list"><thead><tr><th>Rasgo</th><th>Descripción</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
        return self.page("Rasgos", body, 1)

    def glossary_page(self):
        """Glosario: solo términos de la traducción de la comunidad, con todas sus variantes."""
        keys = {k for k in self.t.variants if self.t.cats.get(k)} | self.t.used
        groups = defaultdict(list)
        for k in keys:
            vs = self.t.all_variants(k)
            if not vs:
                continue
            for cat in sorted(self.t.cats.get(k) or {"Términos usados en el wiki"}):
                groups[cat].append((self.t.en_display.get(k, k), vs))
        parts = ['<p>Términos en inglés (como aparecen en Foundry y en los libros de Paizo) y su traducción en el proyecto comunitario '
                 '<a href="https://github.com/allnnde/pf2e-esp-translation">pf2e-esp-translation</a>, del que procede todo el texto en español del wiki. '
                 'Cuando un término se traduce de más de una forma, aparecen todas, la más usada primero.</p>'
                 '<div class="filters"><input class="tfilter" type="search" placeholder="Filtrar términos en español o inglés…"></div>']
        order = sorted(groups, key=lambda c: (c == "Términos usados en el wiki", self.norm(c)))
        for cat in order:
            rows = "".join(f'<tr><td lang="en">{esc(en)}</td><td>{" · ".join(esc(v) for v in vs)}</td></tr>'
                           for en, vs in sorted(groups[cat], key=lambda x: x[0].lower()))
            parts.append(f'<h2 class="secbar">{esc(cat)}</h2><div class="scroll"><table class="list gloss"><thead><tr><th>Inglés</th><th>Español</th></tr></thead><tbody>{rows}</tbody></table></div>')
        tr = [(en, self.trait(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", k).lower())) for k, en in self.d.trait_label.items() if self.t.trait_es.get(k)]
        if tr:
            rows = "".join(f'<tr><td lang="en">{esc(a)}</td><td>{esc(b)}</td></tr>' for a, b in sorted(set(tr)))
            parts.append(f'<h2 class="secbar">{esc(self.L("Rasgos"))}</h2><div class="scroll"><table class="list gloss"><thead><tr><th>Inglés</th><th>Español</th></tr></thead><tbody>{rows}</tbody></table></div>')
        return self.page("Glosario inglés–español", "".join(parts), 1)

    def licenses_page(self):
        body = ""
        for f in sorted(glob.glob(os.path.join(self.d.src, "static", "licenses", "*.md"))):
            body += f'<h2>{esc(os.path.basename(f)[:-3])}</h2><pre class="lic">{esc(open(f, encoding="utf-8").read())}</pre>'
        return self.page("Licencias", "<p>Este wiki reproduce contenido publicado por Paizo bajo las siguientes licencias.</p>" + body, 1)

    MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

    def changelog_html(self):
        path = os.path.join(HERE, "data", "changelog.json")
        if not os.path.exists(path):
            return ""
        out = [self.bar("Registro de cambios", "secbar"), '<div class="changelog">']
        for v in load_json(path, []):
            y, m, d = (int(x) for x in v["date"].split("-"))
            out.append(f'<section class="cl"><h3>Versión {esc(v["version"])} <small>{d} de {self.MONTHS[m - 1]} de {y}</small></h3><ul>'
                       + "".join(f"<li>{esc(c)}</li>" for c in v["changes"]) + "</ul></section>")
        return "".join(out) + "</div>"

    def home(self, by_sec):
        cards = "".join(f'<li><a href="{s}/index.html">{esc(t)}</a><small><span lang="en">{esc(self.section_en(s))}</span>'
                        f'{" · " + str(len(by_sec[s])) + " entradas" if s in by_sec else ""}</small></li>'
                        for s, t in self.nav if s in by_sec or s in ("rasgos", "glosario"))
        body = ('<form class="finderbar big" action="buscar/index.html"><input name="q" type="search" placeholder="Busca en todo el wiki, en español o inglés…">'
                '<button type="submit">Buscar</button></form><p class="lede">Referencia completa de reglas de Pathfinder Segunda Edición (Remaster): clases, ascendencias, dotes, conjuros, '
                'equipo, criaturas y reglas, con los términos en inglés siempre a mano.</p>'
                f'<ul class="home">{cards}</ul>' + self.changelog_html())
        return self.page("Pathfinder 2e", body, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="Ruta al repositorio pf2e (carpeta con system.pf2e.json y packs/)")
    ap.add_argument("--es", default="auto", help="Ruta a pf2e-esp-translation; 'auto' (por defecto) la descarga; 'none' la desactiva")
    ap.add_argument("--out", default=os.path.join(HERE, "docs"))
    a = ap.parse_args()
    es = None if a.es == "none" else (fetch_es(os.path.join(HERE, ".cache", "pf2e-es")) if a.es == "auto" else a.es)
    d = Data(a.src)
    Wiki(d, I18n(es, d.lang), a.out).build()


if __name__ == "__main__":
    main()
