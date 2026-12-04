"""Company names, filters, cross-board twins, folder names and job.md."""

from datetime import date, timedelta
from pathlib import Path

import pytest

import aa_lib as L
import scrape_core as C


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Acme Inc.", "acme"),
        ("Acme, LLC", "acme"),
        ("Acme Ltd", "acme"),
        ("Acme Limited", "acme"),
        ("Acme GmbH", "acme"),
        ("Acme GmbH & Co. KG", "acme"),
        ("Acme AG", "acme"),
        ("Acme S.A.", "acme"),
        ("Acme B.V.", "acme"),
        ("Acme N.V.", "acme"),
        ("Acme AB", "acme"),
        ("Acme AS", "acme"),
        ("Acme Oy", "acme"),
        ("Acme Pty Ltd", "acme"),
        ("Acme SAS", "acme"),
        ("Acme Corp.", "acme"),
        ("The Acme Group", "acme"),
        ("Café Müller GmbH", "cafe muller"),
        ("AS", "as"),
        ("Ltd", "ltd"),
        ("Zoë  Systems", "zoe systems"),
    ],
)
def test_company_key_strips_legal_suffixes(name, expected):
    assert C.company_key(name) == expected


def test_twin_ignores_gender_marks_and_region_detail():
    a = C.twin_key("Acme GmbH", "Software Engineer (m/f/d)", "Berlin, BE, Germany")
    b = C.twin_key("ACME", "Software Engineer (w/m/x)", "Berlin, Germany")
    assert C.is_twin(a, b)
    assert not C.is_twin(a, C.twin_key("Acme", "Software Engineer", "Munich, Germany"))
    assert not C.is_twin(a, C.twin_key("Acme", "Senior Software Engineer", "Berlin"))
    assert not C.is_twin(a, C.twin_key("Other", "Software Engineer", "Berlin"))
    assert C.is_twin(a, C.twin_key("Acme", "Software Engineer", ""))  # no location: the rest decides
    assert not C.is_twin(C.twin_key("", "Engineer", "Berlin"), C.twin_key("", "Engineer", "Berlin"))


def test_twin_index_and_recent_rows():
    index = C.TwinIndex()
    index.add("Acme Inc", "Data Analyst", "Paris, France")
    assert index.find("Acme", "Data Analyst (m/f/d)", "Paris")
    assert not index.find("Acme", "Data Scientist", "Paris")
    today = date(2026, 11, 3)
    assert C.recent_enough("2026-10-20 09:00", 30, today)
    assert not C.recent_enough("2026-08-01 09:00", 30, today)
    assert C.recent_enough(today - timedelta(days=3), 30, today)
    assert C.recent_enough("not a date", 30, today)


def test_filters_are_empty_by_default_and_work():
    lemmas = C.Lemmas(["en"])
    none = C.Filters({}, lemmas)
    assert none.reason({"title": "Staff Nurse", "company": "X", "job_level": "Director"}) is None
    assert none.excluded_company("Anyone") is None
    f = C.Filters(
        {
            "exclude_companies": ["Example Staffing"],
            "exclude_seniority_level": ["director", "intern"],
            "filter_title_terms": ["sales"],
        },
        lemmas,
    )
    assert f.excluded_company("Example Staffing GmbH") == "Example Staffing"
    assert f.reason({"title": "Director of Operations", "company": "A"}) == "level"
    assert (
        f.reason({"title": "Analyst", "company": "A", "job_level": "Internship"}) is None
    )  # "intern" is not "internship"
    assert f.reason({"title": "Analyst Intern (m/f/d)", "company": "A"}) == "level"
    assert f.reason({"title": "Sales Analyst", "company": "A"}) == "term"
    assert f.reason({"title": "Salesforce Analyst", "company": "A"}) is None


def test_employment_filter():
    assert C.employment_ok("fulltime, contract", ["contract"])
    assert not C.employment_ok("internship", ["fulltime", "contract"])
    assert C.employment_ok("", ["fulltime"])  # a board that names no type
    assert C.employment_ok(float("nan"), ["fulltime"])
    assert C.employment_ok("internship", [])
    assert C.employment_label("fulltime, contract") == "Full-time, Contract"


def test_google_term_follows_recency():
    assert C.google_search_term("Data Analyst", "Berlin", 1) == "Data Analyst jobs near Berlin since yesterday"
    assert C.google_search_term("Data Analyst", "", 3).endswith("jobs in the last 3 days")
    assert C.google_search_term("X", "Y", 7).endswith("in the last week")
    assert C.google_search_term("X", "Y", 20).endswith("in the last month")
    assert C.google_search_term("X", "Y", 0) == "X jobs near Y"
    assert C.hours_old(2) == 48 and C.hours_old(0) is None


