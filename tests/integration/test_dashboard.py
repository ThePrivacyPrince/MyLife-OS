"""INT-05 : every dashboard page renders without exceptions, and a button write goes through the services."""
import pytest
from streamlit.testing.v1 import AppTest

from lifeos.config import REPO_ROOT

APP = str(REPO_ROOT / "lifeos" / "dashboard" / "app.py")
def go(at, page):
    """Open a page: pick the workspace that has it, then the page."""
    from lifeos.engines.workspaces import owner_of
    w = owner_of(page)
    at.sidebar.selectbox(key="ws").set_value(w).run()
    return at.sidebar.radio(key=f"nav_{w}").set_value(page).run()


PAGES = ["Today", "Calendar", "Planner", "Plan", "Timeline", "Capital", "Family", "Mission", "Principles", "Decisions", "Ventures", "Money", "Buy list", "Constitution", "Miami Gate", "Risk register", "CAPA", "Capacity", "Audit", "Partner", "Legacy", "Deals", "University", "Jobs", "Studio", "Add", "Recurring", "All tasks", "Review"]


@pytest.fixture
def seeded_db(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFEOS_DB", str(tmp_path / "ui.db"))
    from lifeos.cli import main
    main(["seed"])


@pytest.mark.parametrize("page", PAGES)
def test_int05_pages_render(seeded_db, page):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, page)
    assert not at.exception, at.exception


