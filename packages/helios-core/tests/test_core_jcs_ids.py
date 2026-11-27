import json
import re

import pytest

from helios_core import canonical_json, content_hash, hash_json, new_id, ulid


def test_rfc8785_example():
    source = (
        '{"numbers":[333333333.33333329,1E30,4.50,2e-3,0.000000000000000000000000001],'
        '"string":"\\u20ac$\\u000F\\u000aA\'\\u0042\\u0022\\u005c\\\\\\"\\/",'
        '"literals":[null,true,false]}'
    )
    expected = (
        r"""{"literals":[null,true,false],"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],"""
        r""""string":"€$\u000f\nA'B\"\\\\\"/"}"""
    )
    assert canonical_json(json.loads(source)).decode("utf-8") == expected


@pytest.mark.parametrize(
    "value,text",
    [
        (100.0, "100"),
        (123.45, "123.45"),
        (0.001, "0.001"),
        (1e-6, "0.000001"),
        (1e-7, "1e-7"),
        (1e20, "100000000000000000000"),
        (1e21, "1e+21"),
        (-0.0, "0"),
        (16.4419, "16.4419"),
    ],
)
def test_number_formatting(value, text):
    assert canonical_json(value).decode() == text


def test_keys_sort_by_utf16_code_units():
    assert canonical_json({"דּ": 1, "\U0001f600": 2}).decode() == '{"\U0001f600":2,"דּ":1}'


def test_rejects_non_json_values():
    with pytest.raises(ValueError):
        canonical_json(float("nan"))
    with pytest.raises(ValueError):
        canonical_json(2**60)
    with pytest.raises(TypeError):
        canonical_json({1: "a"})


def test_hashes_are_stable_and_prefixed():
    assert hash_json({"b": 1, "a": [1, 2]}) == hash_json({"a": [1, 2], "b": 1})
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", content_hash(b"helios"))


def test_ids():
    assert len(ulid()) == 26
    assert ulid(0)[:10] < ulid(1)[:10]
    assert re.fullmatch(r"run_[0-9A-HJKMNP-TV-Z]{26}", new_id("run"))
    with pytest.raises(ValueError):
        new_id("bad prefix")
