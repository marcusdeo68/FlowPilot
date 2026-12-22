"""Names people choose for shared workspaces (0140): who can read one, and what one may be."""

import logging
import unicodedata
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from flowpilot_api import delete_name
from flowpilot_api.display_names import INVALID_NAME, MAX_NAME, clean_display_name
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

postgres = pytest.mark.postgres
ME = "/api/v2/me"
NAME = "/api/v2/me/name"
ORIGIN = "http://127.0.0.1"
NAMES = {
    "owner": "Synthetic Olga",
    "member": "Synthetic Milo",
    "observer": "Synthetic Vera",
    "outsider": "Synthetic Otto",
}


def auth(sign, person, **claims):
    return {"Authorization": "Bearer " + sign(person, **claims)}


def set_name(client, sign, person, name):
    response = client.put(NAME, json={"name": name}, headers=auth(sign, person))
    assert response.status_code == 200, response.text
    return response.json()


def set_all_names(client, sign):
    for person, name in NAMES.items():
        set_name(client, sign, person, name)


def people(client, sign, person, workspace):
    return client.get(f"/api/v2/workspaces/{workspace}/people", headers=auth(sign, person))


def names_seen(client, sign, person, workspace):
    response = people(client, sign, person, workspace)
    assert response.status_code == 200, response.text
    return {row["user_id"]: row["display_name"] for row in response.json()}


def stored_name(engine, user_id):
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT display_name FROM users WHERE id=:id"), {"id": user_id}
        ).scalar_one()


# Who can read a name


@postgres
def test_every_active_member_sees_every_active_name(workspace_client):
    client, workspace, _, users, sign = workspace_client
    set_name(client, sign, "owner", NAMES["owner"])
    set_name(client, sign, "observer", NAMES["observer"])
    for viewer in ("owner", "member", "observer"):
        response = people(client, sign, viewer, workspace)
        assert response.status_code == 200
        # No role, sign-in ID or membership version travels with a name.
        assert all(set(row) == {"user_id", "display_name"} for row in response.json())
        assert names_seen(client, sign, viewer, workspace) == {
            str(users["owner"]): NAMES["owner"],
            str(users["member"]): None,
            str(users["observer"]): NAMES["observer"],
        }


@postgres
def test_outsiders_and_strangers_are_refused(workspace_client):
    client, workspace, _, _, sign = workspace_client
    set_all_names(client, sign)
    for person in ("outsider", "never-registered"):
        response = people(client, sign, person, workspace)
        assert response.status_code == 403
        assert "Synthetic" not in response.text
    assert people(client, sign, "owner", uuid4()).status_code == 403
    assert client.get(f"/api/v2/workspaces/{workspace}/people").status_code == 401
    no_scope = auth(sign, "owner", overrides={"scope": "other:read"})
    assert client.get(f"/api/v2/workspaces/{workspace}/people", headers=no_scope).status_code == 403


@postgres
@pytest.mark.parametrize("how", ["removed", "left"])
def test_a_name_disappears_when_its_owner_goes(workspace_client, how):
    client, workspace, _, users, sign = workspace_client
    set_all_names(client, sign)
    base = f"/api/v2/workspaces/{workspace}"
    if how == "removed":
        gone = client.patch(
            f"{base}/members/{users['member']}",
            headers=auth(sign, "owner"),
            json={"role": "member", "active": False, "expected_version": 1},
        )
    else:
        gone = client.post(
            f"{base}/leave", headers=auth(sign, "member"), json={"expected_version": 1}
        )
    assert gone.status_code == 200, gone.text
    for viewer in ("owner", "observer"):
        response = people(client, sign, viewer, workspace)
        assert response.status_code == 200
        assert NAMES["member"] not in response.text
        assert str(users["member"]) not in response.text
    # And the person who went can no longer read the others' names.
    refused = people(client, sign, "member", workspace)
    assert refused.status_code == 403 and "Synthetic" not in refused.text
    # Their own name is still theirs.
    assert client.get(ME, headers=auth(sign, "member")).json()["display_name"] == NAMES["member"]


