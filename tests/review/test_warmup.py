"""Warm-up: due fixes from the mistake bank, reviewed on fixed steps (docs/detours-v1.md)."""

from datetime import datetime, timedelta

from tests.assessment.helpers import signed_in
from tests.review.helpers import add_mistakes, fresh_headers, graded_run


def review(client, headers, mistake_id, result):
    return client.post(f"/v1/mistakes/{mistake_id}/review", json={"result": result}, headers=headers)


async def test_warmup_gives_at_most_three_due_fixes_longest_due_first(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    ids = await add_mistakes(app, user_id, run_id, [-1, -5, -3, -2, 2])

    data = (await client.get("/v1/warmup", headers=headers)).json()["data"]

    assert [i["id"] for i in data["items"]] == [str(ids[1]), str(ids[2]), str(ids[3])]
    assert data["due"] == 4
    first = data["items"][0]
    assert first["original"] == "said 1" and first["better"] == "better 1"
    assert first["step"] == 0 and first["mastered"] is False


async def test_warmup_is_empty_without_due_fixes_and_never_shows_another_learners(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    await add_mistakes(app, user_id, run_id, [-1])
    _, stranger = await signed_in(client, sender, phone="+77019998877")

    data = (await client.get("/v1/warmup", headers=stranger)).json()["data"]

    assert data == {"items": [], "due": 0, "words": [], "grammar": None}


async def test_right_moves_a_fix_one_step_and_a_double_tap_is_refused(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    [mistake_id] = await add_mistakes(app, user_id, run_id, [-1])

    first = await review(client, headers, mistake_id, "right")
    again = await review(client, headers, mistake_id, "right")

    assert first.status_code == 200
    item = first.json()["data"]["item"]
    assert item["step"] == 1 and item["mastered"] is False
    assert datetime.fromisoformat(item["next_review_at"]) == app.state.clock() + timedelta(days=3)
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_due"


async def test_again_sends_a_fix_back_to_the_start_for_tomorrow(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    [mistake_id] = await add_mistakes(app, user_id, run_id, [-1])
    await review(client, headers, mistake_id, "right")
    app.state.clock.advance(days=3)
    headers = fresh_headers(app, user_id)

    response = await review(client, headers, mistake_id, "again")

    item = response.json()["data"]["item"]
    assert item["step"] == 0
    assert datetime.fromisoformat(item["next_review_at"]) == app.state.clock() + timedelta(days=1)


async def test_four_rights_in_a_row_master_a_fix(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    [mistake_id] = await add_mistakes(app, user_id, run_id, [-1])

    for wait in (0, 3, 7, 21):
        app.state.clock.advance(days=wait)
        headers = fresh_headers(app, user_id)
        assert (await review(client, headers, mistake_id, "right")).status_code == 200
    app.state.clock.advance(days=60)
    headers = fresh_headers(app, user_id)

    warmup = (await client.get("/v1/warmup", headers=headers)).json()["data"]
    bank = (await client.get("/v1/mistakes", headers=headers)).json()["data"]["items"]
    late = await review(client, headers, mistake_id, "right")

    assert warmup["due"] == 0
    assert bank[0]["mastered"] is True and bank[0]["step"] == 3
    assert late.status_code == 409


async def test_a_learner_cannot_review_someone_elses_fix(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    [mistake_id] = await add_mistakes(app, user_id, run_id, [-1])
    _, stranger = await signed_in(client, sender, phone="+77019998877")

    response = await review(client, stranger, mistake_id, "right")

    assert response.status_code == 404


async def test_review_takes_only_right_or_again(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await graded_run(app, user_id)
    [mistake_id] = await add_mistakes(app, user_id, run_id, [-1])

    response = await review(client, headers, mistake_id, "maybe")

    assert response.status_code == 422


async def test_warmup_needs_a_signed_in_learner(client):
    assert (await client.get("/v1/warmup")).status_code == 401
