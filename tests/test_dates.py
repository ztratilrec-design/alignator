from alignator.check import numbers


def test_dates_with_month_names():
    assert numbers("31. 12. 2012") == numbers("31 December 2012")
    assert numbers("v říjnu 2020") == numbers("in October 2020")
    assert numbers("končící 31. prosincem 2012") == numbers("ended 31 December 2012")
    assert numbers("am 5. März 2021") == numbers("5. března 2021")
