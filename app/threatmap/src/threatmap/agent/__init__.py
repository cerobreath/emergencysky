from __future__ import annotations


def make_agent(store, api_key: str | None, http=None):
    from ..gazetteer import default_gazetteer
    from ..maprender_data import oblast_rings
    from ..taxonomy import default_taxonomy
    from .loop import Agent
    from .state import MapState

    gaz, tax = default_gazetteer(), default_taxonomy()
    nt = (store.q("SELECT MAX(id) m FROM tracks")[0]["m"] or 0) + 1
    ne = (store.q("SELECT MAX(id) m FROM explosions")[0]["m"] or 0) + 1
    rings = [[(lon, lat) for lon, lat in r] for r in oblast_rings()]
    return Agent(MapState(gaz, tax, nt, ne), store, api_key, gaz, tax, rings=rings, http=http)
