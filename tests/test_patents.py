"""The lookup by number (keeptabs.patents) and its command, against a fake OPS.

The fixture is written from the OPS documentation (the shape of a ``family/.../legal``
reply) around the EPO's own sample number; it was never recorded live.
"""

import json
from pathlib import Path

import pytest

from keeptabs import fetchers, patents, tools
from keeptabs.fetchers import Response

DATA = Path(__file__).parent / "data"
KEY, SECRET = "ops-test-key-123", "ops-test-secret-456"
OPS_ENV = {"EPO_OPS_KEY": KEY, "EPO_OPS_SECRET": SECRET}


def _ops(*, status=200, body="epo_ops_family_legal.json"):
    """An ``http_get`` standing in for OPS: a token call and lookups, all recorded."""
    calls = []

    def get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if "accesstoken" in url:
            return Response(200, (DATA / "epo_ops_token.json").read_bytes())
        return Response(status, (DATA / body).read_bytes() if status == 200 else b"")

    get.calls = calls
    return get


@pytest.mark.parametrize(
    "text, expected",
    [
        ("EP1000000", ("EP", "1000000", None)),
        ("ep 1 000 000 b1", ("EP", "1000000", "B1")),
        ("US9,741,327B2", ("US", "9741327", "B2")),
        ("WO2019/123456 A1", ("WO", "2019123456", "A1")),
        ("EP-1000000-B1", ("EP", "1000000", "B1")),
        ("EP 1 000 000.B1", ("EP", "1000000", "B1")),
        ("US RE45123 E", ("US", "RE45123", "E")),
        ("USD123456S", ("US", "D123456", "S")),
        ("USPP12345P2", ("US", "PP12345", "P2")),
        ("US2016-0123456-A1", ("US", "20160123456", "A1")),
        ("EP3155608B1.", ("EP", "3155608", "B1")),
        ("US9741327B2;", ("US", "9741327", "B2")),
    ],
)
def test_numbers_are_read_leniently(text, expected):
    parsed = patents.parse_number(text)
    assert (parsed["country"], parsed["number"], parsed["kind"]) == expected


@pytest.mark.parametrize("text", ["", "1000000", "EP", "EPX1000", "E1000000"])
def test_what_is_not_a_number_is_refused(text):
    with pytest.raises(ValueError):
        patents.parse_number(text)


def test_legal_status_reads_events_and_family_in_one_call():
    web = _ops()
    status = patents.legal_status("EP 1000000", http_get=web, env=OPS_ENV)
    assert [c["url"].rsplit("/rest-services/", 1)[-1] for c in web.calls[1:]] == [
        "family/publication/epodoc/EP1000000/legal"
    ]
    assert status["number"] == "EP1000000" and status["family_id"] == "19000001"
    # the A1 and the B1 both report the designation: one event; two lapses on one
    # day in two states stay two events; oldest first
    assert [(e["date"], e["code"], e["state"]) for e in status["events"]] == [
        ("2000-11-17", "17P", None),
        ("2003-03-12", "AK", None),
        ("2005-01-31", "PG25", "DE"),
        ("2005-01-31", "PG25", "FR"),
    ]
    lapse = status["events"][-1]
    assert (lapse["office"], lapse["effective"], lapse["influence"]) == ("EP", "2004-03-12", "-")
    assert lapse["description"].startswith("LAPSED IN A CONTRACTING STATE")
    assert not lapse["description"].endswith(":")
    exam = status["events"][0]
    assert exam["office"] == "EP"  # no L001EP: the member's own country
    assert status["matched"]
    assert [m["number"] + m["kind"] for m in status["family"]] == [
        "NL1010536C2",
        "EP1000000A1",
        "EP1000000B1",
    ]
    nl = status["family"][0]
    assert nl["events"][0]["code"] == "PD2B"  # a single legal node, not a list
    assert nl["application"] == "NL1010536" and nl["filed"] == "1998-11-12"


