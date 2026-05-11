from app.temporary_join_policy import browser_context_options, can_enter_channel, dialog_dismiss_action


def test_temporary_join_policy_blocks_customer_service_voice_and_microphone():
    for name in ["客服", "24H接待", "接待大厅", "语音频道", "麦克风授权"]:
        decision = can_enter_channel(name, 4)
        assert not decision.allowed

    assert can_enter_channel("游戏价目表", 4).allowed
    assert not can_enter_channel("普通语音", 2).allowed


def test_browser_context_refuses_microphone_and_dismisses_channel_dialogs():
    options = browser_context_options()
    assert options["permissions"] == []
    assert "MediaStream" in " ".join(options["args"])
    assert "--use-fake-ui-for-media-stream" not in options["args"]
    assert dialog_dismiss_action("是否进入频道") == "取消"
