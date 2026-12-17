# Simply-Music-Clerk

Organizador de bibliotecas MP3 pensado para Android (Termux): escanea, detecta duplicados, unifica artistas, repara metadata ID3 y añade carátulas.

**Regla de oro:** `dry_run` activado por defecto; la carpeta original (`input_dir`) nunca se modifica; los duplicados van a cuarentena, nunca se borran.

## Estado

- [x] Fase 1: estructura, configuración (`config.yaml`) y modelo de datos
- [x] Fase 2: escáner, normalizador de artistas y detección de duplicados (con pruebas)
- [ ] Fase 3: metadata (iTunes / MusicBrainz) y carátulas
- [ ] Fase 4: organizador, cuarentena, registro de auditoría y CLI
- [ ] Fase 5: guía de instalación y uso

## Pruebas

```bash
pip install -r requirements.txt
python -m pytest -q
```