def test_int06_done_button_completes_task(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    done = [b for b in at.button if b.label == "Done ✓" and not b.disabled]
    assert done, "the P1 task should have an enabled Done button"
    done[0].click().run()
    assert not at.exception
    assert any("Completed" in s.value for s in at.success)


def test_int07_build_the_whole_chain_from_the_plan_page(seeded_db):
    """Vision -> goal link -> objective -> key result, all through the UI forms."""
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Plan")
    at.selectbox(key="v_p").set_value("FIN")
    at.text_input(key="v_t").set_value("Debt-free with real savings")
    [b for b in at.button if b.label == "Add vision"][0].click().run()
    assert not at.exception and any("Vision added" in x.value for x in at.success)

    at.selectbox(key="r_g").set_value("FIN-G003")
    at.selectbox(key="r_v").set_value("FIN-V1")
    [b for b in at.button if b.label == "Connect"][0].click().run()
    assert any("Goal connected" in x.value for x in at.success)

    at.selectbox(key="o_g").set_value("FIN-G003")
    at.text_input(key="o_t").set_value("Know exactly what I owe")
    [b for b in at.button if b.label == "Add objective"][0].click().run()
    assert any("Objective added" in x.value for x in at.success)

    at.selectbox(key="k_o").set_value("FIN-G003-O1")
    at.text_input(key="k_t").set_value("Tax paperwork sessions")
    [b for b in at.button if b.label == "Add key result"][0].click().run()
    assert any("Key result added" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception
    assert any("Tax paperwork sessions" in str(p.value) or "Tax paperwork sessions" in (p.proto.text or "")
               for p in at.get("progress"))


def test_int08_deadline_form_and_timeline(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Plan")
    at.selectbox(key="d_t").set_value("goal")
    at.text_input(key="d_c").set_value("FIN-G003")
    [b for b in at.button if b.label == "Save deadline"][0].click().run()
    assert any("Deadline saved" in x.value for x in at.success), [e.value for e in at.error]
    # moving it again without a reason is refused, visibly
    at.selectbox(key="d_t").set_value("goal")
    at.text_input(key="d_c").set_value("FIN-G003")
    [b for b in at.button if b.label == "Save deadline"][0].click().run()
    assert any("needs a reason" in e.value for e in at.error)
    go(at, "Timeline")
    assert not at.exception
    assert any("Tax compliance" in m.value for m in at.markdown)


def test_int09_level_and_tracking_key_results_render(seeded_db):
    import datetime as dt
    from lifeos.config import get_settings
    from lifeos.db import make_engine, session_factory, unit_of_work
    from lifeos.services import cascade as C
    today = get_settings().today()
    with unit_of_work(session_factory(make_engine())) as s:
        o = C.create_objective(s, goal_code="BUS-G001", title="Buy units", start_date=today)
        lvl = C.create_key_result(s, objective_code=o.code, title="Units ready", cadence="weekly", target=6,
                                  measure="level", unit="units")
        C.create_key_result(s, objective_code=o.code, title="Cash added", cadence="weekly", target=None,
                            measure="manual", unit="USD")
        C.check_in(s, lvl.code, today, 4)
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.sidebar.selectbox(key="ws").set_value("life").run()   # key results live in Life admin now, not on Today
    assert not at.exception
    texts = " ".join(str(p.proto.text) for p in at.get("progress"))
    assert "4 units (as of" in texts and "of 6 units" in texts and "tracking" in texts



@pytest.mark.parametrize("view", ["Agenda", "Week", "Month", "Weekly review", "Build my week"])
def test_int10_planner_views_render(seeded_db, view):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Planner")
    at.session_state["pl_view"] = view
    at.run()
    assert not at.exception, at.exception
    for label in ("◀", "Today", "▶"):
        [b for b in at.button if b.label == label][0].click().run()
        assert not at.exception


def test_int11_add_class_schedule_and_save_weekly_review(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Planner")
    at.text_input(key="se_t").set_value("Contracts")
    at.multiselect(key="se_days").set_value(["MO", "TU", "WE", "TH", "FR", "SA", "SU"])
    [b for b in at.button if b.label == "Add schedule"][0].click().run()
    assert any("Schedule added" in x.value for x in at.success), [e.value for e in at.error]
    assert any("Contracts" in m.value for m in at.markdown)
    at.session_state["pl_view"] = "Weekly review"
    at.run()
    [b for b in at.button if b.label == "Save weekly review"][0].click().run()
    assert not at.exception
    assert any("Weekly review saved" in x.value for x in at.success), [e.value for e in at.error]



def test_int12_edit_task_from_the_card(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    k = next(w.key for w in at.text_input if w.key and w.key.startswith("e_t"))
    suffix = k[len("e_t"):]
    at.text_input(key=k).set_value("Finish RXO onboarding (all forms)")
    at.number_input(key=f"e_m{suffix}").set_value(90)
    [b for b in at.button if b.label == "Save changes"][0].click().run()
    assert not at.exception
    assert any("Task updated" in x.value for x in at.success), [e.value for e in at.error]
    assert any("Finish RXO onboarding (all forms)" in m.value for m in at.markdown)


def test_int13_priority_edit_without_reason_is_refused_visibly(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    k = next(w.key for w in at.radio if w.key and w.key.startswith("e_pr"))
    at.radio(key=k).set_value(3)
    [b for b in at.button if b.label == "Save changes"][0].click().run()
    assert any("needs a reason" in e.value for e in at.error)


def test_int14_edit_routine(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Recurring")
    k = next(w.key for w in at.text_input if w.key and w.key.startswith("re_t"))
    at.text_input(key=k).set_value("Bedroom reset (10 min)")
    btn = [b for b in at.button if b.label == "Save routine"]
    idx = [w.key for w in at.text_input if w.key and w.key.startswith("re_t")].index(k)
    btn[idx].click().run()
    assert not at.exception
    assert any("Routine updated" in x.value for x in at.success), [e.value for e in at.error]



def test_int15_outcome_then_evening_check_then_yesterday_card(seeded_db):
    import datetime as dt
    from lifeos.config import get_settings
    from lifeos.db import make_engine, session_factory, unit_of_work
    from lifeos.services import outcomes as O
    today = get_settings().today()
    with unit_of_work(session_factory(make_engine())) as s:
        O.add_outcome(s, any_day=today, title="First pay date confirmed in writing", pillar="FIN")
        # the evening check plans tomorrow, which on a Sunday is next week - give that week an outcome too
        O.add_outcome(s, any_day=today + dt.timedelta(days=1), title="Pay date in writing (next week)", pillar="FIN")
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert any("First pay date confirmed in writing" in m.value for m in at.markdown)
    k = str(today + dt.timedelta(days=1))
    at.text_input(key=f"d_n{k}").set_value("Call RXO payroll about first pay date")
    at.text_input(key=f"d_w{k}").set_value("VX seller")
    at.text_input(key=f"d_q{k}").set_value("$300 off with trailer")
    at.text_area(key=f"d_s{k}").set_value("I can pick it up Saturday with cash. Would you take $4,500?")
    at.number_input(key=f"d_h{k}").set_value(9.0)
    [b for b in at.button if b.label == "Save the plan"][0].click().run()
    assert not at.exception
    assert any("plan saved" in x.value for x in at.success), [e.value for e in at.error]
    with unit_of_work(session_factory(make_engine())) as s:
        from lifeos.services import daily_check as D
        c = D.get_check(s, today + dt.timedelta(days=1))
        assert c.progress_task.title == "Call RXO payroll about first pay date"
        assert c.awake_minutes == 540 and c.ask_area == "price"


def test_int16_planner_outcome_manager_and_review_closeout(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Planner")
    at.text_input(key="oa_t").set_value("Stipend amount confirmed in writing")
    [b for b in at.button if b.label == "Add outcome"][0].click().run()
    assert any("Outcome added" in x.value for x in at.success), [e.value for e in at.error]
    at.session_state["pl_view"] = "Weekly review"
    at.run()
    assert not at.exception
    close = [b for b in at.button if b.label == "Close"]
    close[0].click().run()
    assert any("needs evidence" in e.value for e in at.error), "achieved without evidence is refused"


@pytest.mark.parametrize("view", ["By pillar", "Board", "Table"])
def test_int17_all_tasks_views(seeded_db, view):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "All tasks")
    at.session_state["all_view"] = view
    at.run()
    assert not at.exception, at.exception
    if view != "Table":
        labels = [e.label for e in at.expander]
        assert any(l.startswith("💼 Business") for l in labels) or view == "Board"
        done = [b for b in at.button if b.label in ("○", "✓")]
        done[0].click().run()
        assert not at.exception


@pytest.mark.parametrize("view", ["By pillar", "Roadmap", "Chart"])
def test_int18_timeline_views(seeded_db, view):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Timeline")
    at.session_state["tl_view"] = view
    at.run()
    assert not at.exception, at.exception


def test_int19_set_a_deadline_from_the_timeline(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Timeline")
    [b for b in at.button if b.label == "Set"][0].click().run()
    assert not at.exception
    assert any("Deadline set" in x.value for x in at.success), [e.value for e in at.error]



def test_int20_money_add_fund_set_aside_and_before_you_buy(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Money")
    assert not at.exception
    at.text_input(key="afnholiday").set_value("Christmas 2026")
    at.text_input(key="aftholiday").set_value("300")
    [b for b in at.button if b.label == "Add"][1].click().run()
    assert any("Added" in x.value for x in at.success), [e.value for e in at.error]
    amt = next(w.key for w in at.text_input if w.key and w.key.startswith("amtfd"))
    at.text_input(key=amt).set_value("40")
    [b for b in at.button if b.label == "Set aside"][0].click().run()
    assert any("Set aside" in x.value for x in at.success), [e.value for e in at.error]
    assert any("$40 of $300 saved" in str(p.proto.text) for p in at.get("progress"))
    at.text_input(key="byb_i").set_value("Sneakers")
    at.text_input(key="byb_p").set_value("180")
    [b for b in at.button if b.label == "Check it"][0].click().run()
    [b for b in at.button if b.label == "Skip it - keep the money"][0].click().run()
    assert any("Kept $180" in x.value for x in at.success)



@pytest.mark.parametrize("view", ["Best candidates", "Compare", "Fleet", "Passed"])
def test_int21_deals_views_and_add_listing(seeded_db, view):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Deals")
    at.text_input(key="na_t").set_value("2019 Yamaha VX Cruiser - Kingston")
    at.text_input(key="na_p").set_value("4800")
    [b for b in at.button if b.label == "Add listing"][0].click().run()
    assert any("Listing added" in x.value for x in at.success), [e.value for e in at.error]
    at.session_state["dq_view"] = view
    at.run()
    assert not at.exception, at.exception



@pytest.mark.parametrize("view", ["This semester", "Review", "Notes", "From work", "Catalog", "Library", "History", "Exams", "Hands-on",
                                  "Report card"])
def test_int22_university_views(seeded_db, view):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "University")
    at.session_state["uni_view"] = view
    at.run()
    assert not at.exception, at.exception


def test_int23_start_unit_then_review_a_card(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "University")
    [b for b in at.button if b.label == "Start this unit"][0].click().run()
    assert any("Unit started" in x.value for x in at.success), [e.value for e in at.error]
    at.session_state["uni_view"] = "Review"
    at.run()
    [b for b in at.button if b.label == "Show answer"][0].click().run()
    [b for b in at.button if b.label == "✅ Knew it"][0].click().run()
    assert not at.exception


def test_int24_write_a_daily_study_note(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "University")
    at.session_state["uni_view"] = "Notes"
    at.run()
    at.text_area(key="nt_body").set_value("Order of precedence decides MSA vs order form conflicts #contracts")
    at.selectbox(key="nt_course").set_value("LOPS201").run()
    at.selectbox(key="nt_unit").set_value("LOPS201-U1")
    [b for b in at.button if b.label == "Save note"][0].click().run()
    assert any("Note saved" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception
    assert any("Order of precedence" in m.value for m in at.markdown)


def test_int25_job_prep_role_to_strategy_requirements_and_task(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Jobs")
    assert not at.exception, at.exception
    at.text_input(key="jr_company").set_value("Acme")
    at.text_input(key="jr_title").set_value("Legal Operations Assistant")
    at.text_area(key="jr_posting").set_value("- Review NDAs, MSAs and DPAs for attorney review\n- Manage Ironclad workflows")
    at.multiselect(key="jr_courses").set_value(["LOPS201"])
    [b for b in at.button if b.label == "Create role"][0].click().run()
    assert any("Role created" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    rid = at.session_state["job_sel"]
    at.text_area(key=f"js{rid}pitch").set_value("GRC analyst who already reviews vendor MSAs and DPAs")
    [b for b in at.button if b.label == "Save strategy"][0].click().run()
    assert any("Strategy saved" in x.value for x in at.success)
    at.text_area(key=f"js{rid}problem").set_value("Attorneys lose hours to routine contracts")
    [b for b in at.button if b.label == "Save big picture"][0].click().run()
    assert any("Big picture saved" in x.value for x in at.success)
    at.text_input(key=f"ain{rid}").set_value("Renewal reminders from repository dates")
    [b for b in at.button if b.label == "Add idea"][0].click().run()
    assert any("Idea added" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "→ Prep task"][0].click().run()
    assert any("Demo task added" in x.value for x in at.success), [e.value for e in at.error]
    at.text_input(key=f"jt{rid}").set_value("Timed NDA redline")
    [b for b in at.button if b.label == "Add task"][0].click().run()
    assert any("Prep task added" in x.value for x in at.success), [e.value for e in at.error]
    for v in ["Story bank", "Roles"]:
        at.session_state["job_view"] = v
        at.run()
        assert not at.exception, at.exception
    go(at, "Today")
    assert not at.exception


def test_int26_studio_brand_then_piece_to_posted(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Studio")
    assert not at.exception, at.exception
    at.session_state["studio_view"] = "Brands"
    at.run()
    at.text_input(key="bn_n").set_value("Valentino Beauty")
    at.selectbox(key="bn_s").set_value("gifted")
    [b for b in at.button if b.label == "Add brand"][0].click().run()
    assert any("Brand added" in x.value for x in at.success), [e.value for e in at.error]
    at.session_state["studio_view"] = "Content"
    at.run()
    at.text_input(key="sn_t").set_value("Vendetta - 15s commercial")
    [b for b in at.button if b.label == "Add piece"][0].click().run()
    assert any("Piece added" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "📋 Schedule it"][0].click().run()
    assert not at.exception, at.exception
    go(at, "Today")
    assert not at.exception


def test_int27_debt_playbook_terms_plan_and_micro_payment(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Money")
    assert not at.exception, at.exception
    from lifeos.config import get_settings
    from lifeos.db import make_engine, init_db, session_factory, unit_of_work
    from lifeos.services import money as M
    eng = make_engine(get_settings().database_url)
    init_db(eng)
    with unit_of_work(session_factory(eng)) as s:
        fid = M.create_fund(s, name="Card A", space="owed", target=2000).id
    at.run()
    at.text_input(key=f"dt{fid}a").set_value("24.99")
    at.text_input(key=f"dt{fid}m").set_value("60")
    at.number_input(key=f"dt{fid}d").set_value(15)
    [b for b in at.button if b.label == "Save terms"][0].click().run()
    assert any("Terms saved" in x.value for x in at.success), [e.value for e in at.error]
    at.selectbox(key="dp_strat").set_value("snowball")
    at.text_input(key="dp_micro_amt").set_value("8")
    [b for b in at.button if b.label == "Save plan"][0].click().run()
    assert any("Plan saved" in x.value for x in at.success), [e.value for e in at.error]
    micro = [b for b in at.button if b.label.startswith("☕ Micro-pay")]
    assert micro, "micro-payment button shows on day one"
    micro[0].click().run()
    assert any("Micro-payment logged" in x.value for x in at.success), [e.value for e in at.error]
    goal = [b for b in at.button if b.label.startswith("🎯 Make")]
    goal[0].click().run()
    assert not at.exception, at.exception
    go(at, "Today")
    assert not at.exception


def test_int28_capital_plan_import_and_fund_an_item(seeded_db, tmp_path):
    f = tmp_path / "cap.yaml"
    f.write_text("""
living_monthly: 600
income:
  - {name: Weekly job, kind: weekly, first_date: 2026-12-04, rate: 25, hours_first: 30, hours: 40, end_date: 2027-05-28}
phases:
  - number: 1
    name: Accumulation
    start: 2026-12-01
    end: 2027-02-28
    items:
      - {title: "Jet ski #1", amount: 5000, category: buy}
""")
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Capital")
    assert not at.exception, at.exception
    at.text_input(key="cp_path").set_value(str(f))
    [b for b in at.button if b.label == "Import"][0].click().run()
    assert any("Plan imported" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "Create a Money fund for it"][0].click().run()
    assert any("Fund created" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    go(at, "Today")
    assert not at.exception


def test_int29_missing_plan_file_shows_an_error_not_a_crash(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Capital")
    at.text_input(key="cp_path").set_value("data/plans/not-there.yaml")
    [b for b in at.button if b.label == "Import"][0].click().run()
    assert not at.exception, at.exception
    assert any("upload button" in e.value for e in at.error)


def test_int30_family_import_calendar_and_records(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert at.sidebar.selectbox(key="ws").options[0].endswith("Today")
    go(at, "Family")
    assert not at.exception, at.exception
    from lifeos.config import get_settings
    from lifeos.db import make_engine, init_db, session_factory, unit_of_work
    from lifeos.services import family as F
    eng = make_engine(get_settings().database_url)
    init_db(eng)
    import datetime as dt
    with unit_of_work(session_factory(eng)) as s:
        F.import_text(s, "actions:\n  - {title: Call legal help line, due: 2026-11-30, tier: 1}\n", dt.date(2026, 11, 29))
    at.run()
    assert not at.exception, at.exception
    at.text_input(key="fechronologyt").set_value("Son born")
    at.date_input(key="fechronologyd").set_value(dt.date(2025, 8, 30))
    [b for b in at.button if b.label == "Save"][0].click().run()
    assert any("Saved" in x.value for x in at.success), [e.value for e in at.error]
    go(at, "Today")
    assert not at.exception


def test_int31_family_grc_load_framework_and_every_tab(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Family")
    [b for b in at.button if b.label == "📚 Load the NY custody framework"][0].click().run()
    assert any("Framework loaded" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    at.text_input(key="nr_t").set_value("No order - status quo forms")
    at.selectbox(key="nr_l").set_value(4)
    at.selectbox(key="nr_i").set_value(5)
    [b for b in at.button if b.label == "Add risk"][0].click().run()
    assert any("Risk added" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "Record this week"][0].click().run()
    assert any("Weekly check recorded" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception


def test_int32_mission_import_check_in_and_today(seeded_db):
    from tests.unit.test_mission import PLAN
    from lifeos.config import get_settings
    from lifeos.db import make_engine, init_db, session_factory, unit_of_work
    eng = make_engine(get_settings().database_url)
    init_db(eng)
    with unit_of_work(session_factory(eng)) as s:
        MS_ = __import__("lifeos.services.mission", fromlist=["x"])
        MS_.import_text(s, PLAN)
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    go(at, "Mission")
    assert not at.exception, at.exception
    [b for b in at.button if b.label == "Save check-in"][0].click().run()
    assert any("Check-in saved" in x.value for x in at.success) or at.error, "saves or explains"
    assert not at.exception, at.exception


def test_int33_principles_add_seal_live_and_banner(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Principles")
    assert not at.exception, at.exception
    at.text_input(key="pr_text").set_value("Selective, not scattered.")
    at.text_area(key="pr_why").set_value("Focus compounds.")
    at.selectbox(key="pr_tier").set_value("core")
    [b for b in at.button if b.label == "Add principle"][0].click().run()
    assert any("Principle added" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "✔ I lived this today"][0].click().run()
    assert any("Logged" in x.value for x in at.success)
    go(at, "Today")
    assert not at.exception
    assert any("Selective, not scattered" in m.value for m in at.markdown)


def test_int34_quick_decision_from_today_and_decisions_page(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.text_input(key="qdtodayt").set_value("Hungry - did 1 DoorDash for food")
    at.radio(key="qdtodayd").set_value("neutral")
    at.text_input(key="qdtodaymi").set_value("16")
    at.text_input(key="qdtodayb").set_value("3 more dashes, stack $50")
    [b for b in at.button if b.label == "Log"][0].click().run()
    assert any("Logged" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    go(at, "Decisions")
    assert not at.exception, at.exception
    assert any("DoorDash" in m.value for m in at.markdown)


def test_int35_keep_payday_meeting_and_habits(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Money")
    assert not at.exception, at.exception
    at.text_input(key="pd_amt").set_value("800").run()
    assert not at.exception, at.exception
    at.selectbox(key="pd_of").set_value(None)
    [b for b in at.button if b.label == "✅ Record payday"][0].click().run()
    assert any("Payday recorded" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "Save the meeting"][0].click().run()
    assert any("Meeting done" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "✅ Yes"][0].click().run()
    assert not at.exception, at.exception
    go(at, "Capital")
    assert not at.exception and any("Vault level" in m.value for m in at.markdown)


def test_int36_ventures_add_spot_and_measure(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Ventures")
    assert not at.exception, at.exception
    at.text_input(key="nv_n").set_value("Jet Life Jet Skis")
    [b for b in at.button if b.label == "Add venture"][0].click().run()
    assert any("Venture added" in x.value for x in at.success), [e.value for e in at.error]
    at.text_input(key="vn_t").set_value("Waivers on paper")
    [b for b in at.button if b.label == "Add pain point"][0].click().run()
    assert any("Spotted" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception


def test_int37_ventures_grc_card_tabs_render_and_save(seeded_db):
    import datetime as dt
    from lifeos.config import get_settings
    from lifeos.db import make_engine, init_db, session_factory, unit_of_work
    from lifeos.services import ventures as V
    eng = make_engine(get_settings().database_url)
    init_db(eng)
    with unit_of_work(session_factory(eng)) as s:
        rxo = V.add_venture(s, "RXO", kind="job", role="Logistics")
        i = V.spot(s, rxo.id, "Dispatch tracker updated by hand", dt.date(2026, 12, 9), kind="grc")
        V.add_need(s, i.id, "Power Query")
        V.add_test(s, i.id, dt.date(2026, 12, 9), objective="Bad entry flagged", expected="Red cell")
        V.add_solution(s, "Validation template", "template", dt.date(2026, 12, 9), ownership="owned")
        iid = i.id
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Ventures")
    assert not at.exception, at.exception
    at.text_area(key=f"im{iid}root_cause").set_value("No validation on entry")
    at.selectbox(key=f"im{iid}likelihood").set_value(4)
    at.button(key=f"im{iid}sv").click().run()
    assert any("Saved" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    with unit_of_work(session_factory(eng)) as s:
        i = V.get(s, iid)
        assert i.root_cause == "No validation on entry" and i.likelihood == 4 and i.kind == "grc"
    go(at, "University")
    at.session_state["uni_view"] = "From work"
    at.run()
    assert not at.exception and any("Power Query" in m.value for m in at.markdown)


def test_int38_one_task_park_and_recovery_from_today(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.text_input(key="fo_newt").set_value("Draft the AI risk assessment, part 1")
    at.text_input(key="fo_news").set_value("Open a blank doc, write 5 headings")
    at.text_input(key="fo_newb").set_value("List the 5 risks as bullets")
    [b for b in at.button if b.label.startswith("Set the one task")][0].click().run()
    assert any("Set." in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "🟡 Did the bad-day version"][0].click().run()
    assert any("Counts as a win" in x.value for x in at.success), [e.value for e in at.error]
    at.text_input(key="pk_t").set_value("Sell RentalOS to marinas")
    [b for b in at.button if b.label == "Park"][0].click().run()
    assert any("Parked" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception
    for page in ("Money", "Mission", "Decisions", "Planner"):
        go(at, page)
        assert not at.exception, (page, at.exception)
    at.session_state["pl_view"] = "Weekly review"
    go(at, "Planner")
    assert not at.exception and any("Parking lot" in m.value for m in at.markdown)


@pytest.mark.parametrize("w", ["work", "biz_a", "biz_b", "training", "money", "family", "life"])
def test_int39_every_workspace_home_renders(seeded_db, w):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.sidebar.selectbox(key="ws").set_value(w).run()
    assert not at.exception, at.exception
    assert at.sidebar.radio(key=f"nav_{w}").value == "Home"
    assert any("Moderate" in m.value or "Critical" in m.value for m in at.markdown)  # the tier tiles


def test_int40_quick_add_lands_in_workspace_and_lessons_close_out(seeded_db):
    from lifeos.config import get_settings
    from lifeos.db import make_engine, init_db, session_factory, unit_of_work
    from lifeos.models import Task, Venture
    from sqlalchemy import select
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.sidebar.selectbox(key="ws").set_value("work").run()
    at.text_input(key="qa_t_work").set_value("Draft the vendor tiering memo")
    at.selectbox(key="qa_c_work").set_value("major")
    [b for b in at.button if b.label == "Add"][0].click().run()
    assert any("Added to Work" in x.value for x in at.success), [e.value for e in at.error]
    eng = make_engine(get_settings().database_url)
    init_db(eng)
    with unit_of_work(session_factory(eng)) as s:
        t = s.scalar(select(Task).where(Task.title == "Draft the vendor tiering memo"))
        assert (t.workspace, t.consequence) == ("work", "major")
    # the task doesn't show up in another workspace
    at.sidebar.selectbox(key="ws").set_value("biz_a").run()
    assert not any("Draft the vendor tiering memo" in m.value for m in at.markdown)
    # lessons: add the engagement in the work workspace, log, close
    at.sidebar.selectbox(key="ws").set_value("work").run()
    at.sidebar.radio(key="nav_work").set_value("Ventures").run()
    at.text_input(key="nv_n").set_value("Old Job")
    at.selectbox(key="nv_k").set_value("job")
    [b for b in at.button if b.label == "Add venture"][0].click().run()
    assert any("Venture added" in x.value for x in at.success), [e.value for e in at.error]
    at.sidebar.radio(key="nav_work").set_value("Lessons").run()
    assert not at.exception, at.exception
    at.text_input(key="ls_t").set_value("Irrelevant routes on screen caused attention fatigue")
    at.checkbox(key="ls_cf").check()
    [b for b in at.button if b.label == "Log it"][0].click().run()
    assert any("Logged" in x.value for x in at.success), [e.value for e in at.error]
    at.text_area(key="ls_close").set_value("Overnights didn't fit; moved to a day contract.")
    [b for b in at.button if b.label == "Close Old Job"][0].click().run()
    assert any("closed - lessons kept" in x.value for x in at.success), [e.value for e in at.error]
    with unit_of_work(session_factory(eng)) as s:
        assert s.scalar(select(Venture).where(Venture.name == "Old Job")).active is False
    assert any("Playbook" in h.value for h in at.subheader)
    assert not at.exception, at.exception


def test_int41_build_approve_and_export_the_week(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Planner")
    at.session_state["pl_view"] = "Build my week"
    at.run()
    [b for b in at.button if b.label == "Build this week's plan"][0].click().run()
    assert any("Proposal ready" in x.value for x in at.success), [e.value for e in at.error]
    assert any("Proposed - nothing has moved yet" in m.value for m in at.markdown)
    drops = [b for b in at.button if b.label == "Drop"]
    if drops:
        drops[0].click().run()
        assert any("Dropped" in x.value for x in at.success), [e.value for e in at.error]
    [b for b in at.button if b.label == "✅ Approve this week"][0].click().run()
    assert any("your week is planned" in x.value for x in at.success), [e.value for e in at.error]
    assert at.get("download_button"), "phone export appears once approved"
    assert not at.exception, at.exception


def test_int42_buy_list_add_check_off_and_see_spending(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Buy list")
    assert not at.exception, at.exception
    form_inputs = [x for x in at.text_input if x.label == "What is it?"]
    form_inputs[0].input("Contacts")
    [x for x in at.text_input if x.label == "Expected price ($)"][0].input("180")
    [b for b in at.button if b.label == "Add to the buy list"][0].click().run()
    assert any("On the buy list" in x.value for x in at.success), [e.value for e in at.error]
    assert any("**Contacts** · $180" in m.value for m in at.markdown), [m.value for m in at.markdown][:40]
    [b for b in at.button if b.label == "✅ Bought"][0].click().run()
    assert any("Checked off" in x.value for x in at.success), [e.value for e in at.error]
    assert any(m.label == "Spent this month" and m.value == "$180" for m in at.metric)
    at.session_state["bl_period"] = "year"
    at.run()
    assert any(m.label == "Spent" and m.value == "$180" for m in at.metric)
    assert at.get("download_button")
    assert not at.exception, at.exception


def test_int43_governance_dashboard_check_in_and_constitution(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.sidebar.selectbox(key="ws").set_value("gov").run()
    assert any("Executive dashboard" in t.value for t in at.title), [t.value for t in at.title]
    assert any("Liquid runway" in m.value for m in at.markdown)
    at.text_input(key="gv_cash").input("6000")
    at.text_input(key="gv_burn").input("1500")
    at.button(key="gv_save").click().run()
    assert any("Runway updated" in x.value for x in at.success), [e.value for e in at.error]
    assert any("Amber mode" in x.value for x in at.warning), [w.value for w in at.warning]
    at.number_input(key="gv_ci_sl").set_value(7.5)
    at.button(key="gv_ci_ok").click().run()
    assert any("Checked in" in x.value for x in at.success), [e.value for e in at.error]
    go(at, "Constitution")
    assert any("Article VII" in m.value for m in at.markdown)
    go(at, "Today")
    assert any("Amber mode" in m.value for m in list(at.caption) + list(at.warning) + list(at.error)), "the mode shows on Today"
    assert not at.exception, at.exception


def test_int44_gate_risks_and_capa_pages(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Miami Gate")
    at.text_input(key="gtn_t").input("Second jet ski")
    at.text_input(key="gtn_a").input("6500")
    at.selectbox(key="gtn_e").set_value("excited")
    at.button(key="gtn_ok").click().run()
    assert any("In the gate" in x.value for x in at.success), [e.value for e in at.error]
    assert any("Restraint window" in m.value for m in at.markdown)
    go(at, "Risk register")
    at.text_input(key="rkn_t").input("Overextension")
    at.selectbox(key="rkn_l").set_value(4)
    at.selectbox(key="rkn_i").set_value(4)
    at.button(key="rkn_ok").click().run()
    assert any("Risk added" in x.value for x in at.success), [e.value for e in at.error]
    go(at, "CAPA")
    for k, v in {"ca_t": "Impulse buy", "ca_i": "Bought shoes", "ca_m": "Skipped the wait",
                 "ca_r": "Temporary emotion", "ca_u": "Wait 24 h over $40"}.items():
        (at.text_input(key=k) if k == "ca_t" else at.text_area(key=k)).input(v)
    at.button(key="ca_ok").click().run()
    assert any("CAPA opened" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception


def test_int45_capacity_audit_partner_and_legacy(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Capacity")
    at.text_input(key="cyn_t").input("Coaching offer")
    at.text_input(key="cyn_h").input("4")
    at.button(key="cyn_ok").click().run()
    assert any("Started" in x.value for x in at.success), [e.value for e in at.error]
    go(at, "Audit")
    assert any("Article VII" in m.value for m in at.markdown)
    at.button(key="au_ok").click().run()
    assert any("Audit saved" in x.value for x in at.success), [e.value for e in at.error]
    go(at, "Partner")
    at.text_area(key="pa_q").input("I'm pissed and want to prove them wrong by buying a $5,000 boat").run()
    assert any("bear case" in m.value for m in at.markdown) and at.warning
    go(at, "Legacy")
    at.text_input(key="lt_t").input("On patience")
    at.text_area(key="lt_x").input("Restraint is power.")
    at.button(key="lt_ok").click().run()
    assert any("vault" in x.value for x in at.success), [e.value for e in at.error]
    assert not at.exception, at.exception


def test_int46_business_goals_page_shows_its_plan(seeded_db):
    import datetime as dt
    from lifeos.db import make_engine, session_factory, unit_of_work
    from lifeos.services.plan_import import import_plan
    with unit_of_work(session_factory(make_engine())) as s:
        import_plan(s, {"plan": "Handoff", "workspace": "biz_b",
                        "goals": [{"key": "g", "pillar": "BUS", "title": "Someone else runs it", "target_date": "2027-09-06"}],
                        "objectives": [{"goal": "g", "title": "Write the playbook", "start": "2027-01-04", "end": "2027-03-31"}],
                        "tasks": [{"title": "Time audit", "due": "2027-01-10"}]}, today=dt.date(2026, 12, 28))
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.sidebar.selectbox(key="ws").set_value("biz_b").run()
    at.sidebar.radio(key="nav_biz_b").set_value("Goals").run()
    assert not at.exception, at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "Someone else runs it" in md and "Write the playbook" in md and "Time audit" in md
    at.sidebar.selectbox(key="ws").set_value("biz_a").run()
    at.sidebar.radio(key="nav_biz_a").set_value("Goals").run()
    assert "Someone else runs it" not in " ".join(m.value for m in at.markdown)


def test_int47_calendar_and_inbox(seeded_db):
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    go(at, "Calendar")
    assert not at.exception, at.exception
    at.text_input(key="ib_new").input("Call the dentist").run()
    assert any("inbox" in x.value for x in at.success), [e.value for e in at.error]
    box = next(c for c in at.checkbox if "Call the dentist" in c.label)
    box.check().run()                                  # a P1 is open in the seed, so the P1-first gate says why
    assert any("Gated" in x.value for x in at.warning), [e.value for e in at.error]
    assert not next(c for c in at.checkbox if "Call the dentist" in c.label).value      # unticked again
    first = at.checkbox[0]
    first.check().run()
    assert any("Done" in x.value for x in at.success) or at.warning
    for view in ["1 day", "7 days", "Month", "3 days"]:
        at.selectbox(key="cal_n").set_value(view).run()
        at.button(key="cal_next").click().run()
        at.button(key="cal_prev").click().run()
        at.button(key="cal_today").click().run()
        assert not at.exception, (view, at.exception)
