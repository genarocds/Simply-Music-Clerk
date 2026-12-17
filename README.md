# Simply-Music-Clerk

Organizador de bibliotecas MP3 pensado para Android (Termux): escanea, detecta duplicados, unifica artistas, repara metadata ID3 y añade carátulas.

**Regla de oro:** `dry_run` activado por defecto; la carpeta original (`input_dir`) es de solo lectura para la app; los duplicados van a cuarentena, nunca se borran; las coincidencias dudosas nunca se aplican solas.

> **Cómo trabaja:** nunca toca tu carpeta original. Por defecto solo **simula** y escribe un reporte; con `--apply` crea la biblioteca limpia como **copias** en `output_dir`, y todo se puede deshacer.

## Estado

- [x] Fase 1: estructura, configuración (`config.yaml`) y modelo de datos
- [x] Fase 2: escáner, normalizador de artistas y detección de duplicados
- [x] Fase 3: metadata (iTunes / MusicBrainz), carátulas (Cover Art Archive), caché y protección de APIs; todo como **acciones propuestas**
- [x] Fase 4: organizador (copias en `output_dir`), cuarentena, registro de auditoría, deshacer, reporte CSV y comando final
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
| `organizer.py` | Decide la ruta de cada copia (plantilla de carpetas, sin choques de nombres, cuarentena) |
| `executor.py` | Crea las copias, aplica etiquetas y carátulas, verifica el audio, registra y deshace |
| `report.py` | Reporte CSV por pista (UTF-8 con BOM: se abre bien en Excel) |
| `cli.py` | Comando `simply-music` (también `python -m simply_music`) |
| `tools/make_sample_library.py` | Crea 15 MP3 sintéticos de prueba (no es parte de la app) |

## Cómo decide la Fase 3

1. Arma la búsqueda con título, artista, álbum, artista del álbum y duración (si faltan etiquetas, usa el nombre del archivo `Artista - Título.mp3`). **Sin artista no busca**: buscar solo por título trae canciones de otros artistas.
2. Consulta iTunes. Solo si no hay un resultado seguro consulta MusicBrainz (máx. 1 petición/seg).
3. **¿Es la canción correcta?** Puntúa cada resultado: título 50 %, artista 30 %, duración 15 %, álbum 5 %. Ignora tildes, mayúsculas y "feat.". Topes: otro título u otro artista → máx. 0.50; diferencia de duración > 15 s (en vivo, remix) → máx. 0.60.
4. **¿Es el disco correcto?** Una canción sale en varios discos, así que entre los resultados seguros:
   - Si tu MP3 ya tiene álbum, se busca ese disco. Si ningún resultado es de ese disco, solo se proponen título, artista y género; nada de año, pista ni carátula de otro disco.
   - Si no tiene álbum, el orden de preferencia es: álbum de estudio antes que recopilatorio, de estudio antes que en vivo (salvo que la pista sea una versión en vivo), original antes que reedición (un nombre con otro año, como "VERANO GASOLINA 2024"), álbum completo antes que sencillo o EP (menos de 5 pistas), edición normal antes que Deluxe/Bonus y, por último, el más antiguo.
   - **Confirmación con MusicBrainz** (solo si el MP3 no trae álbum): se busca la primera edición oficial de esa grabación (sin contar las grabaciones en vivo). Si iTunes también la tiene, se usa la de iTunes; si no, se usa la de MusicBrainz, conservando el género de iTunes. Si iTunes da un año anterior a la primera publicación de la grabación, va a revisión. Si MusicBrainz no responde, se queda lo de iTunes. Esto añade ~1 s por canción.
   - Si el mejor resultado es un recopilatorio, va a revisión: su año y su álbum suelen estar mal.
5. Resultado:
   - `matched`: se propone el cambio.
   - `review`: confianza entre 0.60 y 0.85, solo hay recopilatorios, o dos discos igual de buenos con datos distintos. Se lista junto con las alternativas y nunca se aplica solo.
   - `no_match`: confianza menor a 0.60, o sin artista.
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

1. Instala **Termux desde F-Droid** (f-droid.org). La versión de Google Play está abandonada y no puede pedir el permiso de almacenamiento en Android modernos. Para saber cuál tienes, corre `echo $TERMUX_VERSION`: si dice 0.101 o algo menor, es la de Google Play.
2. Instala las dependencias y el proyecto:

