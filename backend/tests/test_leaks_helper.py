"""The leak helpers ignore random ids but still catch the real values."""
import hashlib
import uuid

from tests.leaks import has_phone, has_token, json_keys

# the values the hardened assertions look for (whole tokens; no UUID group has length 5-7)
VALUES = ("010-9999-0000", "010-7777-1234", "010-1234-5678", "010-1111-0001", "900101-1234567",
          "12345", "000002", "3026000")


def test_random_ids_and_hashes_never_match():
    noise = " ".join(str(uuid.uuid4()) for _ in range(5000))
    noise += " " + " ".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(2000))
    assert not has_phone(noise)
    for v in VALUES:
        assert not has_token(noise, v), v


def test_real_values_and_keys_are_caught():
    assert has_phone('{"contact": "010-1234-5678"}') and has_phone("tel 02-123-4567.")
    assert has_token("row 900101-1234567 x", "900101-1234567") and has_token('["12345"]', "12345")
    assert not has_token("ab12345cd", "12345")
    assert json_keys({"a": [{"contact": 1}], "b": {"c": None}}) == {"a", "contact", "b", "c"}
