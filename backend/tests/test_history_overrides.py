"""Approval history: which past actions needed the maker-checker segregation override."""
from types import SimpleNamespace as H

from app.services.workflow import history_overrides

MAKER, CHECKER, APPROVER = 1, 2, 3


def h(action, by):
    return H(action=action, acted_by=by)


def test_normal_flow_has_no_overrides():
    rows = [h("SUBMIT", MAKER), h("START_REVIEW", CHECKER), h("VERIFY", CHECKER), h("APPROVE", APPROVER)]
    # current flow: VERIFY straight from SUBMITTED makes its actor the checker
    assert history_overrides(MAKER, [h("SUBMIT", MAKER), h("VERIFY", CHECKER), h("APPROVE", CHECKER)]) == [False, False, True]
    assert history_overrides(MAKER, rows) == [False, False, False, False]


def test_maker_reviewing_and_checker_approving_are_overrides():
    rows = [h("SUBMIT", MAKER), h("START_REVIEW", MAKER), h("VERIFY", MAKER), h("APPROVE", MAKER)]
    assert history_overrides(MAKER, rows) == [False, True, True, True]
    rows = [h("SUBMIT", MAKER), h("START_REVIEW", CHECKER), h("VERIFY", CHECKER), h("APPROVE", CHECKER)]
    assert history_overrides(MAKER, rows) == [False, False, False, True]


def test_checker_is_tracked_per_submission():
    # CHECKER reviewed the first submission; after a return and resubmission, APPROVER reviews, so CHECKER may approve.
    rows = [h("SUBMIT", MAKER), h("START_REVIEW", CHECKER), h("RETURN", CHECKER), h("SUBMIT", MAKER),
            h("START_REVIEW", APPROVER), h("VERIFY", APPROVER), h("APPROVE", CHECKER)]
    assert history_overrides(MAKER, rows)[-1] is False


def test_someone_else_submitting_is_an_override():
    assert history_overrides(MAKER, [h("SUBMIT", CHECKER)]) == [True]
