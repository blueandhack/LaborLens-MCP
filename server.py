import math
import os
import re
from contextlib import asynccontextmanager
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

load_dotenv()

BASE_URL = os.getenv("LABORLENS_URL", "https://laborlens.fyi").rstrip("/")

Program = Literal["pwd", "perm", "h1b"]
CaseSort = Literal["event_desc", "event_asc", "received_desc", "received_asc"]
H1bSort = Literal[
    "event_desc", "event_asc", "received_desc", "received_asc", "certification_desc", "certification_asc"
]
DirectorySort = Literal["h1b_desc", "perm_desc", "pwd_desc", "name_asc", "name_desc"]

# Search path per program; PWD is the API's default program.
SEARCH_PATHS: dict[str, str] = {"pwd": "/api/search", "perm": "/api/search/perm", "h1b": "/api/search/h1b"}
# Query parameter holding each program's decision/determination year.
YEAR_PARAMS: dict[str, str] = {"pwd": "determinationYear", "perm": "decisionYear", "h1b": "decisionYear"}

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)

_http: httpx.AsyncClient | None = None


def _client() -> httpx.AsyncClient:
    assert _http is not None, "HTTP client not initialized"
    return _http


@asynccontextmanager
async def lifespan(server):
    global _http
    _http = httpx.AsyncClient(base_url=BASE_URL, timeout=30.0)
    yield
    await _http.aclose()


mcp = MCPServer(
    "LaborLens",
    instructions=(
        "Search U.S. Department of Labor disclosure data on laborlens.fyi: prevailing wage determinations (PWD), "
        "PERM labor certifications, and H-1B Labor Condition Applications (LCA); OFLC prevailing wage levels; "
        "USCIS H-1B petition approvals, I-140 statistics and H-1B lottery results. To research an employer, "
        "call search_employers first, then pass its groupId as employer_group to the case search tools so every "
        "reported spelling and former name of that employer is included, or open its profile with get_employer_profile. "
        "For wage levels, find the SOC code with search_occupations or suggest_occupations_for_job_title and the "
        "place with search_wage_places."
    ),
    lifespan=lifespan,
)


async def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """GET a LaborLens API path, returning the API's own error message on 4xx/5xx."""
    r = await _client().get(path, params=params)
    if r.is_error:
        try:
            message = r.json().get("error")
        except ValueError:
            message = None
        return {"error": message or f"LaborLens returned HTTP {r.status_code}", "status": r.status_code}
    return r.json()


def _search_params(
    program: str,
    *,
    company: str,
    employer: str,
    employer_group: str,
    location: str,
    worksite: str,
    worksite_state: str,
    case_number: str,
    job_title: str,
    year: int | None,
    received_year: int | None,
    sort: str,
    page: int,
    limit: int,
    exact_total: bool,
) -> dict[str, Any]:
    params: dict[str, Any] = {"page": max(page, 1), "limit": max(1, min(limit, 100)), "sort": sort}
    for key, value in {
        "company": company,
        "employer": employer,
        "employerGroup": employer_group,
        "location": location,
        "worksite": worksite,
        "worksiteState": worksite_state,
        "caseNumber": case_number,
        "jobTitle": job_title,
    }.items():
        if value:
            params[key] = value
    if year is not None:
        params[YEAR_PARAMS[program]] = year
    if received_year is not None:
        params["receivedYear"] = received_year
    # Deferred counting returns results immediately with hasNextPage instead of
    # waiting for an exact total, which is slow (and can be refused) for broad searches.
    if not exact_total:
        params["count"] = "deferred"
    return params


SEARCH_ARGS_DOC = """
    Filters (all optional, combined with AND):
      company: employer name prefix, punctuation/case-insensitive (e.g. "google").
      employer: one exact reported employer name, as it appears in results.
      employer_group: employer identity id (groupId from search_employers) — matches every reported
        spelling and former name of that employer. Preferred for employer research.
      location: employer's city prefix or state (code or name).
      worksite: worksite city prefix or state; with worksite_state, a worksite city prefix only.
      worksite_state: exact worksite state, postal code or name (e.g. "CA", "Texas").
      case_number: case number prefix.
      job_title: job title prefix.
      received_year: year the application was received.
    sort: "event_desc" (newest decision first, default), "event_asc", "received_desc", "received_asc".
    page / limit: 1-based page; limit is capped at 100.
    exact_total: compute totalCount/totalPages (slower for broad searches). By default the response
      returns hasNextPage and totalCount may be null.
    Each case includes EMPLOYER_PROFILE_SLUG for get_employer_profile; pass _id to get_case for all fields.
"""


PWD_CASES_DOC = (
    "Search DOL Prevailing Wage Determination (PWD) cases. Returns wage rate, OES wage level, SOC code, "
    "worksite and dates. determination_year filters by determination date.\n" + SEARCH_ARGS_DOC
)