@postgres
def test_a_reactivated_member_is_seen_again(workspace_client):
    client, workspace, _, users, sign = workspace_client
    set_all_names(client, sign)
    path = f"/api/v2/workspaces/{workspace}/members/{users['member']}"
    for active, version in ((False, 1), (True, 2)):
        body = {"role": "member", "active": active, "expected_version": version}
        assert client.patch(path, headers=auth(sign, "owner"), json=body).status_code == 200
    seen = names_seen(client, sign, "observer", workspace)
    assert seen[str(users["member"])] == NAMES["member"]


@postgres
def test_an_invitation_shows_no_name_until_it_is_accepted(workspace_client):
    client, workspace, _, users, sign = workspace_client
    set_all_names(client, sign)
    base = f"/api/v2/workspaces/{workspace}"
    offered = client.post(
        f"{base}/invitations",
        headers=auth(sign, "owner"),
        json={"user_id": str(users["outsider"]), "role": "member"},
    )
    assert offered.status_code == 201
    sent = client.get(f"{base}/invitations", headers=auth(sign, "owner"))
    received = client.get("/api/v2/invitations", headers=auth(sign, "outsider"))
    before = people(client, sign, "owner", workspace)
    assert len(sent.json()) == len(received.json()) == 1
    for response in (offered, sent, before):
        assert NAMES["outsider"] not in response.text
    for response in (received, people(client, sign, "outsider", workspace)):
        assert "Synthetic O" not in response.text  # neither Olga nor Otto
    accepted = client.post(
        f"/api/v2/invitations/{offered.json()['id']}/decision",
        headers=auth(sign, "outsider"),
        json={"decision": "accept", "expected_version": 1},
    )
    assert accepted.status_code == 200
    assert "Synthetic O" not in accepted.text
    for viewer in ("owner", "outsider"):
        seen = names_seen(client, sign, viewer, workspace)
        assert seen[str(users["owner"])] == NAMES["owner"]
        assert seen[str(users["outsider"])] == NAMES["outsider"]


@postgres
def test_an_ended_invitation_never_shows_a_name(workspace_client):
    client, workspace, _, users, sign = workspace_client
    set_all_names(client, sign)
    base = f"/api/v2/workspaces/{workspace}"
    for ending in ("declined", "revoked"):
        invitation = client.post(
            f"{base}/invitations",
            headers=auth(sign, "owner"),
            json={"user_id": str(users["outsider"])},
        ).json()
        path, person, body = (
            (
                f"/api/v2/invitations/{invitation['id']}/decision",
                "outsider",
                {"decision": "decline"},
            )
            if ending == "declined"
            else (f"{base}/invitations/{invitation['id']}/revoke", "owner", {})
        )
        answered = client.post(
            path, headers=auth(sign, person), json=body | {"expected_version": 1}
        )
        assert answered.status_code == 200 and "Synthetic O" not in answered.text
        assert NAMES["outsider"] not in people(client, sign, "owner", workspace).text
        assert people(client, sign, "outsider", workspace).status_code == 403


