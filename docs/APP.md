# App Android (Fase 6)

La app hace lo mismo que el comando `simply-music` de Termux, con pantallas: elegir carpetas, simular, revisar, copiar y deshacer. Por dentro usa **el mismo motor Python** (empaquetado con [Chaquopy](https://chaquo.com/chaquopy/)), así que las reglas y garantías son las mismas:

- Tu carpeta de música **solo se lee**. Nunca se modifica.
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
| API Python de la app (`simply_music/app_api.py`) | Linux CI, 8 pruebas | simular con progreso, opciones de revisión, elegir disco, copiar el plan simulado, historial, deshacer, selector de carpetas; originales sin cambios |
| Pantallas | Navegador a 390×844 con datos de ejemplo | inicio, progreso, simulación, revisión, selector de carpetas e historial, sin errores de JavaScript |
| APK | GitHub Actions | compila; trae motor, pantallas, librerías y Python 3.13 |
| **La app en un teléfono** | — | **pendiente** |