def test_folder_name_follows_the_fixture_pattern():
    assert (
        C.folder_name("4399000001", "Lumenfield Logistics", "Operations Analyst")
        == "4399000001_Lumenfield-Logistics_Operations-Analyst"
    )
    assert C.folder_name("9123", "Café / Ünï", "") == "9123_Café-Ünï_Unknown"  # accents stay, path characters go
    assert C.folder_name("1", "Acme", 'Dev (m/w/d): "Core"') == "1_Acme_Dev-(mwd)-Core"
    assert len(C.folder_name("9123", "x" * 300, "y" * 90).encode()) <= 200
    assert len(C.folder_name("9123", "é" * 300, "y").encode()) <= 200


def test_job_md_is_read_by_the_other_tools():
    text = C.job_md(
        {
            "title": "Data Analyst: Growth",
            "company": "Acme",
            "url": "https://x.example/jobs/1?id=2",
            "apply_url": "https://careers.acme.example/42",
            "source": "indeed",
            "found": "2026-11-03 09:00",
            "posted": "2026-11-02",
            "location": "Berlin, Germany",
            "employment": "Full-time",
            "description": "Intro\n# Not a section\n## Neither\nWhat you do:\n- a thing",
        }
    )
    ov = L.job_overview(text)
    assert ov["Job Title"] == "Data Analyst: Growth" and ov["Job URL"] == "https://x.example/jobs/1?id=2"
    assert ov["Apply URL"] == "https://careers.acme.example/42" and ov["Source"] == "indeed"
    assert ov["Match Score"] == "" and ov["Matched Resume"] == "" and ov["Employment type"] == "Full-time"
    assert "# Not a section" not in [line.strip() for line in text.splitlines()]
    body = L.job_description(text)
    assert "What you do:" in body and "### Not a section" in body and "#### Neither" in body
    titles = [t for _l, t, _s, _e in L.md_sections(text)]
    assert titles == [
        "Job Discovery & Scoring",
        "1. Overview",
        "2. Job Description",
        "Not a section",
        "Neither",
        "3. Match Reasoning and Discussions",
        "Why Matched?",
        "Gaps?",
    ]
    bare = C.job_md({"title": "t", "company": "c", "url": "https://u", "source": "s", "found": "f"})
    assert "- Apply URL:" not in bare and "- Listed via:" not in bare
    ov = L.job_overview(bare)
    assert (ov["Date Posted"], ov["Location"], ov["Employment type"]) == (
        "Not available",
        "Not specified",
        "Not specified",
    )
    assert "No description available." in L.job_description(bare)
    assert (
        L.job_overview(
            C.job_md(
                {
                    "title": "t",
                    "company": "c",
                    "url": "https://u",
                    "source": "freehire",
                    "found": "f",
                    "listed_via": "greenhouse",
                }
            )
        )["Listed via"]
        == "greenhouse"
    )


def test_lemmas_use_the_accented_word():
    assert C.TitleMatcher(["Fachkraft Logistik"], ["de"]).matches("Fachkräfte Logistik (m/w/d)")
    assert C.TitleMatcher(["Infirmier"], ["fr"]).matches("Infirmières de nuit")


def test_gender_marks_in_french_and_dutch():
    assert C.twin_title("Développeur (H/F)") == C.twin_title("Développeur") == "developpeur"
    assert C.twin_title("Medewerker (m/v)") == "medewerker"
    assert C.twin_title("Medewerker m/v/x") == "medewerker"


def test_job_level_must_equal_the_seniority_word():
    f = C.Filters({"exclude_seniority_level": ["senior", "entry level"]}, C.Lemmas(["en"]))
    assert f.reason({"title": "Analyst", "job_level": "Mid-Senior level"}) is None
    assert f.reason({"title": "Analyst", "job_level": "Senior"}) == "level"
    assert f.reason({"title": "Analyst", "job_level": "Entry level"}) == "level"


def test_exact_index_entries_do_not_use_the_empty_location_wildcard():
    index = C.TwinIndex()
    index.add("Acme", "Analyst", "", exact=True)
    assert not index.find("Acme", "Analyst", "Paris")
    assert index.find("Acme", "Analyst", "")
    index.add("Beta", "Analyst", "")
    assert index.find("Beta", "Analyst", "Paris")


def test_canonical_linkedin():
    assert (
        C.canonical_linkedin("https://de.linkedin.com/jobs/view/data-analyst-at-acme-123?x=1")
        == "https://de.linkedin.com/jobs/view/123"
    )
    assert C.canonical_linkedin("https://www.linkedin.com/jobs/view/123") == "https://www.linkedin.com/jobs/view/123"
    assert C.canonical_linkedin("https://example.com/jobs/view/a-123") == "https://example.com/jobs/view/a-123"


def test_exclusions_match_whole_words_not_lemmas():
    f = C.Filters({"exclude_seniority_level": ["staff"]}, C.Lemmas(["en"]))
    assert f.reason({"title": "Staffing Analyst"}) is None
    assert f.reason({"title": "Staff Analyst"}) == "level"