@mcp.tool(description=PWD_CASES_DOC, annotations=READ_ONLY)
async def search_pwd_cases(
    company: str = "",
    employer: str = "",
    employer_group: str = "",
    location: str = "",
    worksite: str = "",
    worksite_state: str = "",
    case_number: str = "",
    job_title: str = "",
    determination_year: int | None = None,
    received_year: int | None = None,
    sort: CaseSort = "event_desc",
    page: int = 1,
    limit: int = 20,
    exact_total: bool = False,
) -> dict[str, Any]:
    params = _search_params(
        "pwd", company=company, employer=employer, employer_group=employer_group, location=location,
        worksite=worksite, worksite_state=worksite_state, case_number=case_number, job_title=job_title,
        year=determination_year, received_year=received_year, sort=sort, page=page, limit=limit,
        exact_total=exact_total,
    )
    return await _get(SEARCH_PATHS["pwd"], params)



PERM_CASES_DOC = (
    "Search DOL PERM labor certification cases. Returns offered wage range, SOC code, worksite, and the "
    "linked PWD case's determination/expiration dates. decision_year filters by decision date.\n" + SEARCH_ARGS_DOC
)


@mcp.tool(description=PERM_CASES_DOC, annotations=READ_ONLY)
async def search_perm_cases(
    company: str = "",
    employer: str = "",
    employer_group: str = "",
    location: str = "",
    worksite: str = "",
    worksite_state: str = "",
    case_number: str = "",
    job_title: str = "",
    decision_year: int | None = None,
    received_year: int | None = None,
    sort: CaseSort = "event_desc",
    page: int = 1,
    limit: int = 20,
    exact_total: bool = False,
) -> dict[str, Any]:
    params = _search_params(
        "perm", company=company, employer=employer, employer_group=employer_group, location=location,
        worksite=worksite, worksite_state=worksite_state, case_number=case_number, job_title=job_title,
        year=decision_year, received_year=received_year, sort=sort, page=page, limit=limit,
        exact_total=exact_total,
    )
    return await _get(SEARCH_PATHS["perm"], params)



H1B_CASES_DOC = (
    "Search DOL H-1B / H-1B1 / E-3 Labor Condition Application (LCA) cases. Returns wage offered, SOC code, "
    "worksite, worker positions, and employment begin/end dates. decision_year filters by the LCA's last "
    "action date. Extra sorts: \"certification_desc\" / \"certification_asc\" order by original certification "
    "date (distinct from a later withdrawal).\n" + SEARCH_ARGS_DOC
)


@mcp.tool(description=H1B_CASES_DOC, annotations=READ_ONLY)
async def search_h1b_cases(
    company: str = "",
    employer: str = "",
    employer_group: str = "",
    location: str = "",
    worksite: str = "",
    worksite_state: str = "",
    case_number: str = "",
    job_title: str = "",
    decision_year: int | None = None,
    received_year: int | None = None,
    sort: H1bSort = "event_desc",
    page: int = 1,
    limit: int = 20,
    exact_total: bool = False,
) -> dict[str, Any]:
    params = _search_params(
        "h1b", company=company, employer=employer, employer_group=employer_group, location=location,
        worksite=worksite, worksite_state=worksite_state, case_number=case_number, job_title=job_title,
        year=decision_year, received_year=received_year, sort=sort, page=page, limit=limit,
        exact_total=exact_total,
    )
    return await _get(SEARCH_PATHS["h1b"], params)



@mcp.tool(annotations=READ_ONLY)
async def get_case(case_id: str) -> dict[str, Any]:
    """Get every disclosed field for a PWD, PERM, or H-1B case by its _id from search results.

    The response's _PROGRAM says which program the case belongs to.
    """
    return await _get(f"/api/cases/{case_id}")


@mcp.tool(annotations=READ_ONLY)
async def get_search_insights(
    program: Program,
    company: str = "",
    employer: str = "",
    employer_group: str = "",
    location: str = "",
    worksite: str = "",
    worksite_state: str = "",
    case_number: str = "",
    job_title: str = "",
    year: int | None = None,
    received_year: int | None = None,
) -> dict[str, Any]:
    """Summarize all cases matching a search: total count, cases per year, and case outcomes (statuses).

    Takes the same filters as the search tools (year is the determination year for PWD and the decision
    year for PERM/H-1B). Broad searches may be refused as too slow; narrow them with an employer or year.
    """
    params = _search_params(
        program, company=company, employer=employer, employer_group=employer_group, location=location,
        worksite=worksite, worksite_state=worksite_state, case_number=case_number, job_title=job_title,
        year=year, received_year=received_year, sort="event_desc", page=1, limit=20, exact_total=True,
    )
    for key in ("page", "limit", "sort"):
        params.pop(key)
    return await _get(SEARCH_PATHS[program] + "/insights", params)


