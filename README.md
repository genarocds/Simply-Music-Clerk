# Simply-Music-Clerk

Organizador de bibliotecas de música (MP3 y M4A/AAC) pensado para Android (Termux): escanea, detecta duplicados, unifica artistas, repara las etiquetas, añade carátulas y crea una biblioteca limpia.

**Regla de oro:** la carpeta original (`input_dir`) es de solo lectura para la app. Por defecto solo **simula** y escribe un reporte. Con `--apply` crea la biblioteca limpia como **copias** en `output_dir`. Los duplicados van a cuarentena (también como copias), nada se borra, las coincidencias dudosas nunca se aplican solas y todo lo creado se puede deshacer.

## Estado

- [x] Fase 1: estructura, configuración (`config.yaml`) y modelo de datos
- [x] Fase 2: escáner, normalizador de artistas y detección de duplicados
- [x] Fase 3: metadata (iTunes / MusicBrainz), carátulas (Cover Art Archive), caché y protección de las APIs
- [x] Fase 4: organizador (copias en `output_dir`), cuarentena, registro de auditoría, deshacer, reporte CSV y comando `simply-music`
- [x] Fase 5: guía ([docs/GUIA.md](docs/GUIA.md)), soporte M4A y validación con la biblioteca real del usuario (71 M4A). Queda pendiente comprobar las carátulas en el reproductor: ver [Fase 5: alcance pendiente](#fase-5-alcance-pendiente)
- [ ] Fase 6: app Android instalable con pantallas (simular, revisar, copiar, deshacer). Compila en GitHub Actions; falta probarla en el teléfono. Ver [docs/APP.md](docs/APP.md)

## Módulos

| Módulo | Qué hace |
|---|---|
| `config.py` | Carga la configuración sobre valores por defecto y valida rutas y opciones |
| `models.py` | `Track`, `Action`, `Plan` |
| `scanner.py` | Escaneo recursivo, etiquetas ID3, bitrate/duración, hash SHA-256 solo del audio |
| `normalize.py` | Limpieza de texto, colaboraciones, alias, nombres seguros para rutas |
| `dedupe.py` | Duplicados exactos (hash) y similares (artista + título + duración) |
| `http.py` | User-Agent con contacto, timeouts, reintentos, límite de ritmo por servidor, modo sin conexión |
| `cache.py` | Caché JSON local con caducidad y escritura atómica |
| `providers.py` | iTunes Search API (primario) y MusicBrainz (secundario) |
| `matching.py` | Puntuación de confianza 0–1 y preferencia de disco (estudio, original, no en vivo...) |
| `artwork.py` | Descarga, validación del contenido, reducción a ≤1000×1000 y conversión a JPEG |
| `enrich.py` | Busca coincidencias y deja los cambios de etiquetas y carátula como acciones propuestas |
| `organizer.py` | Decide la ruta de cada copia (plantilla de carpetas, sin choques de nombres, cuarentena) |
| `executor.py` | Con `--apply`: crea las copias, llama a `tagger.py`, verifica el audio, registra y deshace |
| `tagger.py` | Escribe ID3, APIC y `cover.jpg` **sobre las copias** en `output_dir`, en el paso de ejecución de la Fase 4. Se niega a escribir dentro de `input_dir`, aunque reciba un enlace que apunte ahí |
| `report.py` | Reporte CSV por pista (UTF-8 con BOM: se abre bien en Excel) |
| `cli.py` | Comando `simply-music` (también `python -m simply_music`) |
| `analyze.py` | Vista previa de solo lectura de las Fases 2–3 (sin rutas de destino). La reemplaza `simply-music` |
| `simply_music/app_api.py` | API de la app Android: ajustes, simular en segundo plano, revisar, copiar, deshacer |
| `android/` | App Android (Chaquopy + WebView). Ver [docs/APP.md](docs/APP.md) |
| `tools/make_sample_library.py` | Crea 15 MP3 sintéticos de prueba (no es parte de la app) |

## Instalación en Android (Termux)

1. Instala **Termux** desde Google Play o desde F-Droid (f-droid.org). La versión actual de Google Play (`googleplay.2026.10.09`) se probó en Android 17 emulado y funciona; la de F-Droid no se ha probado aquí. Con cualquiera de las dos, el permiso de almacenamiento puede necesitar el paso manual del punto 3.
2. Instala las dependencias y el proyecto:

```bash
pkg update && pkg upgrade
pkg install python git python-pillow     # Pillow ya compilado para ARM: no uses pip para Pillow
termux-setup-storage                     # acepta el permiso de archivos
git clone https://github.com/genarocds/Simply-Music-Clerk.git
cd Simply-Music-Clerk
pip install -r requirements.txt          # dependencias y pytest
pip install .                            # crea el comando simply-music
python -m pytest -q                      # debe terminar en "passed"
[ -e config.local.yaml ] || cp config.yaml config.local.yaml   # tu configuración personal; no pisa una que ya exista
```

3. **Permiso de almacenamiento:** si `termux-setup-storage` no muestra ninguna ventana y después `ls "$HOME/storage/shared/"` da `Permission denied`, Android rechazó el permiso sin preguntar (pasó así en la prueba en Android 17). Dalo a mano: **Ajustes → Aplicaciones → Acceso especial de aplicaciones → Acceso a todos los archivos → Termux → activar** (en inglés: *All files access → Allow access to manage all files*). Después **cierra Termux del todo y ábrelo de nuevo**: en un teléfono real, sin reiniciar se veían las carpetas pero no los archivos (en Android emulado no hizo falta).

Requisitos: Python 3.10 o superior, `mutagen`, `requests`, `PyYAML` y `Pillow`. No necesita ffmpeg. La instalación de Termux descarga bastante: en la prueba en Android 17 emulado tardó unos 14 minutos y ocupó 1.0 GB, porque `pkg install python` trae también `clang` y `llvm`; pip compila PyYAML sin pedir nada más.

## Actualizar una instalación existente

Tus datos están fuera de lo que Git controla, así que actualizar no los toca:

| Qué | Dónde | ¿Lo toca la actualización? |
|---|---|---|
| Tu configuración | `config.local.yaml` (Git lo ignora) | No |
| Caché de metadata y carátulas | `~/.cache/simply-music` (fuera del repositorio) | No |
| Tu música | `input_dir` | No |
| Biblioteca creada, reporte, registro y papelera | `output_dir` | No |

```bash
cd ~/Simply-Music-Clerk
git status            # 1) comprueba que no hay cambios tuyos en archivos del proyecto
git checkout main
git pull
pip install .         # 2) obligatorio tras cada actualización: el comando simply-music usa la copia instalada
python -m pytest -q
```

Si `git status` muestra `modified: config.yaml`, es porque editaste el archivo del proyecto en lugar de tu copia. Pasa tus cambios a la copia antes de actualizar:

```bash
[ -e config.local.yaml ] || cp config.yaml config.local.yaml   # solo si aún no tienes copia
git diff config.yaml                    # revisa qué cambiaste y pásalo a config.local.yaml
git checkout -- config.yaml             # devuelve el archivo del proyecto a su versión original
```

No uses `git clean -fdx`: borra los archivos que Git ignora, incluido `config.local.yaml`. Evita también `git reset --hard` y `git stash pop` si no sabes exactamente qué cambiarán. Si `config.yaml` acaba con marcas `<<<<<<<`, ve a [Solución de problemas](#solución-de-problemas).

## Configuración

`config.yaml` trae todas las opciones comentadas. **No lo edites:** edita tu copia `config.local.yaml`.

```bash
nano config.local.yaml
```

- `simply-music` usa `config.local.yaml` automáticamente si existe en la carpeta donde lo corres. Si no existe, usa `config.yaml`. Incluso `--config config.yaml` se cambia a `config.local.yaml` cuando esta existe. Para usar otro archivo, pon su nombre: `--config mi-prueba.yaml`.
- `python -m simply_music.analyze` **no** busca `config.local.yaml` solo: pásalo con `--config config.local.yaml`.

Lo esencial:

| Opción | Para qué |
|---|---|
| `input_dir` | Carpeta con la música. Nunca se modifica |
| `output_dir` | Destino de la biblioteca limpia. No puede estar dentro de `input_dir` ni contenerla |
| `network.contact` | Tu email o URL real. Sin esto la app no se conecta (lo exige MusicBrainz). Va en el User-Agent de cada consulta a iTunes, MusicBrainz y Cover Art Archive |
| `network.offline` | `true` = solo usa la caché |
| `cache.dir`, `cache.ttl_days` | Dónde se guarda la caché y cuántos días dura (no puede estar dentro de `input_dir`) |
| `metadata.overwrite_fields` | Campos que se permite sobrescribir. Vacío = solo rellenar lo que falta |
| `metadata.min_match_score` / `review_min_score` | Umbrales de confianza (0.85 / 0.60) |
| `artwork.replace_existing` | `true` = reemplazar carátulas ya incrustadas |
| `artists.aliases` | Unificar nombres y proteger artistas con "," o "&" (p. ej. "Earth, Wind & Fire") |
| `layout` | Plantillas de carpetas y nombres de archivo |
| `duplicates.action` | `quarantine` (copia los duplicados a `_duplicates_quarantine/`) o `report_only` |

Opciones de red, caché, metadata y carátulas, con sus valores por defecto:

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

Sin un `network.contact` real, la app se niega a conectarse. Con `network.offline: true` o `--offline` funciona solo con la caché.

## Primera ejecución (sin tocar tu música)

Empieza con la biblioteca de muestra: 15 MP3 sintéticos que se crean en la carpeta de Termux, así que no necesitas ni el permiso de almacenamiento.

```bash
python tools/make_sample_library.py               # crea ~/simply-music-muestra (~75 MB)
nano config.local.yaml                            # input_dir: ~/simply-music-muestra
                                                  # network.contact: tu email real
simply-music --output "$HOME/simply-music-salida" # simula
```

Compara el resultado con `~/simply-music-muestra/ESPERADO.txt`. El procedimiento completo (aplicar, deshacer y después probar con copias de tus canciones) está en [docs/PRUEBA_REAL.md](docs/PRUEBA_REAL.md). Para organizar tu biblioteca completa, sigue la [guía paso a paso](docs/GUIA.md).

## Uso

Los ejemplos suponen que `config.local.yaml` ya tiene tus carpetas; `--input` y `--output` las cambian solo para esa ejecución.

**1. Simular (predeterminado).** No copia nada; muestra el resumen, unos ejemplos y escribe el reporte:

```bash
simply-music
```

```
Pistas leídas: 15 | ilegibles: 0 | grupos de duplicados: 3
Biblioteca: 12 copias | cuarentena: 3 | omitidas: 0
Metadata: 9 con etiquetas nuevas, 8 con carátula

Ejemplos de cómo quedará:
  Despacito.mp3  ->  Luis Fonsi/VIDA/09 - Despacito.mp3
  ...
Reporte: .../simply-music-salida/simply_music_report.csv

SIMULACIÓN: no se copió nada. Revisa el reporte y, si te gusta, repite con --apply.
```

Para ver dónde quedará cada canción (vista rápida; si un nombre lleva comas esa línea se descuadra, y para revisarlo a fondo conviene abrir el CSV en Excel o Google Sheets):

```bash
cut -d, -f3 "$HOME/simply-music-salida/simply_music_report.csv" | sed "s|$HOME/simply-music-salida/||"
```

**2. Aplicar.** Repite la simulación, comprueba el espacio libre y pide escribir `SI`:

```bash
simply-music --apply
```

Al terminar muestra el identificador de la corrida, por ejemplo `Corrida 20261216-221203`.

**3. Deshacer.** Nada se borra: lo creado se mueve a `_simply_music_papelera/<corrida>/` dentro de la salida.

```bash
simply-music runs                                  # lista las corridas
simply-music undo 20261216-221203                  # simula
simply-music undo 20261216-221203 --apply          # mueve a la papelera (pide SI)
```

Si la corrida usó `--output`, `runs` y `undo` necesitan **la misma** `--output`: el registro está dentro de esa carpeta. El aviso "Para deshacer" que sale al final de `--apply` ya trae el comando completo.

Opciones de `simply-music`: `--input DIR`, `--output DIR`, `--config ARCHIVO`, `--offline` (solo caché), `--no-metadata` (solo organiza), `--dry-run` (simular; es lo predeterminado), `--apply`, `--yes` (sin confirmación), `--report ARCHIVO.csv`.
`runs` acepta `--config` y `--output`; `undo` acepta `--config`, `--output`, `--apply` y `--yes`.

### Cómo queda la biblioteca

```
simply-music-salida/
├── Bad Bunny/Un verano sin ti/04 - Tití Me Preguntó.mp3
├── Bad Bunny/Un verano sin ti/cover.jpg
├── Luis Fonsi/VIDA/09 - Despacito.mp3
├── Artista Desconocido/Artista Desconocido - audio_0042.mp3
├── _duplicates_quarantine/Titi me pregunto 128.mp3     ← duplicados (copias)
├── _simply_music_papelera/                              ← solo si usaste undo
├── simply_music_report.csv
└── simply_music_audit.jsonl
```

- Plantillas en `layout` de la config. Sin número de pista se omite el `NN - `. Los `:` de un nombre se convierten en ` - `.
- Las colaboraciones van a la carpeta del artista principal (`artists.collaborations: primary`).
- Si dos canciones darían el mismo nombre (aunque solo cambien mayúsculas), la segunda queda como `... (2).mp3`. Nunca se sobrescribe un archivo existente.
- Las canciones en `review` se copian **sin** las etiquetas dudosas; aparecen en el reporte para revisarlas.
- La papelera no se vacía sola: `rm -r "$HOME/simply-music-salida/_simply_music_papelera"` cuando ya no la necesites.

### Garantías al aplicar

- El original **solo se lee**. Escribir dentro de `input_dir` está bloqueado en el código (`tagger.guard`).
- Cada copia se arma en un temporal: copia, `fsync`, etiquetas, carátula, **verificación de que el audio es idéntico al original**, y solo entonces se coloca en su sitio. Si algo falla, el temporal se borra.
- Volver a correr es seguro: lo ya copiado (mismo audio) se omite y continúa donde quedó, también tras una interrupción.
- El registro `simply_music_audit.jsonl` guarda cada archivo creado con su SHA-256. `undo` solo mueve archivos que siguen idénticos: si editaste uno después, se deja donde está.

## Cómo se elige la metadata

1. Arma la búsqueda con título, artista, álbum, artista del álbum y duración (si faltan etiquetas, usa el nombre del archivo `Artista - Título.mp3`). **Sin artista no busca**: buscar solo por título trae canciones de otros artistas.
2. Consulta iTunes. Solo si no hay un resultado seguro, consulta MusicBrainz (máx. 1 petición/seg).
3. **¿Es la canción correcta?** Puntúa cada resultado: título 50 %, artista 30 %, duración 15 %, álbum 5 %. Ignora tildes, mayúsculas, "feat." y etiquetas de remasterización ("(2019 Remaster)", "(Original Version)"). Topes: otro título u otro artista → máx. 0.50; diferencia de duración > 15 s (en vivo, remix) → máx. 0.60.
4. **¿Es el disco correcto?** Una canción sale en varios discos, así que entre los resultados seguros:
   - Si tu MP3 ya tiene álbum, se busca ese disco. Si ningún resultado es de ese disco, solo se proponen título, artista y género; nada de año, pista ni carátula de otro disco.
   - Si no tiene álbum, el orden de preferencia es: álbum de estudio antes que recopilatorio, de estudio antes que en vivo (salvo que la pista sea una versión en vivo, marcada como "(En Vivo)" o "- Live"), álbum completo antes que sencillo o EP (menos de 5 pistas; aunque el álbum sea una remasterización), original antes que reedición (un nombre con otro año, como "VERANO GASOLINA 2024"), edición normal antes que Deluxe/Bonus y, por último, el más antiguo.
   - **Confirmación con MusicBrainz** (solo si el MP3 no trae álbum y el resultado viene de iTunes): se busca la primera edición oficial de esa grabación, sin contar las grabaciones en vivo. El disco elegido solo se cambia si MusicBrainz conoce uno **más antiguo**, o si el elegido es sospechoso (en vivo, reedición o con un año anterior a la grabación). Si iTunes tiene ese disco, se usa el de iTunes; si no, el de MusicBrainz, conservando el género de iTunes. Si MusicBrainz no responde, se queda lo de iTunes. Esto añade ~1 s por canción.
   - Ediciones del mismo disco y año (13 o 18 pistas, mayúsculas distintas) no se consideran empate.
   - **Empate entre discos distintos** con la misma preferencia ("Nevermind" y el recopilatorio "Nirvana"): se elige el primer resultado de iTunes y el reporte lo anota ("empate entre discos: ... (también: ...)"). En la biblioteca real del usuario, el primero era el original en los 9 casos.
   - Si el mejor resultado es un recopilatorio, va a revisión: su año y su álbum suelen estar mal.
   - Año "imposible": solo cuenta si MusicBrainz tiene un disco de estudio o conoce una publicación claramente anterior a un recopilatorio; entonces vale la fecha más antigua conocida.
5. Resultado:
   - `matched`: se propone el cambio.
   - `review`: confianza entre 0.60 y 0.85, solo hay recopilatorios, o dos discos igual de buenos con datos distintos. Se lista con las alternativas y nunca se aplica solo.
   - `no_match`: confianza menor a 0.60, o sin artista.
6. Solo rellena campos vacíos. Para sobrescribir, hay que nombrar el campo en `metadata.overwrite_fields`.
7. Las carátulas existentes se respetan salvo `artwork.replace_existing: true`.

## Proveedores

- **iTunes Search API**: sin clave. Da título, artista, álbum, año, pista, género y carátula de 1000×1000. Límite aproximado de 20 consultas por minuto (configurado a 1 cada 3.1 s).
- **MusicBrainz**: sin clave, pero **exige un User-Agent con contacto real** y como máximo 1 consulta por segundo. No se usa para el género.
- **Cover Art Archive**: carátula de la edición de MusicBrainz (`front-1200`, reducida a 1000).

## Modo sin conexión

- `--offline` en la línea de comandos, o `network.offline: true` en la config.
- Usa solo lo guardado en la caché, aunque ya haya caducado.
- Las pistas que nunca se consultaron aparecen como `offline`: no se inventa nada.
- Si interrumpes con Ctrl+C durante la búsqueda, lo consultado hasta ese momento queda guardado (se guarda cada 25 pistas y al salir) y no se copia nada.

## Seguridad

- **Originales:** el escáner solo abre los archivos en modo lectura. `tagger.py`, que la Fase 4 usa para etiquetar las copias, resuelve enlaces y se niega a escribir dentro de `input_dir`, aunque reciba un enlace que apunte ahí. El ejecutor aplica la misma protección al destino de cada copia.
- **Enlaces simbólicos:** no se siguen; ni carpetas ni archivos enlazados entran al análisis.
- **Archivos especiales:** tuberías o dispositivos con nombre `.mp3` o `.m4a` se omiten, en vez de colgar la app.
- **Archivos que no son canciones:** `exclude` en la configuración lista patrones de nombre que se ignoran (por defecto, los mensajes de Pandora `*Curator Message*`).
- **Formatos:** `.mp3` y `.m4a` (AAC o ALAC). Un `.m4a` con otro códec o protegido (DRM) sale como ilegible y no se copia. La copia conserva la extensión del original; en M4A las etiquetas van en los átomos MP4 (`©nam`, `©ART`, `©alb`, `trkn`, `covr`...). El hash de duplicados mira solo el audio (la caja `mdat`), así que dos copias con etiquetas distintas siguen contando como duplicado exacto.
- **Rutas:** artista, álbum y título pasan por `safe_path_part`. `..`, `/` y `\` nunca forman rutas fuera de la carpeta de salida.
- **Carátulas:** máximo 10 MB descargados. Las dimensiones se revisan **antes** de decodificar: más de 4096×4096 se rechaza (protección contra "bombas de descompresión"). Los JPEG grandes se decodifican ya reducidos.
- **Respuestas de API:** se valida cada campo; un resultado mal formado se salta. Solo se aceptan URLs de carátula `https://` e IDs de MusicBrainz con formato válido.
- **Caché:** las entradas dañadas o editadas a mano se ignoran y se vuelven a consultar.
- **Escrituras atómicas:** caché, carátulas, `cover.jpg`, reporte y etiquetas se escriben en un temporal y se cambian de golpe. Si Android cierra Termux a mitad, queda la versión vieja o la nueva, nunca una a medias.

## Solución de problemas

| Síntoma | Causa y solución |
|---|---|
| `Permission denied` en `~/storage/shared` | Falta el permiso "Acceso a todos los archivos". Ver la fila siguiente |
| No sale la ventana de permiso | Android lo rechazó sin preguntar. Ajustes → Aplicaciones → Acceso especial de aplicaciones → Acceso a todos los archivos → Termux → activar. Cierra Termux del todo, ábrelo y comprueba con `ls "$HOME/storage/shared/"` |
| Se ven las carpetas pero no las canciones | Pasó en un teléfono real tras dar el permiso: cierra Termux del todo (también la notificación) y ábrelo de nuevo |
| `No puedo leer la música: no existe la carpeta` | `input_dir` mal escrito. Comprueba con `ls "$HOME/storage/shared/"` |
| `network.contact está vacío o es de ejemplo` | Pon tu email real en `config.local.yaml` o usa `--offline` |
| `... marcas de conflicto de git` | Un `git stash pop` mezcló tus cambios con los nuevos. Recupera el archivo con `git checkout HEAD -- config.yaml` y pasa tus datos a `config.local.yaml` |
| `no es YAML válido (línea N...)` | Error de escritura en la config, normalmente la sangría o un `:` de más en esa línea |
| `simply-music` hace algo distinto a lo que dice este README | Olvidaste `pip install .` después de `git pull`: el comando usa la copia instalada |
| `simply-music: command not found` | Corre `pip install .` dentro de la carpeta del proyecto, o usa `python -m simply_music` |
| `pip` falla compilando Pillow | Corre `pkg install python-pillow` y vuelve a `pip install -r requirements.txt` |
| Muchas pistas en `error` | Sin internet o servidor caído. Reintenta más tarde: lo bueno ya quedó en la caché |
| Muy lento | iTunes permite ~20 consultas/min. La segunda vez usa la caché. Para que Android no lo pause, corre `termux-wake-lock` antes |
| La app se cerró a mitad | Vuelve a correrla: la metadata se retoma desde la caché y las copias ya hechas se omiten |

## Compatibilidad con Android

- Qué está comprobado y qué falta probar en el teléfono: ver [Pruebas](#pruebas).
- **Nombres en español:** tildes y ñ, también en forma "descompuesta" (NFD), se leen y se normalizan a NFC.
- **Almacenamiento interno:** `~/storage/shared/...` tras `termux-setup-storage`.
- **Tarjeta SD:** Termux puede leerla, pero solo puede escribir en `Android/data/com.termux` de la SD. Deja `output_dir` en el almacenamiento interno.
- **Bibliotecas grandes:** el escaneo lee cada archivo completo para el hash (unos minutos por cada 10 GB). La primera búsqueda de metadata tarda ~3–4 s por canción entre iTunes y la confirmación con MusicBrainz (2,000 canciones ≈ 2 h); después la caché lo hace casi instantáneo. Al aplicar, cada archivo se copia y se vuelve a leer para verificarlo.
- **Segundo plano:** Android puede pausar Termux con la pantalla apagada. Usa `termux-wake-lock` y deja el teléfono cargando.

## Pruebas

### 1. Automáticas: Linux (GitHub Actions)

```bash
python -m pytest -q
ruff check .
```

- **Dónde corren:** GitHub Actions (Ubuntu) con Python 3.10, 3.12 y 3.13, en cada pull request y en cada push a ramas `fase-*`. Un push directo a `main` no las dispara; todo entra a `main` por pull request. El resultado está en la pestaña **Actions**.
- **Último resultado:** **163 passed** en las tres versiones de Python, más `ruff` sin errores, en el commit `b6596b3` (PR #7, guía de la Fase 5 y corrección del identificador de corrida). Antes: 162 passed en `c724123` (PR #5).
- **Qué usan:** MP3 generados por código y respuestas **simuladas** de iTunes, MusicBrainz y Cover Art Archive. No necesitan internet ni ffmpeg. No sustituyen la prueba en el teléfono.
- **Qué comprueban:** escaneo, duplicados, normalización, puntuación, elección del disco, carátulas, caché, modo sin conexión, reintentos, protección de originales, escrituras atómicas, nombres en español, organizador, copias verificadas, cuarentena, registro, deshacer, reporte y comando `simply-music`.
- **Linter:** reglas en `ruff.toml`. No está en `requirements.txt` porque en Termux pip intentaría compilarlo; en una PC: `pip install ruff`.
- Si corres las pruebas como root, una prueba de permisos sale como *skipped* (161 passed, 1 skipped): es normal.

### 2. Ejecutado de verdad en Android/Termux (por el usuario, 16-dic-2026)

| Prueba | Versión | Resultado |
|---|---|---|
| `python -m pytest -q` | Fase 3 | 56 passed |
| `python -m pytest -q` | `main` con las Fases 1–3 | 123 passed |
| `python -m pytest -q` | rama de la Fase 4, commit `6fa92af` | 158 passed |
| Vista previa (`analyze`) de la muestra sintética con iTunes y MusicBrainz **reales** | Fase 3, commit `8ed5c00` | 15 pistas, 3 grupos de duplicados, 9 `matched` (revisadas a mano: todas con el disco correcto), 3 `no_match`, 0 en revisión |
| `pip install .` | Fase 4 | Crea el comando `simply-music` |
| Simulación, `--apply` y `undo --apply` con la muestra | Fase 4, commit `d29531d` | 12 copias, 3 en cuarentena, 7 `cover.jpg`; Corazón Partío fue a un disco en vivo (error que se corrigió en `a04b204`). `undo` movió los 22 archivos a la papelera |
| Simulación y `--apply` con la muestra | Fase 4, commit `a04b204` | 12 copias, 3 en cuarentena, 8 `cover.jpg`; según el reporte, las 15 con el destino y el disco correctos |

Lo que **no** se comprobó en el teléfono: que la muestra original quedara intacta (no se corrió `md5sum`), y las pruebas automáticas añadidas después de `6fa92af`. Ambas se comprobaron después en Android emulado (ver la tabla siguiente).

### 2b. Ejecutado en Android 17 **emulado** (wasmdroid, 17-dic-2026)

Android completo (aarch64) corriendo en el navegador con [wasmdroid](https://wasmdroid.dev/), Termux de **Google Play** `googleplay.2026.10.09`, código de `main` (commit `2ef456f`). No es un teléfono físico: no comprueba tu modelo, tu batería ni tus apps de música.

| Prueba | Resultado |
|---|---|
| Instalación (`pkg install python git python-pillow`, clonar, `pip install -r requirements.txt`, `pip install .`) | Funcionó sin errores. ~14 min; 1.0 GB en Termux (incluye `clang` y `llvm`); PyYAML compilado por pip |
| `python -m pytest -q` | **162 passed** en 51 s |
| Parte A con iTunes y MusicBrainz **reales** | Mismos destinos que en el teléfono del usuario (Más, Barrio Fino, Comedia, Siembra, VIDA, 3.0...). 12 copias, 3 en cuarentena, 8 `cover.jpg` |
| `md5sum` de la muestra antes y después de `--apply` | **Sin cambios** |
| Repetir `--apply` | Nada que copiar (15 omitidas) |
| `undo --apply` | 23 archivos movidos a la papelera, ninguno borrado |
| `termux-setup-storage` | Creó `~/storage`, pero Android **rechazó el permiso sin mostrar ventana** (`appops`: `MANAGE_EXTERNAL_STORAGE rejectTime`) |
| Permiso dado a mano (Acceso a todos los archivos) y salida en `/sdcard/Música Organizada` | Funcionó sin reiniciar Termux: 15 MP3, 8 `cover.jpg`, carpetas con tildes y ñ; muestra original **sin cambios** |

### 3. Pendiente en Android/Termux

Nada de esto se puede comprobar desde Linux CI:

- [ ] `python -m pytest -q` con la versión actual de `main` en el teléfono (en Linux: 168 passed y 1 skipped; en Android emulado: 162 con `main` anterior).
- [x] Permiso de almacenamiento en el teléfono real del usuario: dado a mano ("Acceso a todos los archivos"); hizo falta cerrar y abrir Termux para ver los archivos.
- [x] Archivos **M4A reales** en el teléfono (17-dic-2026, copias de 16 canciones AAC 64 kbps sin etiquetas, nombres `Artista - Título.m4a`): 16 leídas, 15 copias, 1 duplicado en cuarentena, 14 con etiquetas y carátula (`©alb`, `trkn`, `©day`, `covr` comprobados con mutagen), 1 para revisión (remix que solo existe en recopilatorios); md5 de las copias de entrada **sin cambios**. La simulación sirvió para calibrar: empates entre ediciones del mismo disco, y recopilatorios o sencillos de MusicBrainz que hacían parecer imposible el año de iTunes.
- [x] `undo --apply` sobre esa corrida en el teléfono: 30 archivos (15 canciones, 14 `cover.jpg`, 1 de cuarentena) movidos a la papelera, ninguno borrado; md5 de las copias de entrada sin cambios. El primer intento falló porque faltó `--output`; ahora el aviso "Para deshacer" lo incluye.
- [x] **Biblioteca completa del usuario** en el teléfono (17-dic-2026, corrida `20261217-185629`): 71 M4A en `~/storage/shared/Music`; 1 mensaje de Pandora excluido, 1 archivo cortado (le faltan 444 KB) reportado como ilegible; **69 copias**, 64 con etiquetas nuevas, 62 con carátula incrustada, **58 `cover.jpg`**, 5 para revisión (solo existen en recopilatorios). Salida en `/storage/emulated/0/Música Organizada`. md5 de los originales **sin cambios**. Antes de calibrar con estos datos, la simulación dejaba 18 para revisión.
- [ ] Que el reproductor de música del teléfono muestre la carátula `covr` de las copias M4A.
- [ ] Prueba con **copias** de 10–20 canciones reales, de simular a deshacer (Parte B de [docs/PRUEBA_REAL.md](docs/PRUEBA_REAL.md)).
- [ ] Que los reproductores de música de Android vean la biblioteca y las carátulas en el almacenamiento compartido (la escritura ahí ya se comprobó en Android emulado; no había reproductor para probarlo).
- [ ] Nombres de archivo con tildes y ñ guardados por otras apps de Android.
- [ ] Una biblioteca grande: tiempo de escaneo y de copia, y comportamiento con la pantalla apagada (`termux-wake-lock`).
- [ ] Interrumpir con Ctrl+C durante la búsqueda y durante la copia, y volver a correr: debe continuar donde quedó.

## Fase 5: alcance pendiente

La Fase 5 **no añade funciones nuevas**: su objetivo es que cualquier persona pueda usar la app con su biblioteca real sin ayuda, y comprobar que funciona en ese caso.

1. **Validación con música real:** completar la lista de [Pendiente en Android/Termux](#3-pendiente-en-androidtermux) y anotar aquí los resultados reales.
2. **Calibración con esos resultados:** si aparecen coincidencias incorrectas, corregir las reglas de elección de metadata, con una prueba automática por cada caso real, como en las Fases 3 y 4.
3. **Guía de uso paso a paso:** escrita en [docs/GUIA.md](docs/GUIA.md), con ejemplos de salida reales de la prueba con la muestra. Falta validar sus pasos 5–6 con música real en un teléfono.
4. **Paso de las copias de prueba a la biblioteca completa:** incluido en la guía (espacio libre, tiempo, `termux-wake-lock` y trabajo por partes con sus limitaciones comprobadas). Pendiente de validar con una biblioteca real.
5. **Ampliar la solución de problemas** con lo que aparezca en la validación.

Fuera del alcance de la Fase 5 (ideas para más adelante, no planificadas): aprobar una por una las canciones en `review`, otros formatos (FLAC, M4A...), interfaz gráfica, identificación por huella acústica (AcoustID) y vaciado automático de la papelera.

## Licencia

[MIT](LICENSE).
