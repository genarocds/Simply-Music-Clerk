"""Fase 4: organizador, ejecución con copias, cuarentena, registro, deshacer, reporte y CLI."""
import csv
import json
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from test_phase3 import ITUNES_OK, make_cfg, make_enricher

from simply_music import cli
from simply_music.analyze import analyze
from simply_music.executor import TRASH_DIR, ExecutionError, Executor, audit_log_for, check_space, list_runs, undo
from simply_music.models import Action, ActionType, Plan, Track
from simply_music.organizer import LayoutError, build_library_plan, final_values, render


def snapshot(root: Path) -> dict:
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


def offline_cfg(tmp_path, **over):
    over.setdefault("metadata", {"enabled": False})
    return make_cfg(tmp_path, **over)


def plan_for(cfg, enricher=None):
    tracks, errors, groups, plan, results = analyze(cfg, enricher=enricher)
    build_library_plan(tracks, groups, plan, cfg)
    return plan, results, errors


# ---------- Rutas ----------

@pytest.mark.parametrize("values,template,expected", [
    ({"artist": "Bad Bunny", "album": "Un Verano Sin Ti", "title": "Tití Me Preguntó", "track": 4},
     "{artist}/{album}/{track:02d} - {title}.mp3", "Bad Bunny/Un Verano Sin Ti/04 - Tití Me Preguntó.mp3"),
    ({"artist": "Bad Bunny", "album": "Un Verano Sin Ti", "title": "Tití", "track": None},
     "{artist}/{album}/{track:02d} - {title}.mp3", "Bad Bunny/Un Verano Sin Ti/Tití.mp3"),
    ({"artist": "AC/DC", "album": None, "title": "../../etc/passwd", "track": None},
     "{artist}/{artist} - {title}.mp3", "AC_DC/AC_DC - .._.._etc_passwd.mp3"),
    ({"artist": "..", "album": None, "title": "x", "track": None}, "{artist}/{title}", "_/x.mp3"),
])
def test_render(values, template, expected):
    assert render(template, values) == Path(expected)


@pytest.mark.parametrize("template", ["{artista}/{title}.mp3", "{track:zz}.mp3", "", "/"])
def test_bad_templates_are_rejected(template):
    with pytest.raises(LayoutError):
        render(template, {"artist": "a", "album": None, "title": "t", "track": 1})


def test_final_values_use_proposed_tags_and_primary_artist(tmp_path):
    cfg = offline_cfg(tmp_path)
    t = Track(Path("x.mp3"), norm_artist="Artista Desconocido", norm_title="x")
    changes = {"artist": [None, "Daddy Yankee feat. Snow"], "album": [None, "Con Calma"],
               "title": [None, "Con Calma"], "track_no": [None, 1]}
    assert final_values(t, changes, cfg) == {"artist": "Daddy Yankee", "album": "Con Calma",
                                             "title": "Con Calma", "track": 1}


# ---------- Plan ----------

def test_plan_layout_quarantine_and_collisions(tmp_path, mp3):
    root = tmp_path / "in"
    mp3(root / "a.mp3", seed=1, title="Gasolina", artist="Daddy Yankee", album="Barrio Fino", track="5")
    mp3(root / "sub/b.mp3", seed=1, title="otra etiqueta", artist="x")          # duplicado exacto de a
    mp3(root / "c.mp3", seed=2, seconds=8, title="Intro", artist="Bad Bunny")
    mp3(root / "d.mp3", seed=3, seconds=14, title="INTRO", artist="bad bunny")  # misma ruta, otra canción
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    by = {a.source.name: a for a in plan.actions}
    out = cfg["output_dir"]
    assert by["a.mp3"].type == ActionType.COPY
    assert by["a.mp3"].target == out / "Daddy Yankee/Barrio Fino/05 - Gasolina.mp3"
    assert by["b.mp3"].type == ActionType.QUARANTINE
    assert by["b.mp3"].target == out / "_duplicates_quarantine/sub/b.mp3"
    c, d = by["c.mp3"].target, by["d.mp3"].target
    assert c.parent == d.parent == out / "Bad Bunny"                          # ni "bad bunny" ni "BAD BUNNY"
    assert c.name.casefold() != d.name.casefold()                             # sin pisarse, ni por mayúsculas
    assert {c.name.casefold(), d.name.casefold()} == {"bad bunny - intro.mp3", "bad bunny - intro (2).mp3"}


