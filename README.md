# Wiki de Pathfinder 2e en español

Wiki estático con todo el contenido del sistema [pf2e para Foundry VTT](https://github.com/foundryvtt/pf2e): clases, ascendencias, herencias, trasfondos, dotes, conjuros, equipo, acciones, condiciones, deidades, arquetipos, dominios, reglas (pantalla del DJ, subsistemas, reglas variantes), bestiario, peligros, rasgos y un glosario inglés–español.

Cada página muestra el nombre original en inglés bajo el título, y el buscador acepta ambos idiomas, para que puedas cruzarlo con Foundry o con los libros.

## Estructura

| Ruta | Qué es |
|---|---|
| `build.py` | Genera el sitio desde el repositorio pf2e. Sin dependencias. |
| `translate.py` | Traduce el contenido con la API de Claude, respetando el glosario. Reanudable. |
| `i18n/es/glossary.json` | Glosario de términos de reglas (edítalo a tu gusto: el wiki y las traducciones lo usan). |
| `i18n/es/traits.json` | Traducción de rasgos (la crea `translate.py --only traits`). |
| `i18n/es/content/*.json` | Traducciones por compendio, con un hash del original para detectar cambios. |
| `assets/` | CSS y JS del sitio. |
| `.github/workflows/pages.yml` | Compila y publica en GitHub Pages en cada push. |

## Publicar en GitHub Pages

1. Sube esta carpeta a un repositorio nuevo (rama `main`).
2. En **Settings → Pages**, elige **Source: GitHub Actions**.
3. Cada push descarga `foundryvtt/pf2e` (rama `v14-dev`, cambiable en `PF2E_REF`), genera el sitio y lo publica.

Para probarlo en local:

```bash
python3 build.py --src ruta/a/pf2e --out docs
python3 -m http.server -d docs 8000     # abre http://localhost:8000
```

## Traducir el contenido

El repositorio pf2e solo trae el texto en inglés (≈ 26 000 entradas, más de 4 millones de palabras). El wiki muestra la interfaz, los datos de reglas (nivel, rango, rasgos, tiradas, CD, daño, áreas…) y los nombres del glosario en español desde el primer momento; las descripciones aparecen en inglés, marcadas como «pendiente de traducción», hasta que se traducen.

```bash
export ANTHROPIC_API_KEY=tu_clave
python3 translate.py --src ruta/a/pf2e --dry-run                    # volumen pendiente por compendio
python3 translate.py --src ruta/a/pf2e --only traits                # 1.º rasgos (alimentan el glosario)
python3 translate.py --src ruta/a/pf2e --only conditionitems,actionspf2e,classes,ancestries,heritages
python3 translate.py --src ruta/a/pf2e                               # el resto, por orden de prioridad
```

- El glosario se inyecta en cada petición, así que «Off-Guard» siempre será «Desprevenido», etc. Si cambias un término, borra las entradas afectadas de `i18n/es/content/` y vuelve a ejecutar.
- Es reanudable: si lo cortas, continúa donde lo dejó. Cuando pf2e actualiza un texto, solo se retraduce ese.
- Modelo configurable con `CLAUDE_MODEL`. Revisa el coste con `--dry-run` y `--limit` antes de lanzar todo; el contenido completo es un volumen grande.
- Haz commit de `i18n/` para que GitHub Actions publique las traducciones.

## Licencias

El contenido de juego es de Paizo Inc. y se publica bajo ORC u OGL 1.0a según la obra; el texto de las licencias se copia a `licencias/` en el sitio. El código del sistema pf2e es Apache 2.0. Este es un proyecto de fans no oficial.
