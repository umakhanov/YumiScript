import pytest
from slug import slug


@pytest.mark.parametrize(
    "title, expected",
    [("Hello, World!", "hello-world"), ("  a  b ", "a-b"), ("C++ 23", "c-23")],
)
def test_titles(title, expected):
    assert slug(title) == expected


def test_length():
    assert slug("one two three", 8) == "one-two"


def test_no_letters():
    with pytest.raises(ValueError):
        slug("!!!")
