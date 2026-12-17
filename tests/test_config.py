from pathlib import Path

import pytest

from simply_music.config import ConfigError, load_config
from simply_music.models import Action, ActionType, Plan, Track

ROOT = Path(__file__).resolve().parents[1]


def test_example_config_loads_and_defaults_to_dry_run(tmp_path):
    cfg = load_config(ROOT / "config.yaml", input_dir=tmp_path / "in", output_dir=tmp_path / "out")
    assert cfg["dry_run"] is True
    assert cfg["artists"]["aliases"]["badbunny"] == "Bad Bunny"
    assert cfg["artists"]["collaborations"] == "primary"
    assert cfg["duplicates"]["action"] == "quarantine"


@pytest.mark.parametrize("out", ["in", "in/sub"])
def test_output_inside_input_is_rejected(tmp_path, out):
    with pytest.raises(ConfigError):
        load_config(input_dir=tmp_path / "in", output_dir=tmp_path / out)


def test_input_inside_output_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(input_dir=tmp_path / "out/in", output_dir=tmp_path / "out")


def test_bad_collab_mode_is_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(input_dir=tmp_path / "a", output_dir=tmp_path / "b",
                    artists={"collaborations": "whatever"})


def test_track_missing_and_plan_summary():
    t = Track(path=Path("x.mp3"), title="Song", artist="A")
    assert t.missing == ["album", "album_artist", "year", "track_no", "genre", "cover"]
    plan = Plan()
    plan.add(Action(ActionType.COPY, Path("x.mp3"), Path("out/x.mp3")))
    plan.add(Action(ActionType.QUARANTINE, Path("y.mp3"), reason="dup"))
    assert plan.summary() == {"copy": 1, "quarantine": 1}
    assert plan.actions[0].to_log()["type"] == "copy"


def test_non_mapping_yaml_is_rejected(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("- solo\n- una lista\n")
    with pytest.raises(ConfigError):
        load_config(p, input_dir=tmp_path / "in", output_dir=tmp_path / "out")
