from andra.analytics import move_type


def test_move_type():
    # All yields the same way and no more than 2bp apart: parallel.
    assert move_type([-7, -7, -7, -5]) == "parallel decline"     # 4 Dec 2026
    assert move_type([1, 2, 1, 2]) == "parallel rise"
    assert move_type([0, 0, 0, 0]) == "unchanged"
    # 3 Dec 2026: the belly rose 1bp, the ends held. It went out as a
    # parallel shift.
    assert move_type([0, 1, 1, 0]) == "belly higher, ends unchanged"
    assert move_type([-12, -9, -6, -4]) == \
        "broad decline, smaller at the long end (bull steepening)"   # 6 Nov 2026
    assert move_type([-2, -4, -6, -6]) == \
        "broad decline, larger at the long end (bull flattening)"    # 27 Nov 2026
    assert move_type([4, 6, 8, 9]) == "broad rise, larger at the long end (bear steepening)"
    assert move_type([9, 7, 5, 4]) == "broad rise, smaller at the long end (bear flattening)"
    assert move_type([-3, -1, 2, 3]) == "front end lower, long end higher (twist steepening)"
    assert move_type([2, 1, 0, -2]) == \
        "front end higher, long end lower, 10-year unchanged (twist flattening)"
    # One tenor held: not every yield moved, so not parallel.
    assert move_type([-5, -5, -5, 0]) == \
        "front end and belly lower, long end unchanged (bull steepening)"
    # 3bp apart is no longer parallel.
    assert move_type([-4, -7, -7, -6]) == "broad decline, larger at the long end (bull flattening)"
