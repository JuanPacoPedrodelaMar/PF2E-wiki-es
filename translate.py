#!/usr/bin/env python3
"""Traduce al español el contenido del sistema pf2e usando la API de Claude y el glosario del wiki.

Guarda los resultados en i18n/es/content/<pack>.json (y los rasgos en i18n/es/traits.json).
Es reanudable: solo traduce lo que falta o lo que cambió en el original (se compara un hash).

  export ANTHROPIC_API_KEY=...
  python3 translate.py --src ../pf2e --es ../pf2e-esp-translation --dry-run   # cuánto falta por traducir
  python3 translate.py --src ../pf2e --only traits             # primero los rasgos
  python3 translate.py --src ../pf2e --only conditions,actionspf2e,classes --workers 4
  python3 translate.py --src ../pf2e                           # todo, en orden de prioridad
"""
import argparse, json, os, re, sys, threading, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from build import Data, I18n, Wiki, I18N, HERE, srchash, pascal, fetch_es

API = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
PRIORITY = ["traits", "conditionitems", "actionspf2e", "classes", "classfeatures", "ancestries", "heritages",
            "ancestryfeatures", "backgrounds", "journals", "spells-srd", "feats-srd", "equipment-srd", "deities",
            "familiar-abilities", "boons-and-curses"]
BATCH_CHARS = 9000

SYSTEM = """Eres traductor profesional de juegos de rol. Traduces contenido de Pathfinder Segunda Edición (Remaster) del inglés al español neutro, con el registro de un manual de reglas.
Reglas obligatorias:
1. Usa SIEMPRE la traducción del glosario cuando aparezca uno de sus términos (respeta mayúsculas iniciales si el término es nombre de regla, acción o condición).
2. Conserva el HTML exactamente (etiquetas, atributos y estructura). Traduce solo el texto visible.
3. No modifiques nada dentro de @UUID[...], @Check[...], @Damage[...], @Template[...], @Embed[...], @Localize[...] ni [[...]]. Sí traduce el texto entre llaves {...} que va justo después.
4. Convierte unidades de forma literal: "30 feet" -> "30 pies". No conviertas a metros.
5. Los nombres propios del mundo (dioses, lugares, PNJ) se mantienen salvo que tengan traducción establecida en el glosario.
6. Responde SOLO con un objeto JSON válido, sin texto adicional ni bloques de código: {"clave": {"name": "...", "description": "..."}, ...} con exactamente las mismas claves recibidas."""


