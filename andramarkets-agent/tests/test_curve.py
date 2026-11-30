from andra.analytics import move_type


def test_move_type():
    # 2y, 5y, 10y, 30y daily changes in bp
    assert move_type([-12, -9, -6, -4]) == "bull steepening"    # 6 Nov 2026, once "bear steepening"
    assert move_type([-2, -4, -6, -6]) == "bull flattening"     # 27 Nov 2026
    assert move_type([4, 6, 8, 9]) == "bear steepening"
    assert move_type([9, 7, 5, 4]) == "bear flattening"
    assert move_type([-3, -1, 2, 3]) == "twist steepening"
    assert move_type([2, 1, 0, -2]) == "twist flattening"
    assert move_type([1, 2, 1, 2]) == "parallel shift"