@mcp.tool(annotations=READ_ONLY)
async def get_available_years(program: Program) -> dict[str, Any]:
    """Return the years with data for a program: "pwd", "perm", or "h1b"."""
    years = await _get(SEARCH_PATHS[program] + "/years")
    return years if isinstance(years, dict) else {"program": program, "years": years}


@mcp.tool(annotations=READ_ONLY)
async def search_employers(query: str) -> dict[str, Any]:
    """Find employers by name (at least 2 characters), ranked by filing volume — up to 8 matches.

    Each employer is an identity that combines its reported spellings (and reviewed former names).
    Returns its groupId (use as employer_group in case searches), slug (for get_employer_profile),
    headquarters location, and filing counts per program.
    """
    return await _get("/api/employers", {"q": query})


@mcp.tool(annotations=READ_ONLY)
async def list_employers(query: str = "", sort: DirectorySort = "h1b_desc", page: int = 1) -> dict[str, Any]:
    """Browse the employer directory, 24 employers per page.

    sort: "h1b_desc" / "perm_desc" / "pwd_desc" (most filings in that program first), "name_asc", "name_desc".
    query optionally restricts to employer names starting with that text. Use hasNextPage to paginate.
    """
    return await _get("/api/employers", {"directory": "1", "q": query, "sort": sort, "page": max(page, 1)})


@mcp.tool(annotations=READ_ONLY)
async def get_employer_profile(slug: str, max_places: int = 15) -> dict[str, Any]:
    """Get an employer's profile by slug (e.g. "google-llc--09621dc6378334b0dd9f4428").

    For each program it filed in (pwd, perm, h1b), summaries include: totalCount, filings per year
    (timeline), statuses, top job titles, employer and worksite locations, wage ranges by pay unit,
    recent cases, and places (states and metro areas with filing counts and median wages, limited to
    the top max_places of each). Also lists the reported names combined into this employer and why.
    If ready is false, the summary is still being computed — retry shortly.
    """
    profile = await _get(f"/api/employers/{slug}")
    if not isinstance(profile, dict) or "error" in profile:
        return profile
    for summary in profile.get("summaries", {}).values():
        # Source-file URLs are bulky and not useful for answering questions.
        summary.pop("sources", None)
        places = summary.get("places")
        if isinstance(places, dict):
            places["states"] = places.get("states", [])[:max_places]
            places["metros"] = [
                {k: v for k, v in metro.items() if k not in ("x", "y")}
                for metro in places.get("metros", [])[:max_places]
            ]
    return profile


@mcp.tool(annotations=READ_ONLY)
async def get_map_options(program: Program = "h1b") -> dict[str, Any]:
    """List the years and occupations (SOC codes with titles and counts) available for get_wage_map."""
    return await _get("/api/map/options", {"program": program})


@mcp.tool(annotations=READ_ONLY)
async def get_wage_map(
    program: Program = "h1b",
    year: int | None = None,
    occupation: str = "",
    max_metros: int = 25,
) -> dict[str, Any]:
    """Geographic breakdown of filings by state and metro area: counts, median annual wage, share of senior
    (level III/IV) wages, and filings per capita.

    year: a fiscal year, or omit for all years. occupation: a 6-digit SOC code like "15-1252"
    (see get_map_options), or omit for all occupations. Metros are sorted by filing count and limited
    to max_metros; all states are returned.
    """
    params: dict[str, Any] = {"program": program, "year": year if year is not None else "all"}
    if occupation:
        params["occupation"] = occupation
    result = await _get("/api/map", params)
    if not isinstance(result, dict) or "error" in result:
        return result
    metros = sorted(result.get("metros", []), key=lambda m: m.get("count", 0), reverse=True)
    result["metros"] = [{k: v for k, v in m.items() if k not in ("x", "y")} for m in metros[:max_metros]]
    return result


@mcp.tool(annotations=READ_ONLY)
async def get_local_wage_map(
    state: str,
    program: Program = "h1b",
    year: int | None = None,
    occupation: str = "",
    max_counties: int = 25,
    max_cities: int = 25,
) -> dict[str, Any]:
    """Drill into one state: filings, median annual wage and senior (level III/IV) share by county and by
    city, with each city's busiest ZIP codes.

    state: two-letter postal code (e.g. "WA"). year / occupation as in get_wage_map. Counties and cities
    are sorted by filing count and limited to max_counties / max_cities.
    """
    params: dict[str, Any] = {"state": state.strip().upper(), "program": program, "year": year if year is not None else "all"}
    if occupation:
        params["occupation"] = occupation
    result = await _get("/api/map/local", params)
    if not isinstance(result, dict) or "error" in result:
        return result
    drop = ("x", "y")
    counties = sorted(result.get("counties", []), key=lambda c: c.get("count", 0), reverse=True)
    result["counties"] = [{k: v for k, v in c.items() if k not in drop} for c in counties[:max_counties]]
    cities = sorted(result.get("cities", []), key=lambda c: c.get("count", 0), reverse=True)
    result["cities"] = [
        {**{k: v for k, v in c.items() if k not in (*drop, "zips")},
         "zips": [{"zip": z["zip"], "count": z["count"]} for z in c.get("zips", [])[:5]]}
        for c in cities[:max_cities]
    ]
    return result


