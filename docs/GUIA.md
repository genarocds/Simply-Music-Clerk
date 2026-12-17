# Guía paso a paso: de la instalación a tu biblioteca organizada

Esta guía sirve para usar Simply Music Clerk en Android (Termux) con tu biblioteca real, sin ayuda. Si solo quieres los comandos, están en el [README](../README.md).

> **Estado de esta guía:** los pasos 1 a 4 están probados con la muestra sintética en un teléfono y en un Android 17 emulado; en este último también la salida en el almacenamiento compartido. Los pasos 5 a 7 (copias de tu música y biblioteca completa) siguen los mismos comandos, pero **todavía no se han validado con música real** en un teléfono. Si algo no sale como dice aquí, anótalo (ver [Qué reportar](PRUEBA_REAL.md#qué-reportar)).

## Qué hace y qué no hace

**Hace:**

- Lee tu carpeta de música y crea una **biblioteca nueva** con copias organizadas en carpetas `Artista/Álbum/NN - Título.mp3`.
- Completa las etiquetas que faltan (álbum, año, pista, género...) y añade carátulas, buscando en iTunes y MusicBrainz.
- Detecta duplicados y los copia aparte, a `_duplicates_quarantine/`.
- Escribe un reporte de lo que hizo con cada canción, y permite deshacer.

**No hace:**

- No modifica, mueve ni borra tu música original. Nunca.
- No borra nada: deshacer mueve los archivos a una papelera.
- No aplica cambios dudosos: los deja en el reporte para que los revises. Única excepción: si dos discos distintos empatan, usa el primero de iTunes y lo anota en el reporte (columna `nota`, "empate entre discos").
- Solo trabaja con **MP3** y **M4A** (AAC o ALAC). Otros formatos (FLAC, OGG, WMA) se ignoran.

## Qué necesitas

| Requisito | Cómo comprobarlo |
|---|---|
| Android con **Termux** (Google Play o F-Droid) | Abre Termux y comprueba que escribe. La versión de Google Play `googleplay.2026.10.09` se probó en Android 17 emulado |
| Unos 1–1.5 GB para instalar | Termux con Python ocupó 1.0 GB en la prueba (trae `clang` y `llvm`), y tardó unos 14 minutos |
| Espacio libre: el tamaño de tu música + 5 % | Ver el paso 5 |
| Internet (la primera vez) | Para buscar metadata y carátulas. Después puede trabajar sin conexión con `--offline` |
| Tiempo | La primera búsqueda tarda unos 3–4 s por canción. 2,000 canciones ≈ 2 horas. La segunda vez es casi instantánea |
| Tu email | Lo exige MusicBrainz para saber quién consulta. Viaja en cada consulta a iTunes, MusicBrainz y Cover Art Archive (en la cabecera User-Agent); la app no lo usa para nada más |

## 1. Instalar

```bash
pkg update && pkg upgrade
pkg install python git python-pillow
termux-setup-storage
git clone https://github.com/genarocds/Simply-Music-Clerk.git
cd Simply-Music-Clerk
pip install -r requirements.txt
pip install .
python -m pytest -q
```

- `termux-setup-storage` debería abrir una ventana de permiso. **En Android 17 no apareció**: Android rechazó el permiso sin preguntar. Si a ti tampoco te aparece, dalo a mano: **Ajustes → Aplicaciones → Acceso especial de aplicaciones → Acceso a todos los archivos → Termux → activar**. Después **cierra Termux del todo y ábrelo de nuevo** (en un teléfono real, sin reiniciar se veían las carpetas pero no las canciones), y `ls "$HOME/storage/shared/"` debe mostrar tus carpetas (DCIM, Download, Music...).
- La última línea debe terminar en `passed`.

## 2. Configurar

Crea tu configuración personal. Si ya existe, este comando no la toca:

```bash
[ -e config.local.yaml ] || cp config.yaml config.local.yaml
nano config.local.yaml
```

Cambia estas líneas:

```yaml
input_dir: ~/storage/shared/Music                  # dónde está tu música (solo se lee)
output_dir: ~/storage/shared/Music_Organizada      # dónde se creará la biblioteca nueva
network:
  contact: "tu-email@gmail.com"                     # tu email real
```

Guarda con **Ctrl+O** y Enter, y sal con **Ctrl+X**. En Termux, Ctrl es la tecla CTRL de la barra de arriba del teclado.

Comprueba que Termux ve tu música:

```bash
ls "$HOME/storage/shared/Music" | head
```

Si tu música está en otra carpeta (por ejemplo `Download`), pon esa en `input_dir`.

## 3. Primera prueba: la muestra sintética

Antes de tocar nada tuyo, prueba con 15 MP3 de mentira. Sigue la **Parte A** de [PRUEBA_REAL.md](PRUEBA_REAL.md). Así se veía la simulación en la prueba del 16-dic-2026:

```
Pistas leídas: 15 | ilegibles: 0 | grupos de duplicados: 3
Biblioteca: 12 copias | cuarentena: 3 | omitidas: 0
Metadata: 9 con etiquetas nuevas, 8 con carátula

Ejemplos de cómo quedará:
  Corazon Partio.mp3  ->  Alejandro Sanz/Más (Bonus Version)/03 - Corazon Partio.mp3
  Despacito.mp3  ->  Luis Fonsi/VIDA/09 - Despacito.mp3
  Héctor Lavoe - El Cantante.mp3  ->  Héctor Lavoe/Comedia/01 - El Cantante.mp3
  Pedro Navaja.mp3  ->  Ruben Blades/Siembra/Pedro Navaja.mp3
  ...
SIMULACIÓN: no se copió nada. Revisa el reporte y, si te gusta, repite con --apply.
```

## 4. Entender el resultado

| En pantalla o en el reporte | Qué significa | Qué hacer |
|---|---|---|
| `copiar` / "copias" | Va a la biblioteca nueva | Nada |
| `cuarentena` | Es un duplicado; se copia a `_duplicates_quarantine/` | Revisarlos cuando quieras; la mejor versión ya está en la biblioteca |
| `omitir` | Ya estaba copiada en una corrida anterior (mismo audio) | Nada |
| `ilegible` | El archivo está dañado, no es MP3/M4A o es un M4A protegido | Revisarlo a mano |
| metadata `matched` | Encontró la canción con seguridad; rellena lo que faltaba | Mirar unos cuantos al azar |
| metadata `review` | Dudoso: **se copia sin** las etiquetas dudosas | Revisar estas a mano |
| metadata `no_match` | No encontró nada fiable; se copia con lo que ya tenía | Normal en grabaciones raras |
| `Artista Desconocido/` | Sin artista en las etiquetas ni en el nombre del archivo | Corregir esas etiquetas con un editor y volver a correr |

**Cómo leer el reporte en el teléfono:** `simply_music_report.csv` queda en la carpeta de salida. Si la salida está en el almacenamiento compartido, ábrelo desde la app de Archivos con Google Sheets o Excel. Desde Termux, una vista rápida:

```bash
cut -d, -f3 "$HOME/storage/shared/Music_Organizada/simply_music_report.csv" | sed "s|$HOME/storage/shared/Music_Organizada/||"
```

## 5. Prueba con copias de tu música

Sigue la **Parte B** de [PRUEBA_REAL.md](PRUEBA_REAL.md): copia 10–20 canciones variadas a una carpeta de prueba, simula, aplica y comprueba con `md5sum` que la carpeta de prueba no cambió. Mira el resultado en tu reproductor.

**No pases al paso 6 hasta que este salga bien.** Si alguna canción queda con un álbum o un año incorrectos, repórtalo: sirve para corregir las reglas antes de procesar toda tu biblioteca.

## 6. Organizar tu biblioteca completa

### 6.1 Preparar

```bash
du -sh "$HOME/storage/shared/Music"         # cuánto ocupa tu música
df -h "$HOME/storage/shared"                # cuánto espacio libre hay (columna "Avail")
```

El espacio libre debe ser mayor que el tamaño de tu música más un 5 %. La app lo comprueba otra vez antes de copiar y no empieza si no cabe.

Además:

- Conecta el teléfono al cargador.
- Corre `termux-wake-lock` para que Android no pause Termux con la pantalla apagada. Al terminar, `termux-wake-unlock`.
- Usa una carpeta de salida **nueva** (por ejemplo `Music_Organizada`), no la de las pruebas.

### 6.2 Simular

```bash
cd ~/Simply-Music-Clerk
termux-wake-lock
simply-music
```

Usa `input_dir` y `output_dir` de tu `config.local.yaml`. La primera vez tarda (búsqueda de metadata); verás `Buscando metadata N/total`. Si se corta o lo interrumpes con Ctrl+C, vuelve a correrlo: retoma desde la caché.

### 6.3 Revisar

Abre el reporte (paso 4) y revisa, sobre todo:

- Las canciones en `review`.
- La carpeta `Artista Desconocido`.
- Algunos artistas que conozcas bien: ¿el álbum y el año son correctos?

Si algo está mal, no apliques todavía: repórtalo o corrige las etiquetas del original con un editor y vuelve a simular.

### 6.4 Aplicar

```bash
simply-music --apply
```

Escribe `SI` cuando lo pida. Así terminó la aplicación en la prueba con la muestra:

```
Se copiarán 15 archivos (79 MB) a .../simply-music-salida. Libre: 37915 MB. Tu carpeta original no se modifica.
¿Continuar? Escribe SI para continuar: si
Copiando 15/15

Corrida 20261216-221203: copy: 12, cover_jpg: 8, quarantine: 3
Registro: .../simply-music-salida/simply_music_audit.jsonl
Para deshacer: simply-music undo 20261216-221203 --apply
```

**Anota el identificador de la corrida** (`20261216-221203` en el ejemplo); `simply-music runs` también lo muestra.

Si la copia se corta (batería, Android cierra Termux), vuelve a correr `simply-music --apply`: lo ya copiado se omite y continúa con el resto.

### 6.5 Comprobar

- Abre `Music_Organizada` con tu reproductor. Si no aparece, busca en la app la opción de volver a escanear la música; Android puede tardar en detectar archivos nuevos.
- Escucha algunas canciones de distintas carpetas.
- Revisa `_duplicates_quarantine/`: la versión que quedó en la biblioteca debería ser la de mejor calidad.

### 6.6 Organizar por partes (solo si hace falta)

Si tu biblioteca es muy grande para una sola vez, puedes procesar subcarpetas con `--input`, usando siempre la misma salida:

```bash
simply-music --input "$HOME/storage/shared/Music/Parte1" --apply
simply-music --input "$HOME/storage/shared/Music/Parte2" --apply
```

Limitaciones comprobadas, porque cada corrida solo ve su parte:

- **Los duplicados entre partes no se detectan:** si una canción está en la Parte 1 y otra copia en la Parte 2, las dos van a la biblioteca.
- **Las variantes de un artista no se unifican entre partes:** "Bad Bunny" en una y "BAD BUNNY" en otra pueden acabar como dos carpetas.

Por eso es mejor procesar todo en una sola corrida.

## 7. Si algo sale mal: deshacer

```bash
simply-music runs                              # lista las corridas
simply-music undo ID_DE_LA_CORRIDA             # muestra qué se movería
simply-music undo ID_DE_LA_CORRIDA --apply     # lo mueve a la papelera (pide SI)
```

Así terminó el deshacer en la prueba con la muestra:

```
Mover 22 archivos a la papelera? Escribe SI para continuar: si
Movidos: 22. Nada se borró: están en la carpeta _simply_music_papelera de la salida.
```

- Solo se mueven los archivos que siguen idénticos a como los creó la app. Si editaste uno después, se deja donde está.
- La papelera no se vacía sola. Cuando estés seguro: `rm -r "$HOME/storage/shared/Music_Organizada/_simply_music_papelera"`.

## 8. Después: tu música original

La app **nunca** toca tu música original. Cuando estés satisfecho con la biblioteca nueva, decidir qué hacer con la original es cosa tuya. Lo prudente es conservarla al menos hasta haber usado la biblioteca nueva un tiempo, o guardar una copia en otro sitio (una computadora, la nube) antes de borrar nada.

## 9. Actualizar la app

Sigue [Actualizar una instalación existente](../README.md#actualizar-una-instalación-existente). En resumen:

```bash
cd ~/Simply-Music-Clerk
git status
git checkout main && git pull
pip install .
python -m pytest -q
```

Tu `config.local.yaml`, la caché y la biblioteca creada no se tocan.

## 10. Desinstalar

```bash
pip uninstall simply-music-clerk        # quita el comando simply-music
rm -r "$HOME/.cache/simply-music"       # opcional: borra la caché de metadata y carátulas
rm -r "$HOME/Simply-Music-Clerk"        # opcional: borra el código y tu config.local.yaml
```

Tu música original y la biblioteca creada no se tocan: son carpetas tuyas.
