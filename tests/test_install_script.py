import subprocess


def test_install_script_copies_mod(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    result = subprocess.run(
        ["bash", "scripts/install_mod.sh", str(game)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert (game / "mods" / "timebox" / "mod.conf").exists()
    assert (game / "mods" / "timebox" / "init.lua").exists()
    assert "secure.http_mods" in result.stdout


def test_install_script_requires_argument():
    result = subprocess.run(
        ["bash", "scripts/install_mod.sh"], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