# ── USCIS H-1B approvals (H-1B Employer Data Hub) ────────────────────────────

UscisSort = Literal["approvals", "initial", "denials", "denialRate", "name"]


def _fy_range(fiscal_year: int | None, from_year: int | None, to_year: int | None) -> dict[str, Any]:
    if fiscal_year is not None:
        return {"fy": fiscal_year}
    params: dict[str, Any] = {}
    if from_year is not None:
        params["from"] = from_year
    if to_year is not None:
        params["to"] = to_year
    return params


def _filters(**values: Any) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v not in (None, "")}


@mcp.tool(annotations=READ_ONLY)
async def get_uscis_h1b_approvals(
    fiscal_year: int | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    state: str = "",
    industry: str = "",
) -> dict[str, Any]:
    """USCIS H-1B petition decisions (H-1B Employer Data Hub): initial and continuing approvals and denials.

    Returns the yearly trend for all years, totals for the chosen fiscal year (or from_year..to_year range;
    default all years), the available years (a partial year is flagged), states and industries (NAICS
    2-digit codes with labels). Filter by state (postal code) and/or industry code.
    Initial = new employment; continuing = extensions, amendments and changes of employer.
    These are USCIS petition decisions, distinct from DOL H-1B LCAs (search_h1b_cases).
    """
    params = {**_fy_range(fiscal_year, from_year, to_year), **_filters(state=state.upper(), industry=industry)}
    result = await _get("/api/uscis-h1b", params)
    if isinstance(result, dict) and isinstance(result.get("years"), list):
        # Per-year import details are bookkeeping; keep only what qualifies the numbers.
        result["years"] = [{k: y.get(k) for k in ("fiscalYear", "partial", "note")} for y in result["years"]]
    return result


@mcp.tool(annotations=READ_ONLY)
async def list_uscis_h1b_petitioners(
    query: str = "",
    fiscal_year: int | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    state: str = "",
    industry: str = "",
    sort: UscisSort = "approvals",
    page: int = 1,
) -> dict[str, Any]:
    """Rank H-1B petitioners by USCIS approvals and denials, 25 per page.

    query: petitioner name prefix. Filters as in get_uscis_h1b_approvals.
    sort: "approvals" (default), "initial" (initial approvals), "denials", "denialRate", "name".
    Each petitioner has a key (use with compare_uscis_h1b_petitioners) and, when linked to a DOL employer,
    profile (a slug for get_employer_profile).
    """
    params = {
        **_fy_range(fiscal_year, from_year, to_year),
        **_filters(q=query.strip(), state=state.upper(), industry=industry),
        "sort": sort, "page": max(page, 1),
    }
    return await _get("/api/uscis-h1b/employers", params)


@mcp.tool(annotations=READ_ONLY)
async def compare_uscis_h1b_petitioners(keys: list[str]) -> dict[str, Any]:
    """Yearly USCIS H-1B approvals and denials for up to 4 petitioners, side by side.

    keys: petitioner keys from list_uscis_h1b_petitioners (e.g. "google llc"). Unknown keys are left out.
    """
    if not keys or len(keys) > 4:
        return {"error": "Pass 1 to 4 petitioner keys."}
    return await _get("/api/uscis-h1b/compare", {"employers": ",".join(k.strip() for k in keys)})


@mcp.tool(annotations=READ_ONLY)
async def get_uscis_h1b_breakdown(
    by: Literal["state", "industry"],
    state: str = "",
    industry: str = "",
    from_year: int | None = None,
    to_year: int | None = None,
    include_yearly: bool = False,
) -> dict[str, Any]:
    """USCIS H-1B approvals and denials per state or per industry, summed over a fiscal-year range.

    by="industry" can be narrowed to one state; by="state" to one industry code. Groups are sorted by
    approvals (initial + continuing). include_yearly adds each group's per-year figures.
    """
    params = _filters(by=by, state=state.upper() if by == "industry" else "", industry=industry if by == "state" else "")
    result = await _get("/api/uscis-h1b/breakdown", params)
    if not isinstance(result, dict) or "error" in result or not result.get("available"):
        return result
    fields = ("initialApprovals", "initialDenials", "continuingApprovals", "continuingDenials")
    groups = []
    for group in result.get("groups", []):
        years = [
            y for y in group.get("years", [])
            if (from_year is None or y["fiscalYear"] >= from_year) and (to_year is None or y["fiscalYear"] <= to_year)
        ]
        totals = {f: sum(y.get(f) or 0 for y in years) for f in fields}
        approvals = totals["initialApprovals"] + totals["continuingApprovals"]
        denials = totals["initialDenials"] + totals["continuingDenials"]
        entry = {"code": group["code"], **totals, "approvals": approvals, "denials": denials,
                 "denialRate": round(denials / (approvals + denials), 4) if approvals + denials else None}
        if include_yearly:
            entry["years"] = years
        groups.append(entry)
    groups.sort(key=lambda g: g["approvals"], reverse=True)
    return {"by": result.get("by"), "filters": {**result.get("filters", {}), "from": from_year, "to": to_year}, "groups": groups}


