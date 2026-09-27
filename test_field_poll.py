from field_poll import Photo, PollSession, Vote


def test_safety_objection_requires_follow_up_after_quorum() -> None:
    poll = PollSession(
        work_order_id="wo-1842",
        photo=Photo(asset_id="photo-7", caption="Breaker panel before service"),
        quorum=2,
    )

    poll.record(Vote("tech-21", "photo-7", False, "Lockout label is missing"))
    assert poll.result()["dispatch_status"] == "dispatched"

    poll.record(Vote("tech-34", "photo-7", True, "Panel is accessible"))

    assert poll.result() == {
        "work_order_id": "wo-1842",
        "dispatch_status": "follow_up_required",
        "votes_received": 2,
        "quorum": 2,
        "follow_up": {
            "action": "request_supervisor_review",
            "work_order_id": "wo-1842",
            "photo_asset_id": "photo-7",
        },
    }
