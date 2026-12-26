"""One-time approval codes: what an agent can and can't do on the candidate's behalf."""

import json
import shutil
from importlib import resources
from pathlib import Path

import pytest

from offerroom import cli, server
from offerroom.app import OfferRoom, OfferRoomError

SAMPLES = Path(str(resources.files("offerroom").joinpath("samples")))
ME = "human:aanya"


@pytest.fixture
def me(tmp_path):
    """The candidate's terminal: a tailored application is waiting for approval."""
    room = OfferRoom(tmp_path)
    shutil.copy(SAMPLES / "profile.json", room.profile_path)
    (tmp_path / "people.json").write_text(json.dumps({"owners": ["aanya"]}), encoding="utf-8")
    job = json.loads((SAMPLES / "jobs.json").read_text(encoding="utf-8"))[0]
    room.job_add_text(job["text"], job["title"], job["company"], job["url"])
    room.profile_approve(ME)
    room.render("1")
    return room


@pytest.fixture
def agent(me):
    return OfferRoom(me.home, agent_channel=True)


def status(room):
    return room.store.app(1)["status"]


def test_agent_with_the_right_name_but_no_code_is_refused(me, agent):
    with pytest.raises(OfferRoomError, match="one-time code.*code approved 1"):
        agent.set_status("1", "approved", ME, "approve #1")
    with pytest.raises(OfferRoomError, match="one-time code"):
        agent.profile_approve(ME, "approve profile")
    assert status(me) == "tailored"


def test_a_code_works_once_and_ignores_case_and_dashes(me, agent):
    code = me.code_new("approved", 1)["code"]
    agent.set_status("1", "approved", ME, "approve #1", code.lower().replace("-", " "))
    assert status(me) == "approved"
    with pytest.raises(OfferRoomError, match="no active code"):
        agent.set_status("1", "approved", ME, "again", code)


def test_a_code_only_fits_its_own_decision(me, agent):
    code = me.code_new("withdrawn", 1)["code"]
    with pytest.raises(OfferRoomError):
        agent.set_status("1", "approved", ME, "", code)
    with pytest.raises(OfferRoomError):
        agent.profile_approve(ME, "", code)
    assert status(me) == "tailored"


def test_swapping_the_resume_or_profile_voids_the_code(me, agent):
    code = me.code_new("approved", 1)["code"]
    Path(me.store.app(1)["resume_pdf"]).write_bytes(b"a different resume")
    with pytest.raises(OfferRoomError, match="changed"):
        agent.set_status("1", "approved", ME, "", code)
    code = me.code_new("profile")["code"]
    p = me.profile()
    p["skills"].append("Go")
    agent.profile_save(p, "agent:tailor")
    with pytest.raises(OfferRoomError, match="changed"):
        agent.profile_approve(ME, "", code)


def test_codes_expire_lock_after_wrong_tries_and_are_replaced(me, agent):
    old = me.code_new("approved", 1)["code"]
    new = me.code_new("approved", 1)["code"]
    with pytest.raises(OfferRoomError, match="wrong"):
        agent.set_status("1", "approved", ME, "", old)
    for _ in range(4):
        with pytest.raises(OfferRoomError):
            agent.set_status("1", "approved", ME, "", "AAAA-AAAA")
    with pytest.raises(OfferRoomError, match="no active code"):
        agent.set_status("1", "approved", ME, "", new)  # five wrong tries lock even the right code
    code = me.code_new("approved", 1)["code"]
    me.store.db.execute("update codes set expires_at='2000-01-01'")
    me.store.db.commit()
    with pytest.raises(OfferRoomError, match="no active code"):
        agent.set_status("1", "approved", ME, "", code)


def test_the_code_is_never_stored_readably(me):
    code = me.code_new("approved", 1)["code"]
    raw = b"".join(f.read_bytes() for f in me.home.rglob("*") if f.is_file())
    assert code.encode() not in raw and code.replace("-", "").encode() not in raw


def test_agent_cannot_keep_approval_by_calling_itself_human(me, agent):
    p = me.profile()
    p["skills"].append("Kubernetes")
    agent.profile_save(p, ME)
    assert me.profile()["approved"] is False


def test_only_the_candidate_can_skip_a_required_review(me, agent):
    (me.home / "people.json").write_text(json.dumps({"owners": ["aanya"], "mentors": ["priya"],
                                                     "mentor_review": "required"}), encoding="utf-8")
    with pytest.raises(OfferRoomError, match="review is required"):
        me.code_new("approved", 1)
    agent.set_status("1", "approved", ME, "", me.code_new("approved", 1, override=True)["code"])
    assert status(me) == "approved"


def test_the_server_is_an_agent_channel_and_has_no_code_tool(me, monkeypatch):
    monkeypatch.setenv("OFFERROOM_HOME", str(me.home))
    monkeypatch.setattr(server, "_room", None)
    assert server.room().agent_channel
    assert not [t for t in cli.ALL_TOOLS if "code" in t]


def test_the_terminal_command(me, capsys):
    assert cli.main(["--home", str(me.home), "code", "approved", "1"]) == 0
    assert "@tracker approve #1 code " in capsys.readouterr().out
    assert cli.main(["--home", str(me.home), "code", "offer", "1"]) == 1
