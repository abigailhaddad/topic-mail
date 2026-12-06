from topic_mail import HELD_EXIT, quiet_exit


def test_a_quiet_week_with_clean_checks_exits_0(capsys):
    assert quiet_exit([], "x") == 0
    assert "quiet week" in capsys.readouterr().err


def test_a_quiet_week_with_any_data_problem_is_held(capsys):
    assert quiet_exit(["mirror last updated 9 days ago"], "x") == HELD_EXIT
    assert "9 days ago" in capsys.readouterr().err
