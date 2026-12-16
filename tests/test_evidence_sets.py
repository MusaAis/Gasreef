from gasreef.verify import extended_scenarios, sizing_scenarios


def test_sizing_scenarios_have_two_account_b_sends():
    sends = sizing_scenarios()
    assert len(sends) == 2
    assert [send.label for send in sends] == ["B", "B"]
    assert [send.app_run for send in sends] == [1, 1]
    assert all(send.prediction == "SPONSORED_OK" for send in sends)


def test_extended_scenario_predictions():
    sends = extended_scenarios()
    assert [send.prediction for send in sends] == [
        "SPONSORED_OK",
        "APP_REVERT_QUOTA_BURNED",
        "REJECTED_PRE_INCLUSION",
    ]