def test_a_kind_code_narrows_the_events_to_that_document():
    status = patents.legal_status("EP1000000B1", http_get=_ops(), env=OPS_ENV)
    assert status["number"] == "EP1000000B1"
    assert [e["code"] for e in status["events"]] == ["AK", "PG25", "PG25"]
    # a kind's letter alone matches its kinds (B: B1, B2...)
    status = patents.legal_status("EP1000000B", http_get=_ops(), env=OPS_ENV)
    assert status["matched"] and len(status["events"]) == 3


def test_a_number_no_member_has_is_reported_not_silently_empty():
    status = patents.legal_status("EP1000000C", http_get=_ops(), env=OPS_ENV)
    assert status["matched"] is False and status["events"] == []
    assert len(status["family"]) == 3  # the family and its events are still there


def test_family_asks_without_legal_events_and_lists_members_oldest_first():
    web = _ops()
    members = patents.family("EP1000000", http_get=web, env=OPS_ENV)
    assert web.calls[-1]["url"].endswith("/family/publication/epodoc/EP1000000")
    assert [m["published"] for m in members] == ["1999-05-12", "2000-05-17", "2003-03-12"]
    assert all("events" not in m for m in members)


def test_an_unknown_number_is_a_key_error():
    with pytest.raises(KeyError, match="EP1000000"):
        patents.legal_status("EP1000000", http_get=_ops(status=404), env=OPS_ENV)


def test_other_refusals_name_the_host_not_the_url():
    with pytest.raises(RuntimeError, match=r"ops\.epo\.org answered HTTP 403"):
        patents.legal_status("EP1000000", http_get=_ops(status=403), env=OPS_ENV)


def test_credentials_go_to_the_token_call_only_and_a_token_is_reused():
    web = _ops()
    patents.legal_status("EP1000000", http_get=web, env=OPS_ENV)
    token_call, lookup = web.calls
    assert "accesstoken" in token_call["url"] and token_call["data"]
    assert lookup["headers"]["Authorization"] == "Bearer TEST-TOKEN-NOT-REAL"
    assert KEY not in json.dumps(lookup) and SECRET not in json.dumps(lookup)

    web = _ops()
    patents.family("EP1000000", http_get=web, env={}, token="given")
    assert len(web.calls) == 1 and "accesstoken" not in web.calls[0]["url"]


def test_without_credentials_it_says_what_to_set():
    with pytest.raises(RuntimeError, match="EPO_OPS_KEY and EPO_OPS_SECRET"):
        patents.legal_status("EP1000000", http_get=_ops(), env={})


# ---- the command (tools.patent_status)


def test_the_command_prints_one_line_per_event(monkeypatch):
    monkeypatch.setattr(fetchers, "http_get", _ops())
    monkeypatch.setenv("EPO_OPS_KEY", KEY)
    monkeypatch.setenv("EPO_OPS_SECRET", SECRET)
    result = tools.patent_status("EP1000000B1")
    assert result["ok"]
    lines = result["text"].splitlines()
    assert lines[0] == "EP1000000B1: family 19000001, 3 members, 3 legal events"
    assert lines[3].startswith("  2005-01-31  EP/FR  -  PG25  LAPSED")
    assert lines[3].endswith("(effective 2004-03-12)")


def test_the_command_line_takes_several_numbers(monkeypatch, capsys):
    from keeptabs.__main__ import main

    monkeypatch.setattr(fetchers, "http_get", _ops())
    monkeypatch.setenv("EPO_OPS_KEY", KEY)
    monkeypatch.setenv("EPO_OPS_SECRET", SECRET)
    with pytest.raises(SystemExit) as exit_:
        main(["patent-status", "EP1000000B1", "EP1000000A1", "--family-only"])
    assert exit_.value.code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "EP1000000B1: 3 family members"
    assert "EP1000000A1: 3 family members" in out


