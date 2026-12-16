# Simply-Music-Clerk

Organizador de bibliotecas MP3 pensado para Android (Termux): escanea, detecta duplicados, unifica artistas, repara metadata ID3 y añade carátulas.

**Regla de oro:** `dry_run` activado por defecto; la carpeta original (`input_dir`) es de solo lectura para la app; los duplicados van a cuarentena, nunca se borran; las coincidencias dudosas nunca se aplican solas.

## Estado

- [x] Fase 1: estructura, configuración (`config.yaml`) y modelo de datos
- [x] Fase 2: escáner, normalizador de artistas y detección de duplicados
- [x] Fase 3: metadata (iTunes / MusicBrainz), carátulas (Cover Art Archive), caché y protección de APIs; todo como **acciones propuestas**
- [ ] Fase 4: organizador (copias en `output_dir`), cuarentena, registro de auditoría y CLI final
- [ ] Fase 5: guía completa de instalación y uso

## Módulos

| Módulo | Qué hace |
|---|---|
| `config.py` | Carga `config.yaml` sobre valores por defecto y valida rutas y opciones |
| `models.py` | `Track`, `Action`, `Plan` |
| `scanner.py` | Escaneo recursivo, etiquetas ID3, bitrate/duración, hash SHA-256 solo del audio |
| `normalize.py` | Limpieza de texto, colaboraciones, alias, nombres seguros para rutas |
| `dedupe.py` | Duplicados exactos (hash) y similares (artista + título + duración) |
| `http.py` | User-Agent con contacto, timeouts, reintentos, límite de ritmo por servidor, modo sin conexión |
| `cache.py` | Caché JSON local con caducidad y escritura atómica |
| `providers.py` | iTunes Search API (primario) y MusicBrainz (secundario) |
| `matching.py` | Puntuación de confianza 0–1 con topes de seguridad |
| `artwork.py` | Descarga, validación del contenido, reducción a ≤1000×1000 y conversión a JPEG |
| `enrich.py` | Busca coincidencias y deja cambios de etiquetas y carátula como acciones propuestas |
| `tagger.py` | Escribe ID3/APIC/`cover.jpg` **solo fuera de `input_dir`** (lo usará la Fase 4 sobre copias) |
| `analyze.py` | Vista previa de solo lectura: escaneo + duplicados + propuestas de metadata |

## Cómo decide la Fase 3

1. Arma la búsqueda con título, artista, álbum, artista del álbum y duración (si faltan etiquetas, usa el nombre del archivo `Artista - Título.mp3`).
2. Consulta iTunes. Solo si no hay un resultado seguro consulta MusicBrainz (máx. 1 petición/seg).
3. Puntúa cada resultado: título 50 %, artista 30 %, duración 15 %, álbum 5 %. Ignora tildes, mayúsculas y "feat.".
4. Topes: otro título u otro artista → máx. 0.50; diferencia de duración > 15 s (en vivo, remix) → máx. 0.60; sin artista → máx. 0.80.
5. Resultado:
   - **≥ 0.85** y sin empate → `matched`: se propone el cambio.
   - **0.60–0.85**, o dos resultados empatados que cambiarían las etiquetas de forma distinta → `review`: solo se lista.
   - **< 0.60** → `no_match`.
6. Solo rellena campos vacíos. Para sobrescribir, hay que nombrar el campo en `metadata.overwrite_fields`.
7. Las carátulas existentes se respetan salvo `artwork.replace_existing: true`.

## Proveedores

- **iTunes Search API**: sin clave. Da título, artista, álbum, año, pista, género y carátula de 1000×1000. Límite aproximado de 20 consultas por minuto (configurado a 1 cada 3.1 s).
- **MusicBrainz**: sin clave, pero **exige un User-Agent con contacto real** y como máximo 1 consulta por segundo. No se usa para el género.
- **Cover Art Archive**: carátula de la edición de MusicBrainz (`front-1200`, reducida a 1000).

## Configuración nueva (Fase 3)

```yaml
network:
  contact: "tu-email@dominio.com"   # OBLIGATORIO para conectarse
  offline: false                    # true = solo caché
  timeout_s: 10
  retries: 2
  backoff_s: 1.0
  rate_limits_s: {musicbrainz.org: 1.1, itunes.apple.com: 3.1, coverartarchive.org: 0.5}

cache:
  dir: ~/.cache/simply-music        # nunca dentro de input_dir
  ttl_days: 30

metadata:
  providers: [itunes, musicbrainz]
  itunes_country: US
  overwrite_fields: []              # ej. [genre] para permitir corregir el género
  min_match_score: 0.85
  review_min_score: 0.60

artwork:
  max_px: 1000
  min_px: 300
  max_bytes: 10000000
  embed: true
  save_cover_jpg: true
  replace_existing: false
```

Sin `network.contact` real, la app se niega a conectarse; con `network.offline: true` funciona solo con la caché.

## Instalación en Android (Termux)

```bash
pkg update && pkg upgrade
pkg install python git python-pillow
termux-setup-storage                       # permite leer ~/storage/shared/Music
git clone https://github.com/genarocds/Simply-Music-Clerk.git
cd Simply-Music-Clerk
pip install -r requirements.txt
```

Edita `config.yaml`: pon tu email en `network.contact` y revisa `input_dir`.

## Vista previa (solo lectura)

```bash
python -m simply_music.analyze --config config.yaml           # con internet
python -m simply_music.analyze --config config.yaml --offline # solo caché
```

Muestra cuántas pistas hay, los duplicados, cuántas coincidencias encontró y la lista de casos para revisar a mano. No modifica ningún MP3: el CLI que aplica cambios llega en la Fase 4.

Desde Python:

```python
from simply_music.config import load_config
from simply_music.analyze import analyze

cfg = load_config("config.yaml")
tracks, errors, groups, plan, results = analyze(cfg)
for a in plan.actions:
    print(a.type.value, a.source.name, a.changes)
```

## Pruebas

```bash
python -m pytest -q
```

Las pruebas usan MP3 generados por código y respuestas simuladas de las APIs: no necesitan internet ni ffmpeg.
