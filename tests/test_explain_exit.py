"""explain exits 1 for an unknown transaction, with and without --json."""

from gasreef import cli

UNKNOWN = "0x" + "ab" * 32


def test_text_output_exits_1(world, capsys):
    assert cli.main(["explain", UNKNOWN]) == 1
    assert "transaction not found" in capsys.readouterr().out


def test_json_output_exits_1(world, capsys):
    assert cli.main(["explain", UNKNOWN, "--json"]) == 1
    assert "transaction not found" in capsys.readouterr().out