```bash
pkg update && pkg upgrade
pkg install python git python-pillow     # Pillow ya compilado para ARM: no uses pip para Pillow
termux-setup-storage                     # acepta el permiso de archivos
git clone https://github.com/genarocds/Simply-Music-Clerk.git
cd Simply-Music-Clerk
pip install -r requirements.txt
python -m pytest -q                      # debe terminar en "passed"
```

Requisitos: Python 3.10 o superior, `mutagen`, `requests`, `PyYAML` y `Pillow`. No necesita ffmpeg ni compilar nada.

## Primera ejecución (sin tocar tu música)

Empieza con la biblioteca de muestra. Son 15 MP3 sintéticos que se crean en la carpeta de Termux, así que no necesitas ni el permiso de almacenamiento:

```bash
python tools/make_sample_library.py               # crea ~/simply-music-muestra (~75 MB)
cp config.yaml config-muestra.yaml
nano config-muestra.yaml                          # input_dir: ~/simply-music-muestra
                                                  # network.contact: tu email real
python -m simply_music.analyze --config config-muestra.yaml --offline
python -m simply_music.analyze --config config-muestra.yaml
```

Compara el resultado con `~/simply-music-muestra/ESPERADO.txt`. El procedimiento completo, incluida la prueba con copias de tus canciones, está en [docs/PRUEBA_REAL.md](docs/PRUEBA_REAL.md).

## Uso (Fase 4)

Instálalo una vez para tener el comando `simply-music` (o usa `python -m simply_music` sin instalar):

```bash
pip install .
```

**1. Simular (predeterminado).** No copia nada; muestra el resumen y escribe el reporte:

```bash
simply-music --config config.yaml
```

```
Pistas leídas: 15 | ilegibles: 0 | grupos de duplicados: 3
Biblioteca: 12 copias | cuarentena: 3 | omitidas: 0
Metadata: 9 con etiquetas nuevas, 8 con carátula

Ejemplos de cómo quedará:
  Despacito.mp3  ->  Luis Fonsi/VIDA/09 - Despacito.mp3
  ...
Reporte: .../Music_Organizada/simply_music_report.csv
SIMULACIÓN: no se copió nada. Revisa el reporte y, si te gusta, repite con --apply.
```

**2. Aplicar.** Comprueba el espacio libre y pide escribir `SI`:

```bash
simply-music --config config.yaml --apply
```

**3. Deshacer.** Nada se borra: lo creado se mueve a `_simply_music_papelera/` dentro de la salida.

```bash
simply-music runs --config config.yaml                    # lista las corridas
simply-music undo 20261216-215117 --config config.yaml    # simula
simply-music undo 20261216-215117 --config config.yaml --apply
```

Opciones: `--input` y `--output` (cambian las carpetas de la config), `--offline` (solo caché), `--no-metadata` (solo organiza), `--yes` (sin confirmación), `--report archivo.csv`.

### Cómo queda la biblioteca

```
Music_Organizada/
├── Bad Bunny/Un verano sin ti/04 - Tití Me Preguntó.mp3
├── Bad Bunny/Un verano sin ti/cover.jpg
├── Luis Fonsi/VIDA/09 - Despacito.mp3
├── Artista Desconocido/Artista Desconocido - audio_0042.mp3
├── _duplicates_quarantine/Titi me pregunto 128.mp3     ← duplicados (copias)
├── simply_music_report.csv
└── simply_music_audit.jsonl
```

- Plantillas en `layout` de la config. Sin número de pista se omite el `NN - `.
- Las colaboraciones van a la carpeta del artista principal (`artists.collaborations: primary`).
- Si dos canciones darían el mismo nombre (aunque solo cambien mayúsculas), la segunda queda como `... (2).mp3`. Nunca se sobrescribe un archivo existente.
- Las canciones en `review` se copian **sin** las etiquetas dudosas; aparecen en el reporte para revisarlas.

### Garantías al aplicar

- El original **solo se lee**. Escribir dentro de `input_dir` está bloqueado en el código.
- Cada copia se arma en un temporal: copia, `fsync`, etiquetas, carátula, **verificación de que el audio es idéntico al original** y solo entonces se coloca en su sitio. Si algo falla, el temporal se borra.
- Volver a correr es seguro: lo ya copiado (mismo audio) se omite y continúa donde quedó, también tras una interrupción.
- El registro `simply_music_audit.jsonl` guarda cada archivo creado con su SHA-256. `undo` solo mueve archivos que siguen idénticos: si editaste uno después, se deja.

