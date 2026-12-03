"""The snapshot module (scripts/snapshot.py): the enclosure readers on a loaded page, the duplicate-ref policies, save_page."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import aa_lib as L
import snapshot as S


class TestDuplicateRefPolicies(unittest.TestCase):
    """A partial read appends to the page, so one ref can stand in it twice. Each reader keeps its own copy."""

    # ref_1 stands twice: first inside group "First", empty; then inside region "Other", with two names below it
    TWICE = (
        'group "First" [ref_9]\n link [ref_1]\n'
        'region "Other" [ref_8]\n link [ref_1]\n  generic "Alex" [ref_2]\n  generic "alex@x.com" [ref_3]\n'
    )

    def test_subtree_names_takes_the_richest_copy(self):
        self.assertEqual(S.Snapshot(self.TWICE).subtree_names("ref_1"), ["Alex", "alex@x.com"])

    def test_ancestor_names_takes_the_first_copy(self):
        self.assertEqual(S.Snapshot(self.TWICE).ancestor_names("ref_1"), "First")

    def test_context_names_takes_the_first_copy(self):
        self.assertEqual(S.Snapshot(self.TWICE).context_names("ref_1", span=0), "First")

    def test_field_beside_takes_the_first_copy(self):
        page = 'group "A" [ref_5]\n textbox "Company" [ref_6]\n button "Delete" [ref_7]\nbutton "Delete" [ref_7]\n'
        self.assertEqual(S.Snapshot(page).field_beside("ref_7"), "Company")

    def test_consent_offers_nothing_else_takes_the_first_copy(self):
        page = (
            'dialog "Cookies" [ref_40]\n button "OK" [ref_41]\n'
            'dialog "Cookies" [ref_44]\n button "OK" [ref_41]\n button "Reject all" [ref_42]\n'
        )
        self.assertTrue(S.Snapshot(page).consent_offers_nothing_else("ref_41"))

    FLAT_LAST = (
        'listbox "Cities" [ref_10]\n option "Paris" [ref_11]\n  button "Paris" [ref_12]\n   generic "Paris" [ref_13]\n'
    )

    def test_listbox_suggestion_takes_the_last_copy(self):
        self.assertTrue(S.Snapshot(self.FLAT_LAST).listbox_suggestion("ref_12", "Paris"))
        # a newer copy of the same ref that is flat refuses, though the first copy would pass
        self.assertFalse(S.Snapshot(self.FLAT_LAST + 'button "Paris" [ref_12]\n').listbox_suggestion("ref_12", "Paris"))


class TestReaders(unittest.TestCase):
    def test_field_beside(self):
        page = 'group "Experience" [ref_20]\n textbox "Company" [ref_21]\n button "Delete" [ref_22]\n'
        self.assertEqual(S.Snapshot(page).field_beside("ref_22"), "Company")
        self.assertIsNone(S.Snapshot('button "Delete" [ref_30]\n').field_beside("ref_30"))  # no structure, no neighbour
        self.assertIsNone(S.Snapshot(page).field_beside("ref_999"))

    def test_consent_offers_nothing_else(self):
        lone = 'dialog "Cookies" [ref_40]\n paragraph "We use cookies"\n button "OK" [ref_41]\n'
        self.assertTrue(S.Snapshot(lone).consent_offers_nothing_else("ref_41"))
        self.assertFalse(S.Snapshot(lone + ' button "Reject all" [ref_42]\n').consent_offers_nothing_else("ref_41"))
        self.assertFalse(
            S.Snapshot('group "Form" [ref_1]\n button "OK" [ref_2]\n').consent_offers_nothing_else("ref_2")
        )
        self.assertFalse(S.Snapshot(lone).consent_offers_nothing_else("ref_999"))

    def test_listbox_suggestion(self):
        page = 'listbox "Cities" [ref_10]\n option "Paris" [ref_11]\n  button "Paris" [ref_12]\n   generic "Paris" [ref_13]\n'
        snap = S.Snapshot(page)
        self.assertTrue(snap.listbox_suggestion("ref_12", "Paris"))
        self.assertFalse(snap.listbox_suggestion("ref_12", "Lyon"))  # another name
        self.assertFalse(snap.listbox_suggestion("ref_999", "Paris"))
        self.assertFalse(S.Snapshot('button "Paris" [ref_12]\n').listbox_suggestion("ref_12", "Paris"))  # flat

    def test_ancestor_names_and_consent_control(self):
        snap = S.Snapshot('dialog "Cookie settings" [ref_1]\n group "Choices" [ref_2]\n  button "Save" [ref_3]\n')
        self.assertEqual(snap.ancestor_names("ref_3"), "Cookie settings Choices")
        self.assertEqual(snap.ancestor_names("ref_3", " | "), "Cookie settings | Choices")
        self.assertTrue(snap.consent_control("ref_3", "Save"))
        self.assertFalse(S.Snapshot('group "Form" [ref_1]\n button "Save" [ref_2]\n').consent_control("ref_2", "Save"))

    def test_final_controls_from_refs_alone_when_the_text_is_empty(self):
        # refs present, no text file: the enclosure rules are skipped and a named final button still counts
        refs = {
            "ref_1": {
                "role": "button",
                "name": "Submit application",
                "attrs": {},
                "line": 'button "Submit application"',
            }
        }
        self.assertEqual([n for n, _ in S.final_items(S.Snapshot("", refs), False)], ["Submit application"])
        # a nameless button has no child lines to read, so with no text it takes `inside` kept from an "all" read
        nameless = {
            "ref_2": {"role": "button", "name": "", "attrs": {}, "line": "button", "inside": "Submit application"}
        }
        self.assertEqual([n for n, _ in S.final_items(S.Snapshot("", nameless), False)], ["Submit application"])

    def test_subtree_names_of_a_missing_ref_is_empty(self):
        self.assertEqual(S.Snapshot('button "Go" [ref_1]\n').subtree_names("ref_2"), [])

    def test_the_two_indent_rules_are_kept(self):
        # ancestor_names counts any whitespace as indent; field_beside counts spaces only
        tabbed = 'dialog "Cookie" [ref_60]\n\tbutton "Go" [ref_61]\n'
        self.assertEqual(S.Snapshot(tabbed).ancestor_names("ref_61"), "Cookie")
        rows = [
            'group "G" [ref_70]',
            'textbox "A" [ref_71]',
            'generic "x" [ref_73]',
            'generic "y" [ref_74]',
            'generic "z" [ref_75]',
            'button "Del" [ref_72]',
        ]
        self.assertEqual(S.Snapshot("\n".join(rows[:1] + [" " + r for r in rows[1:]])).field_beside("ref_72"), "A")
        self.assertIsNone(S.Snapshot("\n".join(rows[:1] + ["\t" + r for r in rows[1:]])).field_beside("ref_72"))


class TestSavePage(unittest.TestCase):
    def run_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run_dir = Path(tmp.name)
        L.snap_dir(run_dir).mkdir(parents=True, exist_ok=True)
        return run_dir

    def test_a_partial_read_is_appended_after_the_whole_page(self):
        run_dir = self.run_dir()
        self.assertTrue(S.save_page(run_dir, 7, 'button "Go" [ref_1]\n', partial=False))
        self.assertTrue(S.save_page(run_dir, 7, 'link "More" [ref_2]\n', partial=True))
        text = S.snapshot_text(run_dir, 7)
        self.assertEqual(text, 'button "Go" [ref_1]\n\nlink "More" [ref_2]\n')
        self.assertEqual(set(S.snapshot_refs(run_dir, 7)), {"ref_1", "ref_2"})  # merged, not replaced

    def test_a_full_read_replaces_the_page(self):
        run_dir = self.run_dir()
        S.save_page(run_dir, 7, 'button "Go" [ref_1]\n', partial=False)
        S.save_page(run_dir, 7, 'link "More" [ref_2]\n', partial=False)
        self.assertEqual(S.snapshot_text(run_dir, 7), 'link "More" [ref_2]\n')
        self.assertEqual(set(S.snapshot_refs(run_dir, 7)), {"ref_2"})

    def test_an_error_text_saves_nothing(self):
        run_dir = self.run_dir()
        self.assertFalse(S.save_page(run_dir, 7, "Error: no tab", partial=False))
        self.assertEqual(S.snapshot_text(run_dir, 7), "")

    NAMED = 'button [ref_7]\n generic "Submit application" [ref_8]\n'

    def tab_context(self, url):
        return f'Tab Context:\n- Executed on tabId: 7\n• tabId 7: "T" ("{url}")\n'

    def test_inside_is_carried_within_one_page_only(self):
        run_dir = self.run_dir()
        here = "https://jobs.example.com/a"
        S.save_page(run_dir, 7, self.NAMED + self.tab_context(here), partial=False)
        self.assertEqual(S.snapshot_refs(run_dir, 7)["ref_7"]["inside"], "Submit application")
        # an interactive read of the same page has nothing inside the button: the names are carried over
        S.save_page(run_dir, 7, "button [ref_7]\n" + self.tab_context(here), partial=False)
        carried = S.snapshot_refs(run_dir, 7)["ref_7"]
        self.assertEqual((carried["inside"], carried["inside_url"]), ("Submit application", here))
        # the same ref on another page is another control
        S.save_page(run_dir, 7, "button [ref_7]\n" + self.tab_context("https://jobs.example.com/b"), partial=False)
        self.assertNotIn("inside", S.snapshot_refs(run_dir, 7)["ref_7"])

    def test_refs_file_is_plain_json(self):
        run_dir = self.run_dir()
        S.save_page(run_dir, 7, 'button "Go" [ref_1]\n', partial=False)
        data = json.loads(L.refs_path(run_dir, 7).read_text(encoding="utf-8"))
        self.assertEqual(data["ref_1"]["name"], "Go")


if __name__ == "__main__":
    unittest.main()