@postgres
def test_sharing_one_workspace_never_shows_names_from_another(workspace_client, setup):
    client, workspace, other, users, sign = workspace_client
    set_all_names(client, sign)
    # Vera now belongs to both workspaces; Otto still shares only the second one with her.
    with setup[0].engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO memberships (workspace_id, user_id, role)
            VALUES (:workspace, :user, 'member')"""),
            {"workspace": other, "user": users["observer"]},
        )
    second = names_seen(client, sign, "outsider", other)
    assert second == {
        str(users["outsider"]): NAMES["outsider"],
        str(users["observer"]): NAMES["observer"],
    }
    first = names_seen(client, sign, "owner", workspace)
    assert str(users["outsider"]) not in first and NAMES["outsider"] not in first.values()
    assert people(client, sign, "outsider", workspace).status_code == 403


@postgres
def test_no_other_read_returns_another_persons_name(workspace_client):
    client, workspace, _, users, sign = workspace_client
    set_all_names(client, sign)
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    work = client.post(
        f"{base}/work",
        headers=member,
        json={"item": {"kind": "task", "title": "Shared task"}, "visibility": "workspace"},
    ).json()
    source = client.post(
        f"{base}/sources",
        headers=member,
        json={"reference": "synthetic:1", "summary": "Shared summary", "excerpt": "Private"},
    ).json()
    linked = client.post(
        f"{base}/work/{work['id']}/evidence",
        headers=member,
        json={"source_id": source["id"], "visibility": "summary_shared", "expected_version": 1},
    )
    assert linked.status_code == 200, linked.text
    invited = client.post(
        f"{base}/invitations",
        headers=auth(sign, "owner"),
        json={"user_id": str(users["outsider"])},
    )
    assert invited.status_code == 201
    ids = {"workspace_id": workspace, "work_id": work["id"], "source_id": source["id"]}
    query = {"local_date": "2030-01-02", "start_date": "2030-01-07", "sort": "due"}
    query |= {"window_start": "2030-01-07T00:00:00Z", "window_end": "2030-01-14T00:00:00Z"}
    paths = client.get("/openapi.json").json()["paths"]
    expected = {"/work", "/work/{work_id}", "/work/{work_id}/history", "/work/{work_id}/evidence"}
    expected |= {"/me", "/my-data", "/export", "/invitations", "/work-page", "/reminders"}
    for viewer in ("owner", "member", "observer"):
        others = [name for person, name in NAMES.items() if person != viewer]
        answered, own = set(), set()
        # Every read route the app has, so a later one cannot return a name unnoticed.
        for path, operations in paths.items():
            if "get" not in operations or path.endswith("/people"):
                continue
            url = path
            for key, value in ids.items():
                url = url.replace("{" + key + "}", str(value))
            if "{" in url:
                continue
            response = client.get(url, headers=auth(sign, viewer), params=query)
            assert not [name for name in others if name in response.text], (viewer, path)
            if response.status_code == 200:
                short = path.removeprefix("/api/v2").replace("/workspaces/{workspace_id}", "")
                answered.add(short)
                if NAMES[viewer] in response.text:
                    own.add(short)
        admin = {"/members", "/membership-history"}
        assert expected | (admin if viewer == "owner" else set()) <= answered
        assert viewer == "owner" or not admin & answered
        # A person's own name is only in their profile and their own export.
        assert own == {"/me", "/export"}


# Setting, changing and clearing a name


@postgres
def test_a_name_is_optional_and_can_be_changed_and_cleared(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    member = auth(sign, "member")
    unnamed = {"id": str(users["member"]), "display_name": None}
    assert client.get(ME, headers=member).json() == unnamed
    assert set_name(client, sign, "member", "  Milo   K.\u00a0") == unnamed | {
        "display_name": "Milo K."
    }
    assert client.get(ME, headers=member).json()["display_name"] == "Milo K."
    # Registering again keeps the name.
    assert client.post(ME, headers=member).json()["display_name"] == "Milo K."
    set_name(client, sign, "member", "Mila")
    assert names_seen(client, sign, "owner", workspace)[str(users["member"])] == "Mila"
    assert set_name(client, sign, "member", None) == unnamed
    assert set_name(client, sign, "member", None) == unnamed
    seen = people(client, sign, "owner", workspace)
    assert "Mila" not in seen.text
    assert names_seen(client, sign, "owner", workspace)[str(users["member"])] is None
    # No earlier name is kept anywhere in the database.
    with setup[0].engine.connect() as connection:
        tables = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")
        ).scalars()
        for table in tables.all():
            rows = connection.execute(text(f"SELECT t::text FROM {table} t")).scalars().all()
            assert not [row for row in rows if "Mila" in row or "Milo" in row], table


@postgres
def test_two_people_may_use_the_same_name(workspace_client):
    client, workspace, _, users, sign = workspace_client
    for person in ("owner", "member"):
        set_name(client, sign, person, "Ana")
    seen = names_seen(client, sign, "observer", workspace)
    assert seen[str(users["owner"])] == seen[str(users["member"])] == "Ana"


@postgres
def test_only_the_callers_own_name_changes(workspace_client, setup):
    client, _, _, users, sign = workspace_client
    engine = setup[0].engine
    set_all_names(client, sign)
    body = {"name": "Taken over", "user_id": str(users["member"])}
    refused = client.put(NAME, json=body, headers=auth(sign, "owner"))
    assert refused.status_code == 422 and "Taken" not in refused.text
    set_name(client, sign, "owner", "Changed")
    assert stored_name(engine, users["owner"]) == "Changed"
    for person in ("member", "observer", "outsider"):
        assert stored_name(engine, users[person]) == NAMES[person]


@postgres
def test_who_may_write_a_name(workspace_client, setup):
    client, _, _, users, sign = workspace_client
    body = {"name": "Ana"}
    assert client.put(NAME, json=body).status_code == 401
    read_only = auth(sign, "member", overrides={"scope": "flowpilot:read"})
    assert client.put(NAME, json=body, headers=read_only).status_code == 403
    assert client.put(NAME, json=body, headers=auth(sign, "never-registered")).status_code == 404
    with setup[0].engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == len(users)
        assert connection.execute(text("SELECT count(display_name) FROM users")).scalar_one() == 0


@postgres
def test_a_browser_session_needs_origin_and_csrf(workspace_client, setup, token_tools):
    _, _, _, users, sign = workspace_client
    app = create_workspace_app(
        engine=setup[0].engine, verifier=token_tools[1], browser_origin=ORIGIN
    )
    with TestClient(app, base_url=ORIGIN) as client:
        started = client.post("/api/v2/session", headers=auth(sign, "member") | {"Origin": ORIGIN})
        assert started.status_code == 201
        csrf = {"X-CSRF-Token": started.json()["csrf_token"]}
        for headers in ({}, {"Origin": ORIGIN}, csrf, csrf | {"Origin": "https://evil.example"}):
            assert client.put(NAME, json={"name": "Ana"}, headers=headers).status_code == 403
        assert stored_name(setup[0].engine, users["member"]) is None
        saved = client.put(NAME, json={"name": "Ana"}, headers=csrf | {"Origin": ORIGIN})
        assert saved.status_code == 200 and saved.json()["display_name"] == "Ana"


REFUSED_BODIES = [
    '{"name": "<b>Zebedee</b>"}',
    '{"name": "Zebedee@example.com"}',
    '{"name": "Zebedee \\ud800"}',
    '{"name": "Zebedee\\u0000"}',
    '{"name": ["Zebedee"]}',
    '{"name": {"first": "Zebedee"}}',
    '{"nickname": "Zebedee"}',
    '{"name": "Ana", "extra": "Zebedee"}',
    '"Zebedee"',
    '{"name": "Zebedee',
    '{"name": 7}',
    '{"name": ""}',
    '{"name": "' + "Zebedee" * 1000 + '"}',
    "{}",
    "",
]


@postgres
def test_a_refused_name_is_never_repeated(workspace_client, setup, caplog):
    client, _, _, users, sign = workspace_client
    set_name(client, sign, "member", "Before")
    headers = auth(sign, "member") | {"Content-Type": "application/json"}
    for raw in REFUSED_BODIES:
        with caplog.at_level(logging.INFO, logger="sqlalchemy.engine"):
            response = client.put(NAME, content=raw.encode(), headers=headers)
        assert response.status_code == 422, raw
        assert response.json() == {"detail": INVALID_NAME}, raw
        assert "Zebedee" not in response.text and "Zebedee" not in caplog.text
    assert stored_name(setup[0].engine, users["member"]) == "Before"


@postgres
def test_saved_names_stay_out_of_the_logs(workspace_client, caplog):
    client, workspace, _, _, sign = workspace_client
    with caplog.at_level(logging.INFO), caplog.at_level(logging.INFO, logger="sqlalchemy.engine"):
        set_name(client, sign, "member", NAMES["member"])
        names_seen(client, sign, "owner", workspace)
    # The statements were logged, so the check below is about real output.
    assert "UPDATE users" in caplog.text and "SQL parameters hidden" in caplog.text
    assert NAMES["member"] not in caplog.text


# What a name may be

# Synthetic combinations of ordinary names and name parts; no real person is meant.
REAL_NAMES = [
    "O",
    "Y",
    "Ö",
    "王",
    "이",
    "Li",
    "Ng",
    "Bo",
    "Ana María Ñúñez",
    "Jean-Luc",
    "Smith, Jr.",
    "J. R. Lee",
    "Ana 3rd",
    "X Æ 12",
    'Ana "Polly" Lee',
    "علی\u200cرضا",  # Persian, with the joiner that keeps the two parts apart
    "مه\u200cسا",
    "عبد الله",
    "عبد\ufdf2",
    "فاطِمَة",
    "สมชาย คำแก้ว",  # Thai SARA AM: NFKC would take it apart
    "น้ำฝน",
    "ຄຳ",
    "Nguyễn Thị Ánh",
    unicodedata.normalize("NFD", "Nguyễn Thị Ánh"),
    "श्रीकृष्ण",
    "प्रियंका",
    "ए॰ पी॰ वर्मा",
    "ලක්ෂ්මී ශ්\u200dරී",  # Sinhala, with the other joiner
    "லட்சுமி",
    "ക്ഷ്മി",
    "Gal·la",
    "Marcel·lí",
    "Ó Súilleabháin",
    "O'Brien",
    "O\u2019Brien",
    "O\u00b4Brien",
    "Ka\u02bbiulani",  # Hawaiian okina, then the ways people type it
    "Ka\u2018iulani",
    "Ka`iulani",
    "Мар\u02bcяна",
    "Мар'яна",
    "Γιώργος",
    "Արամ",
    "Ọláyínká",
    "Łį́į́",
    "Işıl İnci",
    "བསྟན་འཛིན",
    "ကျော်",
    "လျှော့",  # Burmese: five marks on one letter
    "ស្រី",
    "ג׳ורג׳",
    'כ"ץ',
    "כ״ץ",
    "בן־דוד",
    "ジョン・スミス",
    "佐々木",
    "辻\U000e0100",  # a registered kanji variant
    "神\ufe00田",  # the same idea, with the older standard selectors
    "ᠨ\u180bᠠᠷᠠ",  # Mongolian letter forms are chosen with selectors
    "ᠰᠠᠷᠠᠨ\u180b\u180eᠠ",
    "က\ufe00ဝ\ufe00",  # dotted letters of Khamti and Aiton
    "阿里·买买提",
    "ኃይለ፡ሥላሴ",
    "ᠰᠠᠷᠠᠨ\u180eᠠ",
    "Samy a/l Vellu",
    "Muthu s/o Raman",
    "N!ani",
    "Warnakulasuriya Patabendige Nimal Joseph Saman Kumara",
]


@pytest.mark.parametrize("name", REAL_NAMES)
def test_real_names_are_accepted_as_written(name):
    cleaned = clean_display_name(name)
    # Only the encoding of accents may change, never a visible letter.
    assert cleaned == unicodedata.normalize("NFC", name)
    assert clean_display_name(cleaned) == cleaned


@pytest.mark.parametrize(
    "typed, saved",
    [
        ("  Ana \u3000 Lee\u00a0", "Ana Lee"),
        ("Ana\u1680Lee", "Ana Lee"),
        ("\u200fעמר\u200e", "עמר"),  # direction marks some keyboards add
        ("ئاڵه\u200c", "ئاڵه"),  # a joiner at the end of a word does nothing
        ("\u200c Ana \u200d Lee", "Ana Lee"),
        ("علی\u200c\u200cرضا", "علی\u200cرضا"),  # the joiner key pressed twice
        ("علی" + "\u200c\u200d" * 45 + "رضا", "علی\u200cرضا"),
    ],
)
def test_invisible_edges_and_extra_spaces_are_removed(typed, saved):
    assert clean_display_name(typed) == saved


REFUSED = {
    "empty": "",
    "spaces": "  \u3000 ",
    "punctuation only": "-.'",
    "joiner only": "\u200c\u200d",
    "mark only": "\u0301",
    "line feed": "Ana\nLee",
    "tab": "Ana\tLee",
    "NUL": "Ana\x00",
    "escape": "\x1b[31mAna",
    "C1 control": "Ana\x85",
    "line separator": "Ana\u2028Lee",
    "lone surrogate": "Ana\ud800",
    "private use": "Ana\ue000",
    "direction override": "\u202eanA",
    "direction isolate": "\u2066Ana\u2069",
    "zero-width space": "A\u200bna",
    "word joiner": "A\u2060na",
    "byte order mark": "\ufeffAna",
    "soft hyphen": "A\u00adna",
    "tag characters": "Ana\U000e0041",
    "Hangul filler": "\u3164",
    "halfwidth Hangul filler": "Ana\uffa0",
    "Hangul jamo filler": "\u115f\u1160",
    "Egyptian blank": "\U00013441",
    "braille blank": "\u2800",
    "email": "ana@example.com",
    "fullwidth email": "ana\uff20example.com",
    "link": "https://example.com",
    "sign-in ID": "auth0|123",
    "HTML": "<b>Ana</b>",
    "entity": "&lt;b&gt;",
    "you": "Ana (you)",
    "fullwidth you": "Ana\uff08you\uff09",
    "square brackets": "Ana [you]",
    "emoji": "Ana \U0001f600",
    "heart": "Ana \u2764",
    "squared katakana emoji": "\U0001f201",
    "circled ideograph emoji": "Ana \U0001f250",
    "squared letter": "\U0001f130na",
    "trademark": "Ana\u2122",
    "keycap": "Ana 1\ufe0f\u20e3",
    "keycap without a selector": "Ana 1\u20e3",
    "grapheme joiner": "A\u034fna",
    "Khmer invisible vowel": "ស\u17b4រី",
    "Mongolian selector on a Latin letter": "A\u180bna",
    "Mongolian separator in a Latin name": "A\u180ena",
    "kanji selector on a Latin letter": "A\U000e0100na",
    "kanji selector on a space": "Ana \U000e0100Lee",
    "two kanji selectors": "辻\U000e0100\U000e0101",
    "emoji selector on a kanji": "辻\ufe0f",
    "ID code": "3f2a91c4",
    "ID code after a name": "Ana \u2022 ID 3F2A91C4",
    "whole ID": "3f2a91c4-0000-4000-8000-000000000000",
    "ID code split by a joiner": "3f2a\u200c91c4",
    "fullwidth ID code": "\uff13\uff46\uff12\uff41\uff19\uff11\uff43\uff14",
    "too many marks": "x" + "\u0301" * 9,
    "too long": "a" * (MAX_NAME + 1),
    "far too long": "a" * 100_000,
}


@pytest.mark.parametrize("name", REFUSED.values(), ids=REFUSED.keys())
def test_unsafe_names_are_refused_without_repeating_them(name):
    with pytest.raises(ValueError) as refused:
        clean_display_name(name)
    assert name.strip() == "" or name not in str(refused.value)


# Unicode 15's Default_Ignorable_Code_Point: characters normally drawn as nothing.
IGNORABLE = (
    (0xAD, 0xAD),
    (0x34F, 0x34F),
    (0x61C, 0x61C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def kept(name):
    try:
        return clean_display_name(name)
    except ValueError:
        return None


def test_the_only_invisible_characters_kept_are_ones_names_are_spelled_with():
    # Every invisible character, placed where each script would allow it.
    found = {
        (host, ord(ch))
        for first, last in IGNORABLE
        for ch in map(chr, range(first, last + 1))
        for host in ("Aa", "علي", "辻田", "ᠨᠠ", "ကဝ")
        if ch in (kept(host[0] + ch + host[1:]) or "")
    }
    selectors = {("辻田", cp) for cp in (*range(0xFE00, 0xFE03), *range(0xE0100, 0xE01F0))}
    selectors |= {("ᠨᠠ", cp) for cp in range(0x180B, 0x1810)} | {("ကဝ", 0xFE00)}
    joiners = {(host, cp) for host in ("Aa", "علي", "辻田", "ᠨᠠ", "ကဝ") for cp in (0x200C, 0x200D)}
    assert found == selectors | joiners


def test_no_symbol_or_emoji_is_kept():
    symbols = [ch for ch in map(chr, range(0x110000)) if unicodedata.category(ch) == "So"]
    assert len(symbols) > 6000
    assert not [hex(ord(ch)) for ch in symbols if kept("Ana " + ch) is not None]


def test_length_is_counted_after_cleaning():
    assert clean_display_name(" " + "a" * MAX_NAME + " ") == "a" * MAX_NAME
    # Fifty accented letters typed as a hundred characters are fifty.
    decomposed = unicodedata.normalize("NFD", "é" * MAX_NAME)
    assert len(decomposed) == 2 * MAX_NAME
    assert clean_display_name(decomposed) == "é" * MAX_NAME
    # Words of ID-like letters without a digit are ordinary names.
    assert clean_display_name("Abebe Deedee") == "Abebe Deedee"
    assert clean_display_name("Fadeabba") == "Fadeabba"


# Database


@postgres
def test_the_database_agrees_about_what_a_name_may_be(setup):
    engine, users = setup[0].engine, setup[3]
    for name in [*REAL_NAMES, "字" * MAX_NAME, "\U00020bb7" * MAX_NAME]:
        cleaned = clean_display_name(name)
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE users SET display_name=:name WHERE id=:id"),
                {"name": cleaned, "id": users["member"]},
            )
        assert stored_name(engine, users["member"]) == cleaned
    update = text("UPDATE users SET display_name=:name")
    for name in ("", " ", " Ana", "Ana ", "A\nna", "A\x01na", "A\x7fna", "A\x9fna"):
        with (
            pytest.raises(IntegrityError, match="users_display_name_check"),
            engine.begin() as connection,
        ):
            connection.execute(update, {"name": name})
    with pytest.raises(DBAPIError, match="too long"), engine.begin() as connection:
        connection.execute(update, {"name": "a" * (MAX_NAME + 1)})


def test_there_is_one_migration_head_and_the_app_expects_it():
    # Two unmerged migrations can share a parent. Whichever merges second must be
    # re-pointed at the other; this fails until it is (0140).
    assert ScriptDirectory.from_config(Config("alembic.ini")).get_heads() == [SCHEMA_REVISION]


@postgres
def test_migration_round_trips_and_refuses_to_drop_names(setup, pg):
    engine, config = pg
    users = setup[3]
    column = text("""SELECT count(*) FROM information_schema.columns WHERE table_name='users'
        AND column_name='display_name' AND table_schema=current_schema()""")

    def migrate(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)
            return connection.execute(column).scalar_one()

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET display_name='Ana' WHERE id=:id"), {"id": users["member"]}
        )
    with pytest.raises(DBAPIError, match="while names exist"):
        migrate(command.downgrade, "0035_ai_usage_candidates")
    assert stored_name(engine, users["member"]) == "Ana"
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET display_name=NULL"))
    assert migrate(command.downgrade, "0035_ai_usage_candidates") == 0
    assert migrate(command.upgrade, "head") == 1
    with engine.connect() as connection:
        # Existing accounts keep their rows and start without a name.
        assert connection.execute(
            text("SELECT count(*), count(display_name) FROM users")
        ).one() == (len(users), 0)
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == SCHEMA_REVISION


# Operator command


class Borrowed:
    """The test engine, lent to a command that disposes of its own."""

    def __init__(self, engine):
        self.engine = engine
        self.disposed = 0

    def begin(self):
        return self.engine.begin()

    def dispose(self):
        self.disposed += 1


def identity_settings(monkeypatch, issuer="https://identity.example"):
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", issuer + "/jwks")


@postgres
def test_delete_name_clears_one_identity(setup, monkeypatch, capsys):
    engine, users = setup[0].engine, setup[3]
    other = uuid4()
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer='https://identity.example'"))
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, 'https://other', 'member')"),
            {"id": other},
        )
        connection.execute(text("UPDATE users SET display_name='Ana'"))
    identity_settings(monkeypatch)
    borrowed = Borrowed(engine)
    monkeypatch.setattr(delete_name, "create_database_engine", lambda: borrowed)
    assert delete_name.main(["--subject", "member"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Deleted 1 name(s).\n" and captured.err == ""
    assert stored_name(engine, users["member"]) is None
    assert stored_name(engine, users["owner"]) == stored_name(engine, other) == "Ana"
    for subject in ("member", "never-registered"):
        assert delete_name.main(["--subject", subject]) == 0
        assert capsys.readouterr().out == "Deleted 0 name(s).\n"
    assert borrowed.disposed == 3


def test_delete_name_reports_problems_without_values(monkeypatch, capsys):
    def fail():
        raise AssertionError("database must not be opened")

    monkeypatch.setattr(delete_name, "create_database_engine", fail)
    for subject in ("", "x" * 256, "secret\nsubject"):
        assert delete_name.main(["--subject", subject]) == 2
    for name in ("FLOWPILOT_OIDC_ISSUER", "FLOWPILOT_OIDC_AUDIENCE", "FLOWPILOT_OIDC_JWKS_URL"):
        monkeypatch.delenv(name, raising=False)
    assert delete_name.main(["--subject", "auth0|secret-subject"]) == 2
    identity_settings(monkeypatch)

    def misconfigured():
        raise ValueError("secret-path")

    monkeypatch.setattr(delete_name, "create_database_engine", misconfigured)
    assert delete_name.main(["--subject", "auth0|secret-subject"]) == 2

    class Unavailable:
        def begin(self):
            raise OperationalError("UPDATE", {}, Exception("secret-outage"))

        def dispose(self):
            pass

    monkeypatch.setattr(delete_name, "create_database_engine", Unavailable)
    assert delete_name.main(["--subject", "auth0|secret-subject"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "secret" not in captured.err
