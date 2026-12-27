"""The windows, without showing them."""

import pytest
from aqt.qt import QApplication
from knightly_review import ui


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def test_the_accounts_go_in_and_out_of_the_table():
    given = [{"source": "chesscom", "name": "me"}, {"source": "pgn", "name": "Me, Myself"}]
    table = ui.AccountsTable(given)
    assert table.accounts() == given
    table.add_if_missing("chesscom", "ME")
    table.add_if_missing("lichess", "me")
    assert table.accounts() == [*given, {"source": "lichess", "name": "me"}]


def test_a_new_user_has_an_empty_row_of_each_site():
    table = ui.AccountsTable([])
    assert table.accounts() == []
    table.add_if_missing("chesscom", "me")
    assert table.table.rowCount() == 2
    assert table.accounts() == [{"source": "chesscom", "name": "me"}]
