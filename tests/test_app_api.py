"""Fase 6: API que usa la app Android (pantallas -> Python). Todo con copias sintéticas y APIs simuladas."""
import json
import time

import pytest
from fakes import FakeResponse, image_bytes, itunes_result
from test_phase4 import snapshot

from simply_music import app_api

ITUNES_TIE = {"results": [itunes_result("Tití Me Preguntó", "Bad Bunny", "Un Verano Sin Ti", 243_700, year="2022",
                                        track=5, collection_artist="Various Artists"),
                          itunes_result("Tití Me Preguntó", "Bad Bunny", "Éxitos 2022", 243_700, year="2022",
                                        track=1, collection_artist="Various Artists")]}


@pytest.fixture
def app(tmp_path, monkeypatch, m4a):
    """Biblioteca de prueba, ajustes guardados y red simulada (iTunes solo trae recopilatorios: va a revisión)."""
    from test_phase3 import make_http
    monkeypatch.setattr(app_api, "_HTTP", make_http({"itunes.apple.com": FakeResponse(body=ITUNES_TIE),
                                                     "musicbrainz.org": FakeResponse(body={"recordings": []}),
                                                     "mzstatic.com": FakeResponse(body=image_bytes())}))
    m4a(tmp_path / "Music/Bad Bunny - Tití Me Preguntó.m4a", seconds=243, kbps=64, seed=4)
    m4a(tmp_path / "Music/90s/Bad Bunny - Tití Me Preguntó.m4a", seconds=243, kbps=64, seed=4)   # duplicado
    app_api.init(str(tmp_path / "files"))
    app_api.save_settings({"input": str(tmp_path / "Music"), "output": str(tmp_path / "Organizada"),
                           "contact": "prueba@correo.com"})
    yield tmp_path
    app_api.reset()


def wait(timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        s = json.loads(app_api.status())
        if s["state"] in ("done", "error"):
            return s
        time.sleep(0.02)
    raise AssertionError("la tarea no terminó")


def test_settings_survive_a_restart(app):
    app_api.reset()
    app_api.init(str(app / "files"))
    s = json.loads(app_api.get_settings())
    assert s["contact"] == "prueba@correo.com" and s["input"].endswith("Music")


def test_simulate_reports_progress_summary_and_review_options(app):
    before = snapshot(app / "Music")
    json.loads(app_api.simulate())
    s = wait()
    assert s["state"] == "done" and s["kind"] == "simulate", s
    r = s["result"]
    assert r["summary"]["read"] == 2 and r["summary"]["copy"] == 1 and r["summary"]["quarantine"] == 1
    row = next(x for x in r["rows"] if x["action"] == "copiar")
    assert row["metadata"] == "review" and len(row["options"]) == 2
    assert {o["album"] for o in row["options"]} == {"Un Verano Sin Ti", "Éxitos 2022"}
    assert not (app / "Organizada" / "Bad Bunny").exists()                       # simular no copia
    assert snapshot(app / "Music") == before


def test_choice_is_used_in_the_next_simulation_and_apply(app, m4a):
    from mutagen.mp4 import MP4
    app_api.simulate()
    row = next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")
    pick = next(i for i, o in enumerate(row["options"]) if o["album"] == "Un Verano Sin Ti")
    assert json.loads(app_api.choose(row["file"], pick))["ok"]
    app_api.simulate()
    row = next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")
    assert row["metadata"] == "matched" and "Un Verano Sin Ti" in row["destination"] and "elegido" in row["note"]

    before = snapshot(app / "Music")
    app_api.apply()
    s = wait()
    assert s["state"] == "done" and s["result"]["counts"]["copy"] == 1 and s["result"]["errors"] == []
    created = s["result"]["created"]
    song = next(p for p in created if p.endswith(".m4a") and "_duplicates" not in p)
    assert MP4(song).tags["\xa9alb"] == ["Un Verano Sin Ti"]
    assert snapshot(app / "Music") == before                                    # originales intactos

    runs = json.loads(app_api.runs())
    assert runs[0]["run"] == s["result"]["run_id"] and runs[0]["files"] >= 2
    preview = json.loads(app_api.undo(s["result"]["run_id"], False))
    assert preview["movable"] >= 2 and (app / "Organizada").exists()
    done = json.loads(app_api.undo(s["result"]["run_id"], True))
    assert done["moved"] == preview["movable"]
    assert not [p for p in created if __import__("os").path.exists(p)]


def test_keep_choice_leaves_the_song_without_album(app):
    app_api.simulate()
    row = next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")
    app_api.choose(row["file"], "keep")
    app_api.simulate()
    row = next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")
    assert row["metadata"] == "skipped" and "decidiste" in row["note"]
    app_api.choose(row["file"], None)                                            # se quita la elección
    app_api.simulate()
    assert next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")["metadata"] == "review"


def test_apply_needs_a_fresh_simulation(app):
    assert json.loads(app_api.apply())["error"]
    app_api.simulate()
    wait()
    app_api.save_settings({"output": str(app / "Otra")})                       # cambió la carpeta: plan viejo
    assert "simula" in json.loads(app_api.apply())["error"].lower()


def test_one_job_at_a_time_and_errors_are_reported(app):
    app_api.save_settings({"input": str(app / "no-existe")})
    app_api.simulate()
    s = wait()
    assert s["state"] == "error" and "no-existe" in s["error"]
    app_api.save_settings({"input": str(app / "Music"), "output": str(app / "Music" / "dentro")})
    app_api.simulate()
    assert "no puede" in wait()["error"]                                       # salida dentro de la entrada


def test_list_dirs_for_the_folder_picker(app):
    d = json.loads(app_api.list_dirs(str(app / "Music")))
    assert d["path"] == str(app / "Music") and d["parent"] == str(app)
    assert [x["name"] for x in d["dirs"]] == ["90s"] and d["audio_files"] == 1
    assert json.loads(app_api.list_dirs(str(app / "no-existe")))["error"]


def test_apply_after_a_choice_needs_a_new_simulation(app):
    """Lo que viste es lo que se copia: una elección nueva cambia el plan."""
    app_api.simulate()
    row = next(x for x in wait()["result"]["rows"] if x["action"] == "copiar")
    app_api.choose(row["file"], 0)
    assert "simula" in json.loads(app_api.apply())["error"].lower()