# ── USCIS I-140 statistics ───────────────────────────────────────────────────

I140Category = Literal["all", "eb1", "eb1a", "eb1b", "eb1c", "eb2", "eb2a", "niw", "eb3", "eb3s", "eb3p", "eb3u"]


@mcp.tool(annotations=READ_ONLY)
async def get_i140_statistics(category: I140Category = "all", country: str = "", top: int = 15) -> dict[str, Any]:
    """USCIS I-140 (employment-based immigrant petition) statistics for one category.

    category: "all", "eb1" (with eb1a extraordinary ability, eb1b researchers, eb1c managers), "eb2"
    (eb2a advanced degree, niw national interest waiver), "eb3" (eb3s skilled, eb3p professionals,
    eb3u unskilled).
    Returns: receipts/approvals/denials/pending by fiscal quarter; the latest quarter's receipts and
    approvals by state and by country of birth (top N); approvals by filing year for the largest countries
    (cohorts); and approved petitions awaiting a visa by preference and country.
    country optionally limits the country lists to names containing that text (e.g. "India").
    """
    data = await _get("/api/i140")
    if not isinstance(data, dict) or "error" in data or not data.get("available"):
        return data
    needle = country.strip().lower()

    def ranked(rows: list[dict[str, Any]], match: bool) -> list[dict[str, Any]]:
        rows = [{"name": r["name"], "count": (r.get("values") or {}).get(category)} for r in rows]
        if match and needle:
            rows = [r for r in rows if needle in r["name"].lower()]
        rows.sort(key=lambda r: r["count"] or 0, reverse=True)
        return rows[:top]

    latest = data.get("latest") or {}
    cohorts = data.get("cohorts") or {}
    cohort_countries = []
    for c in cohorts.get("countries", []):
        if needle and needle not in c["name"].lower() and c["name"] != "All countries":
            continue
        entry: dict[str, Any] = {"name": c["name"], "filingYears": c.get("years")}
        if category in (c.get("categories") or {}):
            entry.update(c["categories"][category])
        elif category in (c.get("approvals") or {}):
            entry["approved"] = c["approvals"][category]
        cohort_countries.append(entry)
    return {
        "category": next((c for c in data.get("categories", []) if c["code"] == category), category),
        "categories": data.get("categories"),
        "quarters": [
            {"fiscalYear": q["fiscalYear"], "quarter": q["quarter"], **(q.get("categories", {}).get(category) or {})}
            for q in data.get("quarters", [])
        ],
        "latest": {
            "fiscalYear": latest.get("fiscalYear"),
            "quarter": latest.get("quarter"),
            "states": {kind: ranked(rows, False) for kind, rows in (latest.get("states") or {}).items()},
            "countries": {kind: ranked(rows, True) for kind, rows in (latest.get("countries") or {}).items()},
        },
        "cohorts": {"asOf": cohorts.get("asOf"), "note": "Petitions by the fiscal year they were filed, with their outcome so far.",
                    "countries": cohort_countries},
        "awaitingVisa": data.get("awaiting"),
        "importedAt": data.get("importedAt"),
    }


# ── H-1B lottery ─────────────────────────────────────────────────────────────

@mcp.tool(annotations=READ_ONLY)
async def get_h1b_lottery_results() -> dict[str, Any]:
    """H-1B cap registration lottery results by fiscal year (FY2021 on), from USCIS.

    Per year: registrations submitted/eligible, single vs multiple registrations, selections, selection
    rate, selection method (by registration, by beneficiary, or wage-weighted), rounds and cap-reached date,
    plus preliminary figures for years USCIS has not yet tabulated. Also DHS's estimated chances by wage
    level under the weighted selection, and the assumptions behind the next year's odds forecast
    (see estimate_h1b_lottery_odds).
    """
    return await _get("/api/uscis-h1b/lottery")


def _solve_rate(groups: list[tuple[float, int]], target: float) -> float:
    """t such that sum(people * (1 - e^(-weight*t))) == target."""
    total = sum(people for people, _ in groups)
    if not target > 0:
        return 0.0
    if target >= total:
        return math.inf
    return _bisect(lambda t: sum(p * (1 - math.exp(-w * t)) for p, w in groups) - target, 0.0, 60.0)


def _bisect(f, low: float, high: float, steps: int = 70) -> float:
    for _ in range(steps):
        middle = (low + high) / 2
        if f(middle) > 0:
            high = middle
        else:
            low = middle
    return (low + high) / 2


