# Prueba en el mundo real (segura)

Las Fases 1–4 están implementadas: la app escanea, propone metadata y, con `--apply`, **crea copias** organizadas en `output_dir`. La carpeta original nunca se modifica, pero en las pruebas lo comprobamos igualmente con `md5sum`.

**Reglas para probar:**

- Nunca apuntes `--input` a tu biblioteca original durante las pruebas. Usa la muestra sintética (Parte A) o **copias** de tus canciones (Parte B).
- Usa siempre una carpeta de salida **nueva** (`--output`).
- Antes de empezar, actualiza la instalación (ver "Actualizar una instalación existente" en el [README](../README.md)) y confirma que `python -m pytest -q` termina en `passed`.

Los comandos usan `--input` y `--output`, así que no hace falta editar tu `config.local.yaml` para cada prueba. Sí debe tener tu email real en `network.contact`; si no, añade `--offline` o `--no-metadata`.

## Parte A — Muestra sintética (unos 10 minutos, sin permiso de almacenamiento)

### A1. Crear la muestra y tomar la "foto" del original

```bash
cd ~/Simply-Music-Clerk
python tools/make_sample_library.py "$HOME/simply-music-muestra"   # se niega si la carpeta ya tiene archivos
(cd "$HOME/simply-music-muestra" && find . -type f -exec md5sum {} + | sort) > "$HOME/antes.txt"
```

### A2. Simular

```bash
simply-music --input "$HOME/simply-music-muestra" --output "$HOME/simply-music-salida"
cut -d, -f3 "$HOME/simply-music-salida/simply_music_report.csv" | sed "s|$HOME/simply-music-salida/||"
```

| Comprobación | Esperado |
|---|---|
| Resumen | 15 pistas, 0 ilegibles, 3 grupos de duplicados; 12 copias, 3 en cuarentena |
| Duplicados | Tití exacto, Tití 128 kbps y Vivir Mi Vida 64 kbps → `_duplicates_quarantine/` |
| `audio_0042.mp3` | `Artista Desconocido/...`, sin datos inventados |
| `Canción de Prueba Ñandú.mp3` | ninguna coincidencia: es una canción inventada |
| `Pedro Navaja.mp3` | `Ruben Blades/Siembra/`, sin carátula nueva (ya tiene una) |
| `Corazon Partio.mp3` | `Alejandro Sanz/Más (Bonus Version)/`; el título sin tildes no se cambia |
| `Tití Me Preguntó (En Vivo).mp3` | no es duplicado; se copia aparte |
| Segunda simulación | casi instantánea (caché) |

La lista completa está en `~/simply-music-muestra/ESPERADO.txt`. Los MP3 son silencio: solo sirven para probar etiquetas, duraciones y carpetas.

### A3. Aplicar y comprobar

```bash
simply-music --input "$HOME/simply-music-muestra" --output "$HOME/simply-music-salida" --apply
find "$HOME/simply-music-salida" -name "*.mp3" | sed "s|$HOME/simply-music-salida/||" | sort
find "$HOME/simply-music-salida" -name cover.jpg | wc -l
(cd "$HOME/simply-music-muestra" && find . -type f -exec md5sum {} + | sort) > "$HOME/despues.txt"
diff "$HOME/antes.txt" "$HOME/despues.txt" && echo "Sin cambios"
```

| Comprobación | Esperado |
|---|---|
| Copias en la biblioteca | 12, en carpetas `Artista/Álbum/NN - Título.mp3` o `Artista/Artista - Título.mp3` |
| Cuarentena | 3 en `_duplicates_quarantine/` |
| `cover.jpg` | uno por cada carpeta de álbum que recibió carátula (8 en la prueba del 16-dic-2026) |
| Muestra original | `diff` dice **Sin cambios** |

Repite el mismo `--apply`: debe decir **Nada que copiar**.

### A4. Deshacer

```bash
simply-music runs --output "$HOME/simply-music-salida"
simply-music undo ID_DE_LA_CORRIDA --output "$HOME/simply-music-salida"           # simula
simply-music undo ID_DE_LA_CORRIDA --output "$HOME/simply-music-salida" --apply   # pide SI
```