def test_report_only_duplicates_are_not_copied(tmp_path, mp3):
    mp3(tmp_path / "in/a.mp3", seed=1, title="x", artist="y")
    mp3(tmp_path / "in/b.mp3", seed=1, title="x", artist="y")
    plan, _, _ = plan_for(offline_cfg(tmp_path, duplicates={"action": "report_only"}))
    assert sorted(a.type.value for a in plan.actions) == ["copy", "skip"]


def test_existing_different_file_in_output_is_never_overwritten(tmp_path, mp3):
    mp3(tmp_path / "in/a.mp3", title="Song", artist="A")
    cfg = offline_cfg(tmp_path)
    occupied = cfg["output_dir"] / "A/A - Song.mp3"
    occupied.parent.mkdir(parents=True)
    occupied.write_bytes(b"otro archivo del usuario")
    plan, _, _ = plan_for(cfg)
    [a] = plan.actions
    assert a.type == ActionType.COPY and a.target.name == "A - Song (2).mp3"


# ---------- Simulación ----------

def test_dry_run_copies_nothing_and_writes_report(tmp_path, mp3, capsys):
    mp3(tmp_path / "in/Bad Bunny - Tití Me Preguntó.mp3")
    out = tmp_path / "out"
    before = snapshot(tmp_path / "in")
    code = cli.main(["--config", "/dev/null", "--input", str(tmp_path / "in"), "--output", str(out),
                     "--no-metadata"])
    assert code == 0 and "SIMULACIÓN" in capsys.readouterr().out
    assert [p.name for p in out.iterdir()] == ["simply_music_report.csv"]
    assert snapshot(tmp_path / "in") == before


# ---------- Aplicar ----------

def test_apply_copies_tags_covers_and_keeps_originals(tmp_path, mp3):
    f = mp3(tmp_path / "in/titi.mp3", seconds=243, title="Tití Me Preguntó", artist="Bad Bunny")
    mp3(tmp_path / "in/copia.mp3", seconds=243, title="Tití", artist="BAD BUNNY")     # duplicado exacto
    before = snapshot(tmp_path / "in")
    e, _ = make_enricher(tmp_path, ITUNES_OK)
    cfg = e.cfg
    plan, results, _ = plan_for(cfg, enricher=e)
    s = Executor(cfg, run_id="r1").run(plan)
    assert dict(s.counts) == {"copy": 1, "quarantine": 1, "cover_jpg": 1} and s.errors == []

    out = cfg["output_dir"]
    lib = out / "Bad Bunny/Un Verano Sin Ti/05 - Tití Me Preguntó.mp3"
    tags = ID3(lib)
    assert str(tags["TALB"]) == "Un Verano Sin Ti" and str(tags["TCON"]) == "Música Urbana"
    assert str(tags["TIT2"]) == "Tití Me Preguntó"                                  # no se pisó el título
    assert tags.getall("APIC") and (lib.parent / "cover.jpg").exists()
    q = next((out / "_duplicates_quarantine").iterdir())
    assert q.read_bytes() == (tmp_path / "in" / q.name).read_bytes()               # cuarentena: copia exacta
    assert snapshot(tmp_path / "in") == before                                     # originales intactos
    assert f.exists()


def test_audit_log_records_every_created_file(tmp_path, mp3):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    Executor(cfg, run_id="r1").run(plan)
    entries = audit_log_for(cfg).entries()
    ops = [e["op"] for e in entries]
    assert ops == ["run_start", "copy", "run_end"]
    copy = entries[1]
    from simply_music.executor import sha256_file
    assert copy["status"] == "ok" and sha256_file(Path(copy["target"])) == copy["sha256"]


