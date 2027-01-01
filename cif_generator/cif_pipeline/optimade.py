"""Bounded OPTIMADE v1 structure retrieval from explicitly configured providers."""
import os
import time
import re
from urllib.parse import urljoin, urlsplit
import requests
import numpy as np
from pymatgen.core import Composition, Element, Lattice, Structure
from .models import SearchMatch

DEFAULT_PROVIDERS = ("https://www.crystallography.net/cod/optimade/v1",
                     "https://optimade.materialsproject.org/v1")


def providers():
    if os.getenv("OPTIMADE_ENABLED", "1").lower() in ("0", "false", "off"):
        return ()
    raw = os.getenv("OPTIMADE_BASE_URLS")
    return tuple(x.strip().rstrip("/") for x in raw.split(",") if x.strip()) if raw else DEFAULT_PROVIDERS


# Registry discovery is opt-in. Restrict destinations to reviewed provider hosts.
_REGISTRY_HOSTS = {"aflow": {"aflow.org"}, "alexandria": {"alexandria.icams.rub.de"}}
_DISCOVERY_CACHE = {}


def discover_providers(session=None):
    ids = tuple(x.strip().lower() for x in os.getenv("OPTIMADE_DISCOVER_IDS", "").split(",") if x.strip())
    if not ids or not providers():
        return (), []
    cached = _DISCOVERY_CACHE.get(ids)
    if cached and time.monotonic() - cached[0] < 3600:
        return cached[1], cached[2]
    client = session or requests
    urls, outcomes = [], []
    for provider in dict.fromkeys(ids):
        if provider not in _REGISTRY_HOSTS:
            outcomes.append({"provider": provider, "status": "ACCESS_RESTRICTED"})
            continue
        try:
            response = client.get("https://providers.optimade.org/index-metadbs/" + provider + "/v1/links",
                                  timeout=(5, 10), allow_redirects=False)
            response.raise_for_status()
            for entry in response.json().get("data", []):
                a = entry.get("attributes") or {}
                if a.get("link_type") != "child" or not a.get("base_url"):
                    continue
                base = a["base_url"].rstrip("/")
                parts = urlsplit(base)
                if parts.scheme != "https" or parts.hostname not in _REGISTRY_HOSTS[provider] or parts.username or parts.password:
                    continue
                urls.append(base if base.endswith("/v1") else base + "/v1")
            outcomes.append({"provider": "registry:" + provider, "status": "FOUND"})
        except (requests.RequestException, ValueError, TypeError):
            outcomes.append({"provider": "registry:" + provider, "status": "UNAVAILABLE"})
    urls = tuple(dict.fromkeys(urls))
    _DISCOVERY_CACHE[ids] = (time.monotonic(), urls, outcomes)
    return urls, outcomes


def structure_from_entry(entry):
    a = entry["attributes"]
    lattice = a["lattice_vectors"]
    if a.get("dimension_types") and list(a["dimension_types"]) != [1, 1, 1]:
        raise ValueError("only three-dimensional periodic cells are supported")
    positions = a["cartesian_site_positions"]
    names = a["species_at_sites"]
    if len(names) != len(positions) or not names or len(names) > 1000:
        raise ValueError("invalid or oversized site list")
    species = {s["name"]: s for s in a.get("species", [])}
    sites = []
    for name in names:
        item = species.get(name)
        if item is None:
            if not Element.is_valid_symbol(name):
                raise ValueError("missing species definition")
            sites.append(name)
            continue
        symbols, fractions = item["chemical_symbols"], item["concentration"]
        if len(symbols) != len(fractions) or not symbols:
            raise ValueError("invalid species concentrations")
        occ = {}
        for symbol, fraction in zip(symbols, fractions):
            fraction = float(fraction)
            if not np.isfinite(fraction) or fraction < 0:
                raise ValueError("invalid concentration")
            if symbol == "vacancy":
                continue
            if not Element.is_valid_symbol(symbol):
                raise ValueError("unsupported species")
            if fraction:
                occ[symbol] = occ.get(symbol, 0) + fraction
        if not occ or sum(occ.values()) > 1 + 1e-6:
            raise ValueError("invalid occupancy")
        sites.append(occ)
    if not np.isfinite(np.asarray(lattice, dtype=float)).all() or not np.isfinite(np.asarray(positions, dtype=float)).all():
        raise ValueError("non-finite geometry")
    result = Structure(Lattice(lattice), sites, positions, coords_are_cartesian=True)
    if result.volume <= 0:
        raise ValueError("invalid cell")
    return result


