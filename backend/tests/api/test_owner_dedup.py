"""(P) Owner de-duplication safeguards (다물권자는 1인, 시행령 제33조 제1항 제1호 다목):

- duplicate_owner_names: a WARNING check on normalised names (spaces removed, case-folded), masked
  names only, never a blocker; counted on the dashboard 해야 할 일
- owners?same_name=: the '같은 사람인가요?' lookup of the 소유자 지정 dialog
The owner MERGE feature is deferred until after item Q (per-owner consent model).
"""
import pytest

from tests import factories as f

P = "/api/admin/people"


@pytest.fixture
def login_as(sclient, make_user, full_login):
    made = {}

    def _go(role="ADMIN"):
        if role not in made:
            made[role] = make_user(f"{role.lower()}-dd@example.com", role=role)
        sclient.cookies.clear()
        return full_login(made[role])

    return _go


def test_duplicate_owner_names_warning_masked_and_on_the_dashboard(sclient, login_as, db_session):
    f.owner(db_session, "김 철수")
    f.owner(db_session, "김철수")
    f.owner(db_session, "박영희")
    db_session.commit()
    login_as("READ_ONLY")
    s = {i["check"]: i for i in sclient.get("/api/admin/validation/summary").json()["items"]}["duplicate_owner_names"]
    assert s["severity"] == "warning" and s["count"] == 1
    (row,) = sclient.get("/api/admin/validation/duplicate_owner_names").json()["items"]
    assert row["owner_count"] == 2 and row["display_name"] == "김*수" and len(row["owner_ids"]) == 2
    assert "철" not in str(row)
    assert sclient.get("/api/admin/dashboard").json()["work"]["duplicate_owner_names"] == 1


def test_same_name_lookup_for_the_new_owner_prompt(sclient, login_as, db_session):
    """'같은 사람인가요?': a typed new name is compared normalised (spaces removed, case-folded)."""
    a = f.owner(db_session, "김 철수")
    b = f.owner(db_session, "Kim Chul")
    f.owner(db_session, "김철수아")
    db_session.commit()
    login_as("DATA_ENTRY")
    got = sclient.get(f"{P}/owners", params={"same_name": " 김철 수 "}).json()["items"]
    assert [o["id"] for o in got] == [str(a.id)]
    got = sclient.get(f"{P}/owners", params={"same_name": "kimchul"}).json()["items"]
    assert [o["id"] for o in got] == [str(b.id)]
    assert sclient.get(f"{P}/owners", params={"same_name": "   "}).json()["items"] != []  # blank = no filter
