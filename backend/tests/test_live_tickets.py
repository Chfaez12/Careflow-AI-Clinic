from types import SimpleNamespace

from app.services import live_access


def test_ticket_works_once():
    ticket = live_access.issue_ticket("access-token-1")
    assert live_access.redeem_ticket(ticket) == "access-token-1"
    assert live_access.redeem_ticket(ticket) is None


def test_unknown_empty_or_oversized_tickets_are_refused():
    assert live_access.redeem_ticket(None) is None
    assert live_access.redeem_ticket("") is None
    assert live_access.redeem_ticket("x" * 101) is None
    assert live_access.redeem_ticket("not-a-ticket") is None


def test_expired_ticket_is_refused(monkeypatch):
    ticket = live_access.issue_ticket("access-token-2")
    later = live_access.time.monotonic() + live_access.TICKET_TTL_SECONDS + 1
    monkeypatch.setattr(live_access.time, "monotonic", lambda: later)
    assert live_access.redeem_ticket(ticket) is None


def test_socket_prefers_cookie_then_ticket():
    ticket = live_access.issue_ticket("from-ticket")
    with_cookie = SimpleNamespace(cookies={"session": "from-cookie"}, query_params={"ticket": ticket})
    assert live_access.socket_access_token(with_cookie, "session") == "from-cookie"
    without_cookie = SimpleNamespace(cookies={}, query_params={"ticket": ticket})
    assert live_access.socket_access_token(without_cookie, "session") == "from-ticket"
    assert live_access.socket_access_token(without_cookie, "session") is None  # used up
