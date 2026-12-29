"""Exercise the close-up review independently of the local model kit."""

import pytest

from grip_review import GripReview


def test_a_larger_windup_collision_cannot_hide_a_smaller_closeup_collision():
    review = GripReview(199, 199, 33 / 60)
    review.record("other", 3, 8 / 60, 41, 37)
    review.record("other", 1, 27 / 60, 40, 39)
    assert review.full["other"] == [3, 8 / 60, 41, 37]
    assert review.focus["other"] == [1, 27 / 60, 40, 39]


def test_only_secondary_windup_contacts_leave_the_main_review():
    review = GripReview(199, 199, 33 / 60)
    for metric in ("self", "other", "gap", "clip", "separation", "jump"):
        review.record(metric, 1, 25.75 / 60, 41, 37)
    assert set(review.full) - set(review.focus) == {"self", "other"}
    review.record("self", 0.1, 30 / 60, 41, 0)
    assert review.focus["self"][0] == 0.1


@pytest.mark.parametrize(
    "action,cut,end", [(173, 173, 4), (199, 216, 18), (216, 216, 48), (199, 199, 24)]
)
def test_other_or_incomplete_camera_windows_keep_the_whole_action(action, cut, end):
    review = GripReview(action, cut, end / 60)
    review.record("other", 1, 0, 41, 37)
    assert review.focus == review.full and review.focus