@pytest.mark.parametrize(
    "title, description, why",
    [
        ("Data Analyst", "Great role. Contact our HR manager on Telegram @hr_jobs to start.", "off-platform contact"),
        ("Data Entry Clerk", "A one-time training fee of $50 is required.", "asks the applicant for money"),
        ("Remote Assistant", "You will deposit a check and forward the balance.", "check or crypto payment"),
        ("Sales Rep", "This is a commission-only role. Be your own boss!", "commission-only or MLM"),
        ("Sales Rep", "Earn up to $2,000 per week from home.", "commission-only or MLM"),
        ("Analyst", "To apply, send your CV to hiring.team@gmail.com", "apply through a personal email"),
        ("$$ EASY MONEY $$", "Real job.", "junk title"),
        ("Data Analyst 🚀🔥", "Real job.", "junk title"),
    ],
)
def test_junk_postings_are_flagged(title, description, why):
    assert C.junk_reason({"title": title, "description": description}) == why


@pytest.mark.parametrize(
    "description",
    [
        "",
        None,
        "Do the work.\nBring SQL.",
        "Build dashboards for our WhatsApp Business API team. Salary 60k plus commission. We pay for training and equipment.",
        "Send your application to jobs@acme.com. We run a background check.",
        "Day rate of £500 per day. Work from home two days a week.",
    ],
)
def test_real_postings_are_not_junk(description):
    assert C.junk_reason({"title": "Senior Data Analyst (m/w/d)", "description": description}) is None


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def test_a_long_non_ascii_title_fits_a_deep_base_path_in_utf16_units(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_WINDOWS", True)
    base = tmp_path / ("d" * (150 - len(str(tmp_path)) - 14)) / "Applications"  # 150 units deep, wherever tmp_path is
    assert len(str(base)) == 150
    title = "😀é" * 200  # the emoji is 2 UTF-16 units and 4 UTF-8 bytes
    name = C.folder_name("4399000001", "Acme", title, base)
    assert name.startswith("4399000001_Acme_")
    assert _units(str(base)) + 1 + _units(name) <= 247  # the folder
    assert _units(str(base)) + 1 + _units(name) + 1 + 58 <= 259  # the longest file inside
    folder = base / name
    folder.mkdir(parents=True)  # created and opened on every OS the tests run on
    (folder / "job.md").write_text("x", encoding="utf-8")
    assert (folder / "job.md").read_text(encoding="utf-8") == "x"


def test_the_windows_budget_is_measured_from_the_longest_sibling_status_folder(monkeypatch):
    monkeypatch.setattr(C, "_WINDOWS", True)
    base = Path("/" + "b" * 100) / "Applications"
    name = C.folder_name("1", "a" * 300, "", base)
    top = 1 + 100 + 1 + len(C._LONGEST_STATUS_FOLDER)  # the base's parent, the separator, Needs-Attention
    assert (
        top + 2 + len(name) + C._LONGEST_FILE_NAME == 259
    )  # the longest file inside, which is tighter than the folder


def test_the_path_budget_is_a_windows_limit_only(monkeypatch):
    monkeypatch.setattr(C, "_WINDOWS", False)
    base = Path("/" + "b" * 195)
    name = C.folder_name("1", "a" * 300, "", base)
    assert len(name.encode()) == 200


def test_a_name_ending_in_a_dot_or_space_after_shortening_loses_them(monkeypatch):
    monkeypatch.setattr(C, "_WINDOWS", True)
    assert C.safe_component("1_Acme_Inc. ") == "1_Acme_Inc"
    base = Path(
        "/" + "b" * 191
    )  # 193 units to the end of the longest status folder leave 6: the cut of "1_Inc._Unknown" is "1_Inc."
    assert C.folder_name("1", "Inc.", "", base) == "1_Inc"


@pytest.mark.parametrize(
    "name, expected",
    [
        ("CON", "CON_"),
        ("con", "con_"),
        ("NUL.txt", "NUL_.txt"),
        ("com1.tar.gz", "com1_.tar.gz"),
        ("COM²", "COM²_"),
        ("LPT0", "LPT0_"),
        ("CONIN$", "CONIN$_"),
        ("CONOUT$.log", "CONOUT$_.log"),
        ("CON.", "CON_"),
        ("CONSOLE", "CONSOLE"),
        ("4399_CON_x", "4399_CON_x"),
    ],
)
def test_reserved_device_names_get_an_underscore(name, expected):
    assert C.safe_component(name) == expected


def test_a_valid_folder_name_is_unchanged_under_a_normal_base(tmp_path):
    assert (
        C.folder_name("4399000001", "Lumenfield Logistics", "Operations Analyst", tmp_path / "Applications")
        == "4399000001_Lumenfield-Logistics_Operations-Analyst"
    )


def test_longest_file_name_matches_pj_name_limit():
    import pj

    assert C._LONGEST_FILE_NAME == pj.MAX_NAME + len(".pdf.tmp")


def test_longest_status_folder_matches_the_workspace_folders():
    import workspace as W

    names = [p.name for p in (W.APPLICATIONS, W.PENDING_REVIEW, W.NEEDS_ATTENTION, W.SUBMITTED)]
    assert C._LONGEST_STATUS_FOLDER == max(names, key=len)