## Configuración

Todo está en `config.yaml`, comentado. **No edites ese archivo directamente:** cópialo a `config.local.yaml` y edita la copia.

```bash
cp config.yaml config.local.yaml
nano config.local.yaml
```

`simply-music` usa `config.local.yaml` automáticamente si existe. Git lo ignora, así que un `git pull` o un cambio de rama nunca chocan con tus datos.

Lo esencial:

| Opción | Para qué |
|---|---|
| `input_dir` | Carpeta con la música. Nunca se modifica |
| `output_dir` | Destino de la biblioteca limpia (Fase 4). No puede estar dentro de `input_dir` ni contenerla |
| `network.contact` | Tu email o URL real. Sin esto la app no se conecta (lo exige MusicBrainz) |
| `network.offline` | `true` = solo usa la caché |
| `cache.dir`, `cache.ttl_days` | Dónde se guarda la caché y cuántos días dura |
| `metadata.overwrite_fields` | Campos que se permite sobrescribir. Vacío = solo rellenar lo que falta |
| `metadata.min_match_score` / `review_min_score` | Umbrales de confianza (0.85 / 0.60) |
| `artwork.replace_existing` | `true` = reemplazar carátulas ya incrustadas |
| `artists.aliases` | Unificar nombres y proteger artistas con "," o "&" (p. ej. "Earth, Wind & Fire") |

## Modo sin conexión

- `--offline` en la línea de comandos, o `network.offline: true` en la config.
- Usa solo lo guardado en la caché, aunque ya haya caducado.
- Las pistas que nunca se consultaron aparecen como `offline`: no se inventa nada.
- Si interrumpes con Ctrl+C, lo consultado hasta ese momento queda guardado (se guarda cada 25 pistas y al salir).

## Seguridad

- **Originales:** el escáner solo abre en modo lectura. `tagger.py` (que usará la Fase 4) resuelve enlaces y se niega a escribir dentro de `input_dir`, aunque se le pase un enlace que apunte ahí.
- **Enlaces simbólicos:** no se siguen; ni carpetas ni archivos enlazados entran al análisis.
- **Archivos especiales:** tuberías o dispositivos con nombre `.mp3` se omiten, en vez de colgar la app.
- **Rutas:** artista, álbum y título pasan por `safe_path_part`. `..`, `/` y `\` nunca forman rutas fuera de la carpeta de salida.
- **Carátulas:** máximo 10 MB descargados. Las dimensiones se revisan **antes** de decodificar: más de 4096×4096 se rechaza (protección contra "bombas de descompresión"). Los JPEG grandes se decodifican ya reducidos.
- **Respuestas de API:** se valida cada campo; un resultado mal formado se salta. Solo se aceptan URLs de carátula `https://` e IDs de MusicBrainz con formato válido.
- **Caché:** las entradas dañadas o editadas a mano se ignoran y se vuelven a consultar.
- **Escrituras atómicas:** caché, carátulas, `cover.jpg` y etiquetas se escriben en un temporal y se cambian de golpe. Si Android cierra Termux a mitad, queda la versión vieja o la nueva, nunca una a medias.

## Solución de problemas

| Síntoma | Causa y solución |
|---|---|
| `Permission denied` en `~/storage/shared` | Falta el permiso. Ajustes → Apps → Termux → Permisos → Archivos → Permitir (o "administrar todos los archivos"), cierra Termux y corre `termux-setup-storage` |
| No sale la ventana de permiso | Termux de Google Play. Instálalo desde F-Droid |
| `No puedo leer la música: no existe la carpeta` | `input_dir` mal escrito. Comprueba con `ls ~/storage/shared/` |
| `network.contact está vacío o es de ejemplo` | Pon tu email real en `config.yaml` o usa `--offline` |
| `config.yaml ... marcas de conflicto de git` | Un `git stash pop` mezcló tus cambios con los nuevos. Recupera el archivo con `git checkout HEAD -- config.yaml` y pasa tus datos a `config.local.yaml` |
| `no es YAML válido (línea N...)` | Error de escritura en la config, normalmente la sangría o un `:` de más en esa línea |
| `pip` falla compilando Pillow | Corre `pkg install python-pillow` y vuelve a `pip install -r requirements.txt` |
| Muchas pistas en `error` | Sin internet o servidor caído. Reintenta más tarde: lo bueno ya quedó en la caché |
| Muy lento | iTunes permite ~20 consultas/min. La segunda vez usa la caché. Para que Android no lo pause, corre `termux-wake-lock` antes |
| La app se cerró a mitad | Vuelve a correrla: retoma desde la caché |

