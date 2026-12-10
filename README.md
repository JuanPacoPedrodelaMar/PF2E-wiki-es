# Wiki de Pathfinder 2e en español

Wiki estático con todo el contenido del sistema [pf2e para Foundry VTT](https://github.com/foundryvtt/pf2e): clases, ascendencias, herencias, trasfondos, dotes, conjuros, equipo, acciones, condiciones, deidades, arquetipos, dominios, reglas (pantalla del DJ, subsistemas, reglas variantes), bestiario, peligros, rasgos y un glosario inglés–español.

Cada página muestra el nombre original en inglés bajo el título, y el buscador acepta ambos idiomas, para que puedas cruzarlo con Foundry o con los libros.

## Funciones del wiki

- Buscador general (página **Buscar** y barra lateral) en español e inglés, ordenado por relevancia, con filtros de sección, rareza, rasgos y nivel.
- Buscador con filtros en cada lista (ascendencias, herencias versátiles, clases, dotes, compañeros, conjuros, equipo…).
- Ascendencias, clases y herencias versátiles agrupadas por rareza, con sus rasgos visibles en cada tarjeta.
- Lo que aún no tiene traducción va siempre al final, bajo «Por traducir», y se muestra en inglés.
- Modo oscuro (por defecto) y claro; la elección se guarda en el dispositivo.
- Se incluye todo el contenido, también el de Pathfinder Society; solo se omiten las notas de legalidad del juego organizado («PFS Note»).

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

## De dónde sale el texto en español

El texto en español procede del proyecto comunitario [pf2e-esp-translation](https://github.com/allnnde/pf2e-esp-translation) (licencia ORC), que traduce todos los compendios del sistema pf2e para Foundry. `build.py` descarga su última versión automáticamente en cada compilación, así que el wiki se actualiza solo cuando ellos publican cambios. Su glosario de unos 4500 términos aparece en la página **Glosario** junto con los términos de reglas de `i18n/es/glossary.json`.

Opciones de `build.py`:

- `--es auto` (por defecto): descarga la traducción.
- `--es ruta/a/pf2e-esp-translation`: usa una copia local.
- `--es none`: genera el wiki solo con el texto en inglés.

### Lo que falta por traducir

Queda en inglés sobre todo el texto de algunas criaturas propias de sendas de aventuras que la comunidad aún no ha traducido (alrededor de un 6 % del total). Esas partes llevan el aviso «pendiente de traducción». Hay dos formas de completarlas:

1. Esperar a que la comunidad las traduzca (el wiki las incorporará en la siguiente compilación), o colaborar con ese proyecto.
2. Traducirlas con `translate.py`, que usa la API de Claude (de pago) y solo procesa lo que falta:

```bash
export ANTHROPIC_API_KEY=tu_clave
python3 translate.py --src ruta/a/pf2e --dry-run      # cuánto falta, por compendio
python3 translate.py --src ruta/a/pf2e --only strength-of-thousands-bestiary
```

Las traducciones propias se guardan en `i18n/es/content/` y tienen prioridad sobre las de la comunidad. Súbelas al repositorio para que se publiquen.

## Licencias

El contenido de juego es de Paizo Inc. y se publica bajo ORC u OGL 1.0a según la obra; el texto de las licencias se copia a `licencias/` en el sitio. El código del sistema pf2e es Apache 2.0. La traducción al español es del proyecto pf2e-esp-translation (ORC). Este es un proyecto de fans no oficial.
