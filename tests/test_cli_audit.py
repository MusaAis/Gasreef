import pytest

from gasreef import cli


def test_audit_is_a_subcommand(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["audit", "--help"])
    assert e.value.code == 0
    assert "--from-block" in capsys.readouterr().out


def test_audit_without_a_selection_is_a_usage_error(capsys):
    assert cli.main(["audit"]) == 2
    assert "select" in capsys.readouterr().err