Todo pasa a `_simply_music_papelera/ID_DE_LA_CORRIDA/` dentro de la salida; nada se borra. Al terminar las pruebas puedes vaciarla con `rm -r "$HOME/simply-music-salida/_simply_music_papelera"`.

## Parte B — Copias de tus canciones (10–20 archivos)

Requiere el permiso de almacenamiento: `termux-setup-storage` y, si no aparece ninguna ventana, darlo a mano en **Ajustes → Aplicaciones → Acceso especial de aplicaciones → Acceso a todos los archivos → Termux**; luego cierra Termux del todo y ábrelo. Comprueba que funciona con `ls "$HOME/storage/shared/"`.

### B1. Crear la carpeta de prueba con copias

Crea una carpeta **nueva** y **copia** (no muevas) entre 10 y 20 canciones:

```bash
mkdir -p "$HOME/storage/shared/MusicaPrueba"
cp "$HOME/storage/shared/Music/Bad Bunny/Tití Me Preguntó.mp3" "$HOME/storage/shared/MusicaPrueba/"
# Si tu música es .m4a, igual: cp "$HOME/storage/shared/Music/Artista - Título.m4a" "$HOME/storage/shared/MusicaPrueba/"
# ...repite con otras. Usa "$HOME" y no "~" dentro de comillas: entre comillas Bash no expande "~".
ls "$HOME/storage/shared/MusicaPrueba" | wc -l
```

Elige copias que cubran estos casos:

- [ ] 2–3 sin etiquetas (o con etiquetas incompletas)
- [ ] 1–2 que ya tengan carátula
- [ ] 1 canción repetida (copia el mismo archivo dos veces con otro nombre)
- [ ] 1 canción repetida en otra calidad, si tienes (128 y 320 kbps)
- [ ] Música latina con tildes y ñ (artista o título)
- [ ] 1–2 con nombre de archivo incorrecto (por ejemplo `track01.mp3`)
- [ ] Colaboraciones (`feat.`, `&`)
- [ ] 1 versión en vivo o remix

### B2. Foto, simulación, aplicación y comprobación

```bash
P="$HOME/storage/shared/MusicaPrueba"
S="$HOME/storage/shared/MusicaPrueba_Organizada"
(cd "$P" && find . -type f -exec md5sum {} + | sort) > "$HOME/antes-real.txt"

simply-music --input "$P" --output "$S"                       # simular
cut -d, -f1,3,5,6 "$S/simply_music_report.csv"                # archivo, destino, metadata, confianza (ver nota)
simply-music --input "$P" --output "$S" --apply               # aplicar (pide SI)

(cd "$P" && find . -type f -exec md5sum {} + | sort) > "$HOME/despues-real.txt"
diff "$HOME/antes-real.txt" "$HOME/despues-real.txt" && echo "Sin cambios"
```

Nota: `cut` es una vista rápida. Si un nombre lleva comas (por ejemplo "Earth, Wind & Fire"), esa línea se descuadra; para revisar a fondo, abre el CSV en Excel o Google Sheets.

Debe decir **Sin cambios**. Abre después la carpeta `MusicaPrueba_Organizada` con tu reproductor de música para comprobar que ve las canciones y las carátulas.

### B3. Deshacer, si algo no te gusta

```bash
simply-music runs --output "$S"
simply-music undo ID_DE_LA_CORRIDA --output "$S" --apply
```

## Qué reportar

Copia la salida completa de la simulación y de `--apply`, y además:

- Las líneas del reporte de las canciones con un álbum o un año incorrectos. **Es el dato más importante:** sirve para corregir las reglas en la Fase 5.
- Las canciones en `review` y las que quedaron en `Artista Desconocido`.
- Cualquier canción `ilegible` o con error.
- El resultado de cada `diff` (debe ser **Sin cambios**).
- Si tu reproductor no ve la biblioteca o las carátulas.