def _chance(weight: int, rate: float) -> float:
    return 1.0 if rate == math.inf else 1 - math.exp(-weight * rate)


def _normalize(values: list[float]) -> list[float]:
    total = sum(values)
    return [v / total if total > 0 else 0 for v in values]


def _pool(people: float, advanced_share: float, tilt: float, mix: dict[str, list[float]]) -> dict[str, list[float]]:
    def shape(counts: list[float]) -> list[float]:
        return _normalize([share * tilt**i for i, share in enumerate(_normalize(counts))])
    return {
        "advanced": [s * people * advanced_share for s in shape(mix["advanced"])],
        "other": [s * people * (1 - advanced_share) for s in shape(mix["other"])],
    }


def _selection_odds(pool: dict[str, list[float]], selections: float, caps: dict[str, int]) -> dict[str, Any]:
    """Two-stage wage-weighted selection: regular cap from everyone, then the advanced-degree cap."""
    regular_target = selections * caps["regular"] / (caps["regular"] + caps["advanced"])
    groups = [(p, i % 4 + 1) for i, p in enumerate(pool["advanced"] + pool["other"])]
    regular_rate = _solve_rate(groups, regular_target)
    remaining = [(p * (1 - _chance(i + 1, regular_rate)), i + 1) for i, p in enumerate(pool["advanced"])]
    advanced_rate = math.inf if regular_rate == math.inf else _solve_rate(remaining, selections - regular_target)
    regular = [_chance(level, regular_rate) for level in LEVELS]
    advanced = [_chance(level, regular_rate + advanced_rate) for level in LEVELS]
    sel_adv = [p * advanced[i] for i, p in enumerate(pool["advanced"])]
    sel_other = [p * regular[i] for i, p in enumerate(pool["other"])]
    total = sum(sel_adv) + sum(sel_other)
    return {
        "regular": regular, "advanced": advanced,
        "selectedTotal": total,
        "selectedLevelShares": [(sel_adv[i] + sel_other[i]) / total if total else 0 for i in range(4)],
        "selectedAdvancedShare": sum(sel_adv) / total if total else 0,
    }


def _calibrate(forecast: dict[str, Any], preliminary: dict[str, Any]) -> dict[str, float]:
    """Advanced-degree share and level tilt that reproduce what USCIS reported about the calibration year."""
    people = preliminary["registrations"] * forecast.get("beneficiariesPerRegistration", {}).get("value", 1)
    selections = forecast["calibration"]["selections"]

    def run(share: float, tilt: float) -> dict[str, Any]:
        return _selection_odds(_pool(people, share, tilt, forecast["levelMix"]), selections, forecast["caps"])

    share, tilt = 0.5, 1.0
    for _ in range(30):
        tilt = math.exp(_bisect(
            lambda lt: preliminary["selectedLevelIShare"] - run(share, math.exp(lt))["selectedLevelShares"][0],
            math.log(0.1), math.log(10), 50))
        share = _bisect(
            lambda s: run(s, tilt)["selectedAdvancedShare"] - preliminary["selectedAdvancedDegreeShare"], 0.001, 0.999, 50)
    return {"advancedShare": share, "tilt": tilt}


LEVELS = (1, 2, 3, 4)


def _level_met(yearly: float, ladder: list[float]) -> int:
    met = 0
    for index, threshold in enumerate(ladder):
        if threshold is not None and yearly + 1 >= threshold:
            met = index + 1
    return met


