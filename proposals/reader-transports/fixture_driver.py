"""Offline fixture only: no network, subprocess or provider credentials."""

def exchange(payload):
    return {"echo": payload}
