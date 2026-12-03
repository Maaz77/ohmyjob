"""Which analyzers the static-analysis script selects for a set of changed paths."""
import static_analysis as sa

ALL = {"python", "js", "shell"}


def test_paths_map_to_their_language():
    assert sa.select(["scripts/pj.py"]) == {"python"}
    assert sa.select(["chrome-extension/page.js"]) == {"js"}
    assert sa.select(["scripts/hook.sh"]) == {"shell"}
    assert sa.select(["bin/ohmyjob"]) == {"shell"}
    assert sa.select(["tests/test_pj.py", "chrome-extension/page.js"]) == {"python", "js"}


def test_config_lockfile_workflow_or_script_change_selects_everything():
    for path in sa.EVERYTHING:
        assert sa.select([path]) == ALL


def test_no_matching_language_runs_nothing(capsys):
    assert sa.select(["README.md", "templates/x.md"]) == set()
    assert sa.main(["README.md"]) == 0
    assert "no analyzed language" in capsys.readouterr().out


def test_no_arguments_selects_everything():
    assert sa.select([]) == ALL