@mcp.tool(annotations=READ_ONLY)
async def estimate_h1b_lottery_odds(
    wage_level: int | None = None,
    advanced_degree: bool | None = None,
    annual_wage: float | None = None,
    soc: str = "",
    place: str = "",
    registrations: int | None = None,
    selections: int | None = None,
) -> dict[str, Any]:
    """Estimate the chance of selection in the next H-1B cap lottery (LaborLens's model, not USCIS data).

    Models USCIS's wage-weighted, two-stage selection (each worker entered once per wage level met;
    regular cap first, then the U.S. master's cap), calibrated to what USCIS reported about the last
    lottery, under LaborLens's harder / central / easier scenarios of registrations and selections.

    Give wage_level (1-4) directly, or annual_wage with soc (e.g. "15-1252") and place ("zip:95014",
    "county:06085", "area:41940", or a bare ZIP) to find the level from the current OFLC table.
    advanced_degree: whether the worker has a qualifying U.S. master's or higher; omit for both.
    registrations + selections together add a custom scenario.
    Without a level, returns the full matrix of chances by level. Only for cap-subject workers:
    cap-exempt employers and workers already counted against the cap do not need the lottery.
    """
    lottery = await _get("/api/uscis-h1b/lottery")
    if not isinstance(lottery, dict) or "error" in lottery:
        return lottery
    forecast = lottery.get("forecast")
    if not forecast:
        return {"error": "LaborLens has no lottery forecast available right now."}
    calibration_year = forecast["calibration"]["fiscalYear"]
    preliminary = next((y.get("preliminary") for y in lottery.get("years", []) if y["fiscalYear"] == calibration_year), None)
    if not preliminary:
        return {"error": f"No FY{calibration_year} selection figures to calibrate the model."}

    result: dict[str, Any] = {"fiscalYear": forecast["fiscalYear"], "status": forecast.get("status")}
    if wage_level is None and annual_wage is not None:
        if not soc or not place:
            return {"error": "annual_wage needs soc and place to find its wage level."}
        if re.fullmatch(r"\d{5}", place.strip()):
            place = "zip:" + place.strip()
        wages = await _get("/api/wages/lookup", {"soc": soc, "place": place})
        if not isinstance(wages, dict) or "error" in wages:
            return wages
        ladder = (wages.get("alc") or {}).get("yearly")
        if not ladder:
            return {"error": "DOL publishes no Level I-IV wages for this occupation and area.", "wages": wages}
        met = _level_met(annual_wage, ladder)
        wage_level = max(1, met)
        result["wage"] = {
            "annualWage": annual_wage, "occupation": wages.get("occupation", {}).get("title"),
            "area": (wages.get("area") or {}).get("name"), "wageYear": wages.get("release", {}).get("label"),
            "levelThresholds": [round(v) for v in ladder], "levelMet": met,
            "note": "Below Level I: the offer would not meet the prevailing wage; treated as Level I." if met == 0 else None,
        }
    if wage_level is not None and wage_level not in LEVELS:
        return {"error": "wage_level must be 1, 2, 3 or 4."}

    cal = _calibrate(forecast, preliminary)
    per_person = forecast.get("beneficiariesPerRegistration", {}).get("value", 1)
    scenarios = list(forecast["scenarios"])
    if registrations and selections:
        scenarios.append({"key": "custom", "label": "Your assumptions", "registrations": registrations, "selections": selections})
    degrees = [advanced_degree] if advanced_degree is not None else [False, True]
    pct = lambda v: round(v * 100, 1)
    out = []
    for scenario in scenarios:
        odds = _selection_odds(
            _pool(scenario["registrations"] * per_person, cal["advancedShare"], cal["tilt"], forecast["levelMix"]),
            scenario["selections"], forecast["caps"])
        chances = {
            ("withUsMasters" if d else "withoutUsMasters"): {
                f"level{lvl}": pct((odds["advanced"] if d else odds["regular"])[lvl - 1])
                for lvl in ([wage_level] if wage_level else LEVELS)
            }
            for d in degrees
        }
        out.append({
            "key": scenario["key"], "label": scenario.get("label"), "registrations": scenario["registrations"],
            "selections": scenario["selections"], "why": scenario.get("why"), "chancePercent": chances,
            "overallSelectedPercent": pct(odds["selectedTotal"] / (scenario["registrations"] * per_person)),
        })
    result.update({
        "wageLevel": wage_level,
        "scenarios": out,
        "model": {
            "calibratedTo": f"FY{calibration_year}: {preliminary['registrations']:,} registrations, "
                            f"{pct(preliminary['selectedLevelIShare'])}% of selections at Level I, "
                            f"{pct(preliminary['selectedAdvancedDegreeShare'])}% with a U.S. advanced degree",
            "poolAdvancedDegreeShare": pct(cal["advancedShare"]),
            "caps": forecast["caps"],
            "reviewed": forecast.get("reviewed"),
        },
        "disclaimer": "An estimate from LaborLens's model, not a USCIS figure; USCIS has never published selection "
                      "rates by wage level. Not legal advice.",
        "source": f"{BASE_URL}/h1b-lottery-odds",
    })
    return result


# ── OFLC prevailing wage levels ──────────────────────────────────────────────

def _place_id(place: str) -> str:
    place = place.strip()
    return "zip:" + place if re.fullmatch(r"\d{5}", place) else place


@mcp.tool(annotations=READ_ONLY)
async def search_occupations(query: str, limit: int = 20) -> dict[str, Any]:
    """Find SOC occupation codes in the current OFLC wage table by code or title words (e.g. "software",
    "15-12"). Use the soc with get_prevailing_wage_levels, compare_wage_areas, get_wage_map and
    get_employer_h1b_pay. To map a job title as employers report it, use suggest_occupations_for_job_title.
    """
    meta = await _get("/api/wages/meta")
    if not isinstance(meta, dict) or "error" in meta:
        return meta
    words = query.lower().split()
    matches = [
        {"soc": soc, "title": title} for soc, title in meta.get("occupations", [])
        if all(w in f"{soc} {title}".lower() for w in words)
    ]
    return {"wageYear": meta.get("current"), "count": len(matches), "occupations": matches[:limit]}