def test_rerun_is_idempotent_and_resumes_after_interruption(tmp_path, mp3, monkeypatch):
    for i in range(3):
        mp3(tmp_path / f"in/{i}.mp3", seed=i, title=f"t{i}", artist="A")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)

    real = Executor._copy_one
    calls = {"n": 0}

    def die_on_second(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return real(self, *a, **k)

    monkeypatch.setattr(Executor, "_copy_one", die_on_second)
    with pytest.raises(KeyboardInterrupt):
        Executor(cfg, run_id="r1").run(plan)
    monkeypatch.setattr(Executor, "_copy_one", real)

    out = cfg["output_dir"]
    assert not list(out.rglob("*.tmp"))
    plan2, _, _ = plan_for(cfg)
    assert sorted(a.type.value for a in plan2.actions) == ["copy", "copy", "skip"]
    Executor(cfg, run_id="r2").run(plan2)
    plan3, _, _ = plan_for(cfg)
    assert {a.type for a in plan3.actions} == {ActionType.SKIP}


def test_failed_copy_leaves_nothing_behind(tmp_path, mp3, monkeypatch):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    import simply_music.executor as ex
    monkeypatch.setattr(ex, "audio_hash", lambda p: "otro")       # simula una copia corrupta
    s = Executor(cfg, run_id="r1").run(plan)
    assert s.counts["error"] == 1 and "no coincide" in s.errors[0][1]
    assert [p.name for p in cfg["output_dir"].rglob("*.mp3")] == []
    assert not list(cfg["output_dir"].rglob("*.tmp"))


def test_target_created_meanwhile_is_not_overwritten(tmp_path, mp3):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    target = plan.actions[0].target
    target.parent.mkdir(parents=True)
    target.write_bytes(b"llego antes")
    s = Executor(cfg, run_id="r1").run(plan)
    assert s.counts["error"] == 1 and target.read_bytes() == b"llego antes"


def test_executor_refuses_targets_inside_input(tmp_path, mp3):
    src = mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    plan = Plan([Action(ActionType.COPY, src, tmp_path / "in/evil.mp3", changes={"size": 1})])
    s = Executor(cfg, run_id="r1").run(plan)
    assert s.counts["error"] == 1 and "protegida" in s.errors[0][1]
    assert not (tmp_path / "in/evil.mp3").exists()


def test_not_enough_space(tmp_path, mp3, monkeypatch):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    import shutil
    from collections import namedtuple
    monkeypatch.setattr(shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(10, 10, 10))
    with pytest.raises(ExecutionError, match="espacio"):
        check_space(plan, cfg["output_dir"])


# ---------- Deshacer ----------

def test_undo_moves_to_trash_and_keeps_user_edits(tmp_path, mp3):
    for i in range(2):
        mp3(tmp_path / f"in/{i}.mp3", seed=i, title=f"t{i}", artist="A")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    Executor(cfg, run_id="r1").run(plan)
    out = cfg["output_dir"]
    edited, untouched = sorted(out.glob("A/*.mp3"))
    edited.write_bytes(edited.read_bytes() + b"editado")

    preview = dict(undo(cfg, "r1", apply=False))
    assert preview[str(edited)].startswith("modificado") and "movería" in preview[str(untouched)]
    assert untouched.exists()                                         # la simulación no mueve nada

    undo(cfg, "r1", apply=True)
    assert edited.exists() and not untouched.exists()
    assert (out / TRASH_DIR / "r1" / "A" / untouched.name).exists()   # nada se borró
    assert list_runs(cfg)[0]["undone"]
    with pytest.raises(ExecutionError):
        undo(cfg, "no-existe")


def test_undo_never_touches_paths_outside_output(tmp_path, mp3):
    src = mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    cfg = offline_cfg(tmp_path)
    log = audit_log_for(cfg)
    from simply_music.executor import sha256_file
    log.write(run="r9", op="copy", status="ok", target=str(src), sha256=sha256_file(src))
    log.write(run="r9", op="copy", status="ok", target=str(tmp_path / "fuera.mp3"), sha256="x")
    (tmp_path / "fuera.mp3").write_bytes(b"x")
    results = dict(undo(cfg, "r9", apply=True))
    assert "protegido" in results[str(src)] and src.exists()
    assert "fuera" in results[str(tmp_path / "fuera.mp3")] and (tmp_path / "fuera.mp3").exists()


def test_corrupt_audit_log_lines_are_ignored(tmp_path):
    cfg = offline_cfg(tmp_path)
    p = audit_log_for(cfg).path
    p.parent.mkdir(parents=True)
    p.write_text('{"run": "r1", "op": "run_start", "ts": "t"}\n{"run": "r1", "op": "co', encoding="utf-8")
    assert list_runs(cfg) == [{"run": "r1", "ts": "t", "files": 0, "undone": False}]


# ---------- Reporte ----------

def test_report_csv_opens_in_excel_with_accents(tmp_path, mp3):
    mp3(tmp_path / "in/Héctor Lavoe - El Cantante.mp3")
    (tmp_path / "in/roto.mp3").write_bytes(b"no es audio")
    out = tmp_path / "out"
    cli.main(["--config", "/dev/null", "--input", str(tmp_path / "in"), "--output", str(out), "--no-metadata"])
    raw = (out / "simply_music_report.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                                          # BOM para Excel
    rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    by = {Path(r["archivo"]).name: r for r in rows}
    assert by["Héctor Lavoe - El Cantante.mp3"]["accion"] == "copiar"
    assert "Héctor Lavoe" in by["Héctor Lavoe - El Cantante.mp3"]["destino"]
    assert by["roto.mp3"]["accion"] == "ilegible"


# ---------- CLI ----------

def run_cli(tmp_path, *extra):
    return cli.main(["--config", "/dev/null", "--input", str(tmp_path / "in"),
                     "--output", str(tmp_path / "out"), "--no-metadata", *extra])


def test_cli_apply_needs_confirmation(tmp_path, mp3, monkeypatch, capsys):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda *_: "no")
    assert run_cli(tmp_path, "--apply") == 1
    assert not list((tmp_path / "out").rglob("*.mp3"))
    monkeypatch.setattr("builtins.input", lambda *_: "si")
    assert run_cli(tmp_path, "--apply") == 0
    assert len(list((tmp_path / "out").rglob("*.mp3"))) == 1
    assert "undo" in capsys.readouterr().out


def test_cli_without_terminal_requires_yes(tmp_path, mp3, monkeypatch):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    assert run_cli(tmp_path, "--apply") == 1
    assert run_cli(tmp_path, "--apply", "--yes") == 0


def test_cli_runs_and_undo(tmp_path, mp3, capsys):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    run_cli(tmp_path, "--apply", "--yes")
    out = tmp_path / "out"
    rid = json.loads((out / "simply_music_audit.jsonl").read_text().splitlines()[0])["run"]
    capsys.readouterr()
    assert cli.main(["runs", "--config", "/dev/null", "--output", str(out)]) == 0
    assert rid in capsys.readouterr().out
    assert cli.main(["undo", rid, "--config", "/dev/null", "--output", str(out)]) == 0
    assert len(list(out.glob("y/*.mp3"))) == 1                                   # simulación
    assert cli.main(["undo", rid, "--config", "/dev/null", "--output", str(out), "--apply", "--yes"]) == 0
    assert not list(out.glob("y/*.mp3"))


@pytest.mark.parametrize("args,code", [
    (["--input", "/no/existe"], 2),
    (["--output", "IN"], 2),            # salida dentro de la entrada
])
def test_cli_config_errors(tmp_path, args, code):
    (tmp_path / "in").mkdir()
    args = [a.replace("IN", str(tmp_path / "in" / "sub")) for a in args]
    base = {"--input": str(tmp_path / "in"), "--output": str(tmp_path / "out")}
    for i in range(0, len(args), 2):
        base[args[i]] = args[i + 1]
    argv = ["--config", "/dev/null", "--no-metadata"] + [x for kv in base.items() for x in kv]
    assert cli.main(argv) == code


def test_end_to_end_sample_library(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_sample_library import build
    build(tmp_path / "in")
    before = snapshot(tmp_path / "in")
    assert run_cli(tmp_path, "--apply", "--yes") == 0
    out = tmp_path / "out"
    assert len(list(out.rglob("*.mp3"))) == 15
    assert len(list((out / "_duplicates_quarantine").glob("*.mp3"))) == 3
    assert (out / "Luis Fonsi/Luis Fonsi - Despacito.mp3").exists()
    assert (out / "Ruben Blades/Siembra/Pedro Navaja.mp3").exists()
    assert snapshot(tmp_path / "in") == before
    assert not list(out.rglob("*.tmp"))



# ---------- Config personal y config dañada ----------

def test_broken_yaml_gives_clear_error(tmp_path, capsys):
    bad = tmp_path / "c.yaml"
    bad.write_text("input_dir: x\n  contact: : :\n", encoding="utf-8")
    assert cli.main(["--config", str(bad), "--no-metadata"]) == 2
    out = capsys.readouterr().out
    assert "no es YAML válido" in out and "línea" in out


def test_git_conflict_markers_are_explained(tmp_path, capsys):
    bad = tmp_path / "c.yaml"
    bad.write_text("<<<<<<< Updated upstream\ndry_run: true\n=======\ndry_run: true\n>>>>>>> Stashed changes\n")
    assert cli.main(["--config", str(bad), "--no-metadata"]) == 2
    assert "conflicto de git" in capsys.readouterr().out


def test_config_local_is_preferred(tmp_path, mp3, monkeypatch, capsys):
    mp3(tmp_path / "in/a.mp3", title="x", artist="y")
    (tmp_path / "config.yaml").write_text("input_dir: /no/existe\n")
    (tmp_path / "config.local.yaml").write_text(
        f"input_dir: {tmp_path / 'in'}\noutput_dir: {tmp_path / 'out'}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["--no-metadata"]) == 0
    assert "SIMULACIÓN" in capsys.readouterr().out


def test_runs_in_the_same_second_get_different_ids(tmp_path, mp3, monkeypatch):
    """Encontrado al organizar por partes: dos corridas seguidas compartían identificador."""
    import simply_music.executor as ex
    monkeypatch.setattr(ex, "new_run_id", lambda: "20261217-063104")
    mp3(tmp_path / "in/a.mp3", seed=1, title="a", artist="x")
    cfg = offline_cfg(tmp_path)
    plan, _, _ = plan_for(cfg)
    first = Executor(cfg)
    first.run(plan)
    mp3(tmp_path / "in/b.mp3", seed=2, title="b", artist="x")
    plan2, _, _ = plan_for(cfg)
    second = Executor(cfg)
    second.run(plan2)
    assert (first.run_id, second.run_id) == ("20261217-063104", "20261217-063104-2")
    undo(cfg, second.run_id, apply=True)
    assert (cfg["output_dir"] / "x/x - a.mp3").exists() and not (cfg["output_dir"] / "x/x - b.mp3").exists()


@pytest.mark.parametrize("flag", ["--input", "--output"])
def test_empty_input_or_output_is_an_error_not_the_config_folder(tmp_path, flag, capsys, monkeypatch):
    """En el teléfono, '--input "$M"' con $M sin definir llegó vacío y la app usó en silencio la carpeta de
    config.local.yaml (leyó la muestra de 15 MP3 en vez de la música del usuario)."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "in").mkdir()
    argv = {"--input": str(tmp_path / "in"), "--output": str(tmp_path / "out"), flag: ""}
    assert cli.main(["--no-metadata"] + [x for kv in argv.items() for x in kv]) == 2
    assert flag in capsys.readouterr().out
    assert cli.main(["runs", flag if flag == "--output" else "--output", ""]) == 2
