"""Values typed in the Firebase console are checked; a bad one keeps the last good one."""

import json
import uuid

import pytest

from app.modules.remote.values import checked, from_stored

A, B = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))


@pytest.mark.parametrize(
    "raw",
    [json.dumps({A: "Alli", B: ""}), json.dumps([B, A]), f"{A}, {B}", f"{A}\n{B}\n", f" {A.upper()};{B}"],
)
def test_vip_ids_are_read_in_every_form(raw):
    assert checked({"vip_user_ids": raw}, {}) == {"vip_user_ids": [A, B]}


def test_a_mistyped_id_is_left_out_and_the_rest_count(caplog):
    assert checked({"vip_user_ids": f"{A}, nope"}, {}) == {"vip_user_ids": [A]}
    assert "1 entries" in caplog.text and "nope" not in caplog.text


@pytest.mark.parametrize("raw", ["{broken", "nope", "[[[["])
def test_an_unreadable_vip_list_keeps_the_last_one(raw):
    assert checked({"vip_user_ids": raw}, {"vip_user_ids": [A]}) == {"vip_user_ids": [A]}


@pytest.mark.parametrize("raw", ["", "{}", "[]"])
def test_an_empty_list_takes_vip_away(raw):
    assert checked({"vip_user_ids": raw}, {"vip_user_ids": [A]}) == {"vip_user_ids": []}


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("free_sets", "0"),
        ("free_sets", "many"),
        ("daily_audio_minutes", "4"),
        ("daily_audio_minutes", "100000"),
        ("new_accounts", "yes"),
        ("invite_only", ""),
    ],
)
def test_a_bad_value_is_not_used(name, raw):
    assert checked({name: raw}, {}) == {}


def test_good_values_and_unknown_names():
    raw = {
        "free_sets": "3",
        "daily_audio_minutes": "30",
        "new_accounts": "false",
        "invite_only": "TRUE",
        "x": "1",
    }

    values = from_stored(checked(raw, {}))

    assert (values.free_sets, values.daily_audio_minutes) == (3, 30)
    assert values.new_accounts is False and values.invite_only is True


def test_a_removed_parameter_goes_back_to_the_servers_setting():
    assert from_stored(checked({}, {"free_sets": 3})).free_sets is None
