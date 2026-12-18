# App Android (Fase 6)

La app hace lo mismo que el comando `simply-music` de Termux, con pantallas: elegir carpetas, simular, revisar, copiar y deshacer. Por dentro usa **el mismo motor Python** (empaquetado con [Chaquopy](https://chaquo.com/chaquopy/)), así que las reglas y garantías son las mismas:

- Tu carpeta de música **solo se lee**. Única excepción: un archivo **ilegible** que tú decides **apartar** con un botón y confirmas (ver abajo).
- Simular no copia nada. "Copiar" aplica **exactamente** lo que viste en la simulación.
- Deshacer mueve los archivos a una papelera dentro de la biblioteca nueva. Nada se borra.

## Instalar

1. En el teléfono, abre GitHub con tu cuenta: repositorio **Simply-Music-Clerk → Actions → App Android**.
2. Entra en la última ejecución con ✓ verde y baja hasta **Artifacts → SimplyMusic-apk**. Se descarga un `.zip`.
3. Abre el `.zip` con la app **Archivos** y extrae `SimplyMusic-xxxxxxx.apk`.
4. Toca el `.apk`. Android pedirá permiso para "instalar apps desconocidas" desde Archivos (o Chrome): actívalo solo para esa app.
5. Abre **Simply Music** y toca **Dar permiso**. Android abre "Acceso a todos los archivos": activa Simply Music y vuelve atrás.

> La app no está en Google Play: se instala a mano (sideload). Si tu teléfono ya tiene una versión compilada con otra firma, Android no deja actualizarla: desinstala la anterior primero. Tus elecciones de revisión no se pierden, porque se guardan en la biblioteca nueva (`simply_music_choices.json`). Solo se pierden los ajustes de la app (carpetas y email).

## Primera prueba: con copias

Como con el comando, prueba primero con **copias**, no con tu biblioteca:

1. **Tu música → Cambiar**: elige una carpeta de prueba con copias, por ejemplo `MusicaPrueba`.
2. **Biblioteca nueva → Cambiar**: elige o crea una carpeta nueva, por ejemplo `Prueba App`. No uses `Música Organizada`.
3. Escribe tu email y toca **Simular**.
4. Revisa la lista: la pestaña **Para revisar** tiene las dudosas y **Empates** las que tenían varios discos. Toca una canción para elegir su disco o dejarla sin disco. Después vuelve a simular: el botón de copiar se desactiva hasta que lo hagas.
5. Toca **Copiar** y confirma. Al terminar, la app avisa a Android para que tu reproductor vea la música nueva.
6. **Historial** muestra cada copia; tocar una corrida la deshace.
7. **Tu biblioteca** (en el inicio) muestra los discos de la biblioteca nueva con sus portadas; al tocar uno se ven sus canciones ya renombradas. Buscador por artista o disco.

## Archivos ilegibles: apartar, devolver, eliminar

Un archivo que la simulación marca como **Ilegible** (por ejemplo, una descarga cortada) se puede tocar para **apartarlo**:

- **Apartar** mueve el archivo de tu música a `_ilegibles/` dentro de la biblioteca nueva, conservando sus subcarpetas. No se borra. Solo se pueden apartar archivos que la última simulación marcó como ilegibles.
- En **Archivos apartados** (en el inicio), cada archivo se puede **devolver a su sitio** (nunca sobrescribe) o **eliminar para siempre**, con una confirmación. Solo se puede eliminar lo que está en `_ilegibles/`.
- Cada movimiento y cada borrado quedan anotados en `simply_music_audit.jsonl`.

La primera simulación tarda más (consulta iTunes y MusicBrainz, una consulta por segundo). La app tiene su propia caché, separada de la de Termux.

## Compilar

Lo hace GitHub Actions (`.github/workflows/android.yml`) en cada push a ramas `fase-*` que toque `android/` o `simply_music/`, y en cada PR:

- JDK 17, Gradle 8.14.3, Android Gradle Plugin 8.13, Chaquopy 17.2, Python 3.13 (arm64-v8a y x86_64), minSdk 24.
- El paquete `simply_music/` se copia al compilar: no hay una segunda copia del motor en git.
- El flujo comprueba que el APK trae el motor, las pantallas y las librerías (mutagen, Pillow, PyYAML, requests).

En una PC con Android Studio: abre la carpeta `android/` (necesita Python 3.13 instalado para Chaquopy).

### Firma estable (opcional)

Sin configuración extra, cada compilación se firma con una clave de depuración distinta, y para actualizar hay que desinstalar. Con una firma estable las actualizaciones se instalan encima. Para eso, el repositorio necesita dos secretos de Actions:

- `SIMPLY_MUSIC_KEYSTORE_B64`: el keystore (alias `simplymusic`) en base64.
- `SIMPLY_MUSIC_KEYSTORE_PASSWORD`: su contraseña.

## Qué se probó

| Qué | Dónde | Resultado |
|---|---|---|
| API Python de la app (`simply_music/app_api.py`) | Linux CI, 14 pruebas | simular con progreso, opciones de revisión, elegir disco, copiar el plan simulado, historial, deshacer, selector de carpetas, apartar/devolver/eliminar ilegibles (solo los marcados, sin sobrescribir, borrar solo en `_ilegibles/`), biblioteca; originales sin cambios |
| Pantallas | Navegador a 390×844 con datos de ejemplo | todas, sin errores de JavaScript |
| APK | GitHub Actions | compila; trae motor, pantallas, librerías y Python 3.13 |
| App en el teléfono del usuario (17-dic-2026) | Android real | instalada; simulación de la biblioteca completa: 69 leídas, 0 para copiar (ya estaban copiadas), 1 ilegible. Vio que el título quedaba bajo la barra de estado (corregido) |
