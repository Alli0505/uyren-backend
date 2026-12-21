"""Values typed in the Firebase console are checked; a bad one keeps the last good one."""

import json
import uuid

import pytest

from app.modules.remote.values import checked as _checked
from app.modules.remote.values import from_stored, id_key

A, B = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))
KEY_A, KEY_B = id_key(uuid.UUID(A)), id_key(uuid.UUID(B))
SECRET = "test-secret"


def checked(raw, last_good):
    return _checked(raw, last_good, SECRET)


@pytest.mark.parametrize(
    "raw",
    [json.dumps({A: "Alli", B: ""}), json.dumps([B, A]), f"{A}, {B}", f"{A}\n{B}\n", f" {A.upper()};{B}"],
)
def test_vip_ids_are_read_in_every_form(raw):
    assert checked({"vip_users": raw}, {}) == {"vip_users": [KEY_A, KEY_B]}


def test_a_mistyped_id_is_left_out_and_the_rest_count(caplog):
    assert checked({"vip_users": f"{A}, nope"}, {}) == {"vip_users": [KEY_A]}
    assert "1 entries" in caplog.text and "nope" not in caplog.text


@pytest.mark.parametrize("raw", ["{broken", "nope", "[[[["])
def test_an_unreadable_vip_list_keeps_the_last_one(raw):
    assert checked({"vip_users": raw}, {"vip_users": [KEY_A]}) == {"vip_users": [KEY_A]}


@pytest.mark.parametrize("raw", ["", "{}", "[]"])
def test_an_empty_list_takes_vip_away(raw):
    assert checked({"vip_users": raw}, {"vip_users": [KEY_A]}) == {"vip_users": []}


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


@pytest.mark.parametrize(
    "raw",
    [
        "alibek@gmail.com",
        json.dumps({"Ali.Bek@Gmail.com": "friend"}),
        json.dumps(["ali.bek+uyren@googlemail.com"]),
        "alibek@gmail.com, a.libek@gmail.com",
    ],
)
def test_a_gmail_address_is_the_same_however_it_is_typed(raw):
    assert checked({"vip_users": raw}, {}) == checked({"vip_users": "alibek@gmail.com"}, {})


def test_no_address_is_stored_or_logged(caplog):
    values = checked({"vip_users": f"alibek@gmail.com, {A}, broken@, @gmail.com, ...@gmail.com"}, {})

    assert len(values["vip_users"]) == 2 and KEY_A in values["vip_users"]
    assert "@" not in json.dumps(values) and "3 entries" in caplog.text and "broken" not in caplog.text


def test_dots_count_outside_gmail():
    one = checked({"vip_users": "ali.bek@school.kz"}, {})

    assert one != checked({"vip_users": "alibek@school.kz"}, {})


def test_another_secret_gives_other_codes():
    raw = {"vip_users": "alibek@gmail.com"}

    assert _checked(raw, {}, "one") != _checked(raw, {}, "two")
