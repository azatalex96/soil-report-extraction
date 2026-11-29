from soilx.numbers import parse_value, parse_range


def test_comma_decimal():
    assert parse_value("8,24", ",").number == 8.24


def test_dot_decimal():
    assert parse_value("7.0", ".").number == 7.0


def test_thousands_us():
    assert parse_value("1,320", ".").number == 1320


def test_thousands_eu_ambig():
    assert parse_value("1,320", ",").number == 1.32


def test_censored_lt():
    v = parse_value("< 140", ",")
    assert (v.number, v.qualifier) == (140, "<")


def test_indicative_flag():
    v = parse_value("131210 ind)", ",")
    assert v.number == 131210 and v.indicative


def test_garbage_not_ok():
    assert not parse_value("n.d.", ",").ok


def test_plain_value_ok_and_equal_qualifier():
    v = parse_value("440", ",")
    assert v.ok and v.qualifier == "=" and not v.indicative


def test_range_dash():
    assert parse_range("1200 - 1800", ",") == (1200, 1800)


def test_range_gt():
    assert parse_range("> 6,4", ",") == (6.4, None)


def test_range_lt():
    assert parse_range("< 1,0", ",") == (None, 1.0)


def test_range_none():
    assert parse_range(None, ",") == (None, None)


def test_unambiguous_comma_decimal_despite_dot_hint():
    # "8,24" cannot be a thousands separator (group of 2 digits), so it is a decimal
    assert parse_value("8,24", ".").number == 8.24
