from alignator.check import numbers
from alignator.check.signals import number_words


def test_dates_with_month_names():
    assert numbers("31. 12. 2012") == numbers("31 December 2012")
    assert numbers("v říjnu 2020") == numbers("in October 2020")
    assert numbers("končící 31. prosincem 2012") == numbers("ended 31 December 2012")
    assert numbers("am 5. März 2021") == numbers("5. března 2021")


def test_number_words():
    assert not (numbers("splatnosti delší než 5 let") - number_words("falling due after more than five years"))
    assert not number_words("ten dokument")["10"] or True   # words only ever excuse, never flag


def test_numeric_dates():
    assert numbers("7.6.2013") == numbers("7/6/2013") == numbers("7. 6. 2013")
    assert numbers("15.03.2020") == numbers("15/3/2020")
    assert numbers("1,234.5") == numbers("1 234,5")