## Compatibilidad con Android

- Qué está comprobado y qué falta probar en el teléfono: ver [Pruebas](#pruebas).
- **Nombres en español:** tildes y ñ, también en forma "descompuesta" (NFD), se leen y se normalizan a NFC.
- **Almacenamiento interno:** `~/storage/shared/...` tras `termux-setup-storage`.
- **Tarjeta SD:** Termux puede leerla, pero solo puede escribir en `Android/data/com.termux` de la SD. Deja `output_dir` en el almacenamiento interno.
- **Bibliotecas grandes:** el escaneo lee cada archivo completo para el hash (unos minutos por cada 10 GB). La primera búsqueda de metadata tarda ~3 s por canción (2,000 canciones ≈ 1 h 45 min); después la caché lo hace casi instantáneo. Memoria: unos cientos de bytes por canción.
- **Segundo plano:** Android puede pausar Termux con la pantalla apagada. Usa `termux-wake-lock` y deja el teléfono cargando.

## Pruebas

### 1. Automáticas (Linux, GitHub Actions)

```bash
python -m pytest -q
```

- **Dónde corren:** en GitHub Actions (Ubuntu) con Python 3.10, 3.12 y 3.13, en cada pull request y en cada push a ramas `fase-*`. El resultado está en la pestaña **Actions** del repositorio.
- **Qué usan:** MP3 generados por código y respuestas **simuladas** de iTunes, MusicBrainz y Cover Art Archive. No necesitan internet ni ffmpeg.
- **Qué comprueban:** escaneo, duplicados, normalización, puntuación, elección del disco, carátulas, caché, modo sin conexión, reintentos, protección de originales, escrituras atómicas y nombres en español.
- **Linter:** `ruff check .` (reglas en `ruff.toml`). CI lo corre antes de las pruebas. No está en `requirements.txt` porque en Termux pip intentaría compilarlo; en una PC: `pip install ruff`.
- Si las corres como root, una prueba de permisos sale como *skipped*: es normal.

### 2. Comprobado en Android/Termux por el usuario

| Prueba | Resultado |
|---|---|
| `python -m pytest -q` en Termux (Fase 3) | 56/56 pasaron |
| `python -m pytest -q` en Termux, rama `main` (Fases 1–3) | 123/123 pasaron |
| Fase 4 en Termux con la muestra: `pip install .`, simulación, `--apply`, `undo` y nuevo `--apply` | 12 copias en carpetas Artista/Álbum correctas, 3 en cuarentena, 8 `cover.jpg`; `undo` movió los 22 archivos a la papelera; muestra original intacta |
| Biblioteca sintética (`tools/make_sample_library.py`) con iTunes y MusicBrainz **reales** | 15 pistas, 3 grupos de duplicados, 9 `matched` (todas correctas, verificadas a mano), 3 `no_match`, 0 en revisión, ningún archivo modificado |

### 3. Pendiente en Android/Termux (lo debe hacer el usuario)

Ninguna de estas cosas se puede comprobar desde Linux CI:

- [ ] Volver a correr `python -m pytest -q` en Termux con la versión actual de esta rama (incluye la Fase 4).
- [ ] Permiso de almacenamiento: `termux-setup-storage` y `ls "$HOME/storage/shared/"`. Requiere Termux de F-Droid.
- [ ] Prueba con **copias** de 10–20 canciones reales (Parte B de [docs/PRUEBA_REAL.md](docs/PRUEBA_REAL.md)), incluida la comprobación `md5sum` antes y después.
- [ ] Nombres de archivo con tildes y ñ guardados por otras apps de Android.
- [ ] Una biblioteca grande: tiempo del escaneo y comportamiento con la pantalla apagada (`termux-wake-lock`).
- [ ] Interrumpir con Ctrl+C a mitad de la búsqueda y volver a correr: debe retomar desde la caché.

## Licencia

[MIT](LICENSE).