def test_a_refusal_midway_keeps_what_was_read_and_fails(monkeypatch):
    calls = []

    def get(url, **kwargs):
        if "accesstoken" in url:
            return Response(200, (DATA / "epo_ops_token.json").read_bytes())
        calls.append(url)
        if len(calls) > 1:
            return Response(403, b"", {"x-rejection-reason": "RegisteredQuotaPerWeek"})
        return Response(200, (DATA / "epo_ops_family_legal.json").read_bytes())

    monkeypatch.setattr(fetchers, "http_get", get)
    monkeypatch.setenv("EPO_OPS_KEY", KEY)
    monkeypatch.setenv("EPO_OPS_SECRET", SECRET)
    result = tools.patent_status(["EP1000000", "EP2000000"])
    assert result["ok"] is False
    assert result["results"][0]["matched"] and "RegisteredQuotaPerWeek" in result["results"][1]["error"]


def test_the_command_reports_an_unknown_number_and_goes_on(monkeypatch):
    def get(url, **kwargs):
        if "accesstoken" in url:
            return Response(200, (DATA / "epo_ops_token.json").read_bytes())
        if "EP2000000" in url:
            return Response(404, b"")
        return Response(200, (DATA / "epo_ops_family_legal.json").read_bytes())

    monkeypatch.setattr(fetchers, "http_get", get)
    monkeypatch.setenv("EPO_OPS_KEY", KEY)
    monkeypatch.setenv("EPO_OPS_SECRET", SECRET)
    result = tools.patent_status("EP2000000, EP1000000", family_only=True)
    assert result["ok"] is False and "error" in result["results"][0]
    assert result["text"].splitlines()[1] == "EP1000000: 3 family members"


def test_the_command_without_credentials_fails_in_one_line(monkeypatch):
    monkeypatch.delenv("EPO_OPS_KEY", raising=False)
    monkeypatch.delenv("EPO_OPS_SECRET", raising=False)
    monkeypatch.setattr(fetchers, "http_get", _ops())
    result = tools.patent_status("EP1000000")
    assert result["ok"] is False and "developers.epo.org" in result["text"]


def test_the_command_refuses_a_bad_number_before_any_call(monkeypatch):
    web = _ops()
    monkeypatch.setattr(fetchers, "http_get", web)
    with pytest.raises(ValueError):
        tools.patent_status("EP1000000 nonsense")
    assert web.calls == []


def test_an_event_key_ignores_wording_and_new_fields():
    event = {"date": "2005-01-31", "office": "EP", "state": "FR", "code": "PG25",
             "effective": "2004-03-12", "description": "LAPSED", "influence": "-"}
    reworded = {**event, "description": "Lapsed in a contracting state", "fee_year": 5}
    assert patents.event_key(event) == patents.event_key(reworded)
    assert patents.event_key(event) == ("2005-01-31", "EP", "FR", "PG25", "2004-03-12", None)


def test_several_states_in_one_event_are_one_event_each_with_its_own_date():
    legal = {"@code": "PG25", "@desc": "LAPSED:", "@infl": "-",
             "ops:L007EP": {"$": "20050131"},
             "ops:L500EP": [{"ops:L501EP": {"$": "DE"}},
                            {"ops:L501EP": {"$": "FR"}, "ops:L502EP": {"$": "20040101"}}]}
    events = patents._events(legal, "EP")
    assert [(e["state"], e["effective"]) for e in events] == [("DE", None), ("FR", "2004-01-01")]


def test_two_fee_years_paid_on_one_day_stay_two_events():
    def fee(year):
        return {"@code": "PGFP", "@desc": "ANNUAL FEE PAID TO NATIONAL OFFICE:", "@infl": "+",
                "ops:L007EP": {"$": "20050131"},
                "ops:L500EP": {"ops:L501EP": {"$": "DE"}, "ops:L502EP": {"$": "20041130"},
                               "ops:L503EP": {"$": str(year)}}}

    member = {"publication-reference": {"document-id": {"@document-id-type": "docdb",
              "country": {"$": "EP"}, "doc-number": {"$": "1000000"}, "kind": {"$": "B1"}}},
              "ops:legal": [fee(4), fee(5)]}
    events = patents._member(member)["events"]
    assert [e["detail"] for e in events] == ["4", "5"]
    # and two alike events of one member are both kept, while a copy on a second member is not
    same = [{**events[0], "detail": None}, {**events[0], "detail": None}]
    assert len(patents._merge_members([same, same[:1]])) == 2