@mcp.tool(annotations=READ_ONLY)
async def suggest_occupations_for_job_title(job_title: str) -> dict[str, Any]:
    """Which SOC codes employers used for a job title on H-1B LCAs in the last three fiscal years, ranked by
    share (exact title first, then titles starting with it, e.g. "software engineer ii").
    """
    return await _get("/api/wages/titles", {"q": job_title})


@mcp.tool(annotations=READ_ONLY)
async def search_wage_places(query: str) -> Any:
    """Find places for wage lookups: a five-digit ZIP code, county names, or OFLC wage area (metro/nonmetro)
    names, up to 12. Returns ids like "zip:95014", "county:06085" or "area:41940" for get_prevailing_wage_levels.
    """
    return await _get("/api/wages/places", {"q": query})


@mcp.tool(annotations=READ_ONLY)
async def get_prevailing_wage_levels(
    soc: str,
    place: str,
    wage_year: str = "",
    annual_wage: float | None = None,
    include_history: bool = False,
) -> dict[str, Any]:
    """OFLC prevailing wage Levels I-IV (hourly and yearly) for an occupation in a place.

    soc: SOC code like "15-1252". place: "zip:95014", "county:06085", "area:41940" (see search_wage_places)
    or a bare ZIP. wage_year: a table year like "2025-26" (July-June); default is the current table.
    Returns the ALC table (all employers) and, where published, the ACWIA/EDC table (higher-education and
    research employers). annual_wage reports which level it meets and the raise to the next level.
    include_history adds every year's levels for the same place.
    """
    params = _filters(soc=soc.strip(), place=_place_id(place), year=wage_year.strip())
    result = await _get("/api/wages/lookup", params)
    if not isinstance(result, dict) or "error" in result:
        return result
    if not include_history:
        result.pop("history", None)
    if annual_wage is not None:
        assessment: dict[str, Any] = {"annualWage": annual_wage}
        for table in ("alc", "edc"):
            ladder = (result.get(table) or {}).get("yearly")
            if not ladder:
                continue
            met = _level_met(annual_wage, ladder)
            nxt = None if met >= 4 else {"level": met + 1, "yearly": round(ladder[met]), "raise": max(0, round(ladder[met] - annual_wage))}
            assessment[table] = {"levelMet": met, "next": nxt}
        assessment["note"] = "levelMet 0 means below Level I."
        result["assessment"] = assessment
    return result


@mcp.tool(annotations=READ_ONLY)
async def compare_wage_areas(
    soc: str,
    wage_year: str = "",
    state: str = "",
    metro_only: bool = False,
    annual_wage: float | None = None,
    sort: Literal["level1_desc", "level1_asc", "level4_desc", "name"] = "level1_desc",
    limit: int = 50,
) -> dict[str, Any]:
    """Compare one occupation's prevailing wage Levels I-IV (yearly) across every OFLC wage area.

    state filters to areas in that state (postal code). annual_wage adds the level that salary meets in
    each area (e.g. which metros would make it Level III). sort by the Level I or IV wage, or by name.
    """
    result = await _get("/api/wages/compare", _filters(soc=soc.strip(), year=wage_year.strip()))
    if not isinstance(result, dict) or "error" in result:
        return result
    rows = result.get("rows", [])
    if state:
        rows = [r for r in rows if (r.get("state") or "").upper() == state.strip().upper()]
    if metro_only:
        rows = [r for r in rows if r.get("metro")]
    level = lambda r, i: (r.get("alc") or [0, 0, 0, 0])[i] or 0
    if sort == "name":
        rows.sort(key=lambda r: r.get("name") or "")
    else:
        index = 3 if sort == "level4_desc" else 0
        rows.sort(key=lambda r: level(r, index), reverse=sort != "level1_asc")
    if annual_wage is not None:
        rows = [{**r, "levelMet": _level_met(annual_wage, r["alc"]) if r.get("alc") else None} for r in rows]
    result["count"] = len(rows)
    result["rows"] = rows[:max(1, min(limit, 600))]
    return result


@mcp.tool(annotations=READ_ONLY)
async def get_employer_h1b_pay(employer_group: str, soc: str) -> dict[str, Any]:
    """What an employer offered for one occupation on its certified H-1B LCAs in the current and two previous
    fiscal years: filing count, new-employment count, wage percentiles (0, 5, ..., 100; yearly) and the
    wage levels it reported.

    employer_group: groupId from search_employers. soc: SOC code like "15-1252".
    """
    return await _get("/api/wages/employer-pay", {"employer": employer_group, "soc": soc.strip()})


@mcp.tool(annotations=READ_ONLY)
async def get_case_wage_context(case_id: str) -> dict[str, Any]:
    """Put a PWD, PERM or H-1B case's wages in context: the OFLC Levels I-IV for its occupation, worksite and
    date, which level the prevailing and offered wages meet, and (for PERM) the linked PWD.

    case_id: the case's _id from search results.
    """
    return await _get(f"/api/wages/case/{case_id}")


if __name__ == "__main__":
    mcp.run()