def search_provider(base, formula, max_pages=2, limit=30, session=None):
    """Return records and outcome. Follow only same-origin pagination links."""
    target = Composition(formula).element_composition
    elements = sorted(e.symbol for e in target.elements)
    if not elements or not all(re.fullmatch(r"[A-Z][a-z]?", e) for e in elements):
        raise ValueError("invalid formula")
    parsed = urlsplit(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("provider must be a configured HTTPS URL")
    client = session or requests
    url = base.rstrip("/") + "/structures"
    broad_filter = 'elements HAS ALL ' + ",".join('"' + e + '"' for e in elements) + " AND nelements=" + str(len(elements))
    # OPTIMADE reduced formulas use alphabetical element order and omit counts of one.
    integer_formula, _ = target.get_integer_formula_and_factor(max_denominator=100)
    amounts = Composition(integer_formula).get_el_amt_dict()
    reduced = "".join(symbol + (str(int(n)) if n != 1 else "") for symbol, n in sorted(amounts.items()))
    exact_filter = 'chemical_formula_reduced = "' + reduced + '"' if sum(amounts.values()) <= 1000 else broad_filter
    params = {"filter": exact_filter, "page_limit": min(limit, 100),
              "response_fields": "lattice_vectors,cartesian_site_positions,species_at_sites,species,dimension_types"}
    records, rejected, pages = [], 0, 0
    status = "NO_MATCH"
    try:
        for _ in range(max_pages):
            response = client.get(url, params=params, timeout=(5, 15), allow_redirects=False)
            if response.status_code in (400, 422) and params and params.get("filter") == exact_filter and exact_filter != broad_filter:
                params = {**params, "filter": broad_filter}
                response = client.get(url, params=params, timeout=(5, 15), allow_redirects=False)
            if response.status_code in (401, 403):
                status = "ACCESS_RESTRICTED"
                break
            if response.status_code != 200:
                status = "UNAVAILABLE"
                break
            payload = response.json()
            if payload.get("errors"):
                status = "UNAVAILABLE"
                break
            pages += 1
            for entry in (payload.get("data") or [])[:limit]:
                try:
                    structure = structure_from_entry(entry)
                    if not structure.composition.element_composition.fractional_composition.almost_equals(
                            target.fractional_composition, rtol=0, atol=1e-5):
                        rejected += 1
                        continue
                    records.append(SearchMatch(source="OPTIMADE:" + parsed.hostname,
                        record_id=str(entry["id"]), structure=structure,
                        formula=structure.composition.reduced_formula,
                        source_url=base.rstrip("/") + "/structures/" + str(entry["id"]),
                        extra={"provider": base, "origin": "unknown"}))
                except (KeyError, ValueError, TypeError, ArithmeticError):
                    rejected += 1
            link = (payload.get("links") or {}).get("next")
            if isinstance(link, dict):
                link = link.get("href")
            if not link:
                break
            next_url = urljoin(url, link)
            dest = urlsplit(next_url)
            if (dest.scheme, dest.netloc) != (parsed.scheme, parsed.netloc):
                status = "UNAVAILABLE"
                break
            url, params = next_url, None
        if records:
            status = "FOUND"
    except (requests.RequestException, ValueError, TypeError) as exc:
        status = "FOUND" if records else "UNAVAILABLE"
        return records, dict(provider=base, status=status, count=len(records), pages=pages,
                             rejected=rejected, error=type(exc).__name__, complete=False)
    return records, dict(provider=base, status=status, count=len(records), pages=pages,
                         rejected=rejected, complete=not bool(link) if pages else False)
