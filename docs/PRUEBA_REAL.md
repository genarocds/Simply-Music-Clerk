# Prueba en el mundo real (segura)

**Regla:** nunca apuntes `input_dir` a tu biblioteca original durante las pruebas. Trabaja siempre con **copias**.

Hasta la Fase 3 la app solo lee y propone; aun así, este procedimiento evita riesgos desde el principio.

## Parte A — Biblioteca sintética (5 minutos, sin permisos de almacenamiento)

```bash
cd ~/Simply-Music-Clerk
python tools/make_sample_library.py ~/simply-music-muestra
cp config.yaml config-muestra.yaml
nano config-muestra.yaml
```

En `config-muestra.yaml` cambia:

```yaml
input_dir: ~/simply-music-muestra
output_dir: ~/simply-music-salida
network:
  contact: "tu-email-real@dominio.com"
```

Corre primero sin internet y después con internet:

```bash
python -m simply_music.analyze --config config-muestra.yaml --offline
python -m simply_music.analyze --config config-muestra.yaml
```

### Qué comprobar

| Comprobación | Esperado |
|---|---|
| Pistas | 15, ilegibles 0 |
| Grupos de duplicados | 3 (Tití exacto, Tití 128 kbps, Vivir Mi Vida 64 kbps) |
| `audio_0042.mp3` | `no_match` u `offline`; nunca datos inventados |
| `Canción de Prueba Ñandú.mp3` | `no_match`: es una canción inventada |
| `Pedro Navaja.mp3` | no recibe carátula nueva (ya tiene una) |
| `Corazon Partio.mp3` | el título sin tildes NO se cambia (solo se rellenan vacíos) |
| Versión en vivo | no es duplicado; `review` o `no_match` |
| Segunda corrida con internet | casi instantánea (caché) |

La lista completa está en `~/simply-music-muestra/ESPERADO.txt`. Los MP3 son silencio: no se pueden escuchar, solo sirven para probar etiquetas y duraciones.

## Parte B — Copias de tus canciones (10–20 archivos)

Requiere el permiso de almacenamiento (`termux-setup-storage`).

1. Crea una carpeta de prueba **nueva** y **copia** (no muevas) entre 10 y 20 canciones:

```bash
mkdir -p "$HOME/storage/shared/MusicaPrueba"
cp "$HOME/storage/shared/Music/Bad Bunny/Tití Me Preguntó.mp3" "$HOME/storage/shared/MusicaPrueba/"
# ...repite con otras. Usa "$HOME" y no "~" dentro de comillas: entre comillas Bash no expande "~".
ls "$HOME/storage/shared/MusicaPrueba" | wc -l
```

2. Elige copias que cubran estos casos:

- [ ] 2–3 sin etiquetas (o con etiquetas incompletas)
- [ ] 1–2 que ya tengan carátula
- [ ] 1 canción repetida (copia el mismo archivo dos veces con otro nombre)
- [ ] 1 canción repetida en otra calidad, si tienes (128 y 320 kbps)
- [ ] Música latina con tildes y ñ (artista o título)
- [ ] 1–2 con nombre de archivo incorrecto (por ejemplo `track01.mp3`)
- [ ] Colaboraciones (`feat.`, `&`)
- [ ] 1 versión en vivo o remix

3. Toma una "foto" de la carpeta antes de probar:

```bash
cd ~/storage/shared/MusicaPrueba && ls -la > ~/antes.txt && md5sum *.mp3 >> ~/antes.txt; cd -
```

4. Corre la vista previa con `input_dir: ~/storage/shared/MusicaPrueba` en tu config de prueba.

5. Comprueba que nada cambió:

```bash
cd ~/storage/shared/MusicaPrueba && ls -la > ~/despues.txt && md5sum *.mp3 >> ~/despues.txt; cd -
diff ~/antes.txt ~/despues.txt && echo "Sin cambios"
```

Debe decir **Sin cambios**.

## Qué reportar

Copia la salida completa de `analyze`, sobre todo:

- La línea `Metadata: {...}`.
- La lista "Para revisar a mano".
- Cualquier `ilegible` o error.
- Si alguna coincidencia `matched` es incorrecta: es el dato más importante para calibrar los umbrales antes de la Fase 4.