class Translator:
    def __init__(self, args):
        self.args = args
        self.key = os.environ.get("ANTHROPIC_API_KEY")
        es = None if args.es == "none" else (fetch_es(os.path.join(HERE, ".cache", "pf2e-es")) if args.es == "auto" else args.es)
        self.t = I18n(es, Data(args.src).lang)
        self.lock = threading.Lock()
        self.terms = {k: self.t.term(self.t.en_display.get(k, k)) for k in self.t.variants}
        self.terms.update({k: v for k, v in self._trait_terms().items()})
        self.done = 0

    def _trait_terms(self):
        return {v["en"].lower(): v["name"] for v in self.t.traits.values() if v.get("en") and v.get("name")}

    def glossary_for(self, text):
        low = text.lower()
        hits = [(en, es) for en, es in self.terms.items() if len(en) > 2 and en in low and re.search(rf"\b{re.escape(en)}\b", low)]
        return "\n".join(f"{en} = {es}" for en, es in sorted(hits)[:250])

    def call(self, payload):
        body = json.dumps(payload).encode()
        for attempt in range(6):
            req = urllib.request.Request(API, data=body, headers={"x-api-key": self.key, "anthropic-version": "2023-06-01",
                                                                  "content-type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=600) as r:
                    data = json.load(r)
                return "".join(b.get("text", "") for b in data["content"])
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 529):
                    time.sleep(min(60, 5 * 2 ** attempt)); continue
                raise RuntimeError(f"HTTP {e.code}: {e.read()[:300]}")
            except urllib.error.URLError:
                time.sleep(5 * (attempt + 1))
        raise RuntimeError("La API no respondió tras varios intentos")

    def translate_batch(self, items):
        """items: dict clave -> {"name", "description"}"""
        text = json.dumps(items, ensure_ascii=False)
        gl = self.glossary_for(text)
        prompt = f"Glosario obligatorio (inglés = español):\n{gl or '(sin coincidencias)'}\n\nTraduce este JSON:\n{text}"
        out = self.call({"model": MODEL, "max_tokens": 16000, "system": SYSTEM, "messages": [{"role": "user", "content": prompt}]})
        out = re.sub(r"^```(?:json)?\s*|\s*```$", "", out.strip())
        res = json.loads(out)
        for k, v in items.items():
            n_src, n_dst = len(re.findall(r"@\w+\[", v.get("description", ""))), len(re.findall(r"@\w+\[", res.get(k, {}).get("description", "")))
            if n_src != n_dst:
                print(f"  aviso: {k} cambió el marcado ({n_src} → {n_dst})", file=sys.stderr)
        return res

    # ---------- unidades de trabajo
    def units(self):
        """Devuelve {pack: [(clave, nombre, html)]}"""
        w = Wiki(Data(self.args.src), self.t, "")
        w.collect()
        out = {}
        for e in w.entries:
            doc, s = e["doc"], e["doc"].get("system", {})
            if doc.get("type") == "npc":
                desc = (s.get("details") or {}).get("publicNotes", "")
            elif doc.get("type") == "hazard":
                desc = (s.get("details") or {}).get("description", "")
            else:
                desc = (s.get("description") or {}).get("value", "")
            lst = out.setdefault(e["pack"], [])
            if not w.bab(e).get("description"):  # ya traducido por la comunidad
                lst.append((doc["_id"], doc["name"], desc))
            if e.get("guide") and not w.bab(e, e["guide"]).get("description"):
                g = e["guide"]
                out.setdefault("journals", []).append((g["_id"], g["name"], g["system"]["description"]["value"]))
            for it in doc.get("items") or []:
                if isinstance(it, dict) and it.get("type") == "action" and not w.item_tr(e, it).get("description"):
                    lst.append((f'{doc["_id"]}.{it["_id"]}', it["name"], (it["system"].get("description") or {}).get("value", "")))
        d = w.d
        out["traits"] = [(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", k).lower(), v, d.trait_desc.get(k, "")) for k, v in d.trait_label.items()
                         if not (self.t.trait_es.get(k) and (self.t.trait_desc_es.get(k) or not d.trait_desc.get(k)))]
        return out

    def run(self):
        units = self.units()
        order = [p for p in PRIORITY if p in units] + sorted(p for p in units if p not in PRIORITY)
        if self.args.only:
            order = [p for p in order if p in self.args.only.split(",")]
        for pack in order:
            path = os.path.join(I18N, "traits.json") if pack == "traits" else os.path.join(I18N, "content", f"{pack}.json")
            cache = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
            todo = [(k, n, h) for k, n, h in units[pack] if cache.get(k, {}).get("src") != srchash(n, h)
                    and re.sub(r"<[^>]+>|@\w+\[[^\]]*\]", "", h).strip()]  # sin texto no hay nada que traducir
            chars = sum(len(n) + len(h) for _, n, h in todo)
            print(f"{pack}: {len(todo)} pendientes de {len(units[pack])} ({chars:,} caracteres)")
            if self.args.dry_run or not todo:
                continue
            if not self.key:
                sys.exit("Falta la variable de entorno ANTHROPIC_API_KEY")
            batches, cur, size = [], {}, 0
            for k, n, h in todo[: self.args.limit or None]:
                if cur and size + len(h) > BATCH_CHARS:
                    batches.append(cur); cur, size = {}, 0
                cur[k] = {"name": n, "description": h}; size += len(h) + len(n)
            if cur:
                batches.append(cur)

            def work(batch):
                try:
                    res = self.translate_batch(batch)
                except Exception as ex:  # se reintenta en la siguiente ejecución
                    print(f"  error en lote ({len(batch)} entradas): {ex}", file=sys.stderr); return
                with self.lock:
                    for k, v in batch.items():
                        if k in res:
                            cache[k] = {"en": v["name"], "name": res[k].get("name", ""), "description": res[k].get("description", ""), "src": srchash(v["name"], v["description"])}
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    tmp = path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(cache, f, ensure_ascii=False, indent=0, sort_keys=True)
                    os.replace(tmp, path)
                    self.done += len(batch)
                    print(f"  {pack}: {self.done} traducidas en esta sesión", end="\r")

            with ThreadPoolExecutor(self.args.workers) as ex:
                list(ex.map(work, batches))
            print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--es", default="auto", help="Ruta a pf2e-esp-translation ('auto' la descarga): se traduce solo lo que falta allí")
    ap.add_argument("--only", help="packs separados por comas (p. ej. traits,classes,feats-srd)")
    ap.add_argument("--limit", type=int, default=0, help="máximo de entradas por pack en esta ejecución")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    Translator(ap.parse_args()).run()
