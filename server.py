import datetime as dt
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
        "PWD and PERM processing times; employment-based Visa Bulletin cutoffs; "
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

    The response's _PROGRAM says which program the case belongs to. For a decided PWD or PERM case,
    _PROCESSING_TIMING compares its days from receipt to decision with the cases decided the same month.
    """
    case = await _get(f"/api/cases/{case_id}")
    program = case.get("_PROGRAM") if isinstance(case, dict) else None
    if program in DECIDED_STATUSES:
        received = _day(case.get("RECEIVED_DATE"))
        decided = case.get("DECISION_DATE" if program == "perm" else "DETERMINATION_DATE")
        if received and _day(decided):
            processing = await _get("/api/processing-times")
            if isinstance(processing, dict) and "error" not in processing:
                timing = _case_timing(processing, program, case.get("CASE_STATUS"), case.get("VISA_CLASS"), decided,
                                      (_day(decided) - received).days)
                if timing:
                    case["_PROCESSING_TIMING"] = timing
    return case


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
    recent cases, places (states and metro areas with filing counts and median wages, limited to
    the top max_places of each), pay (recent yearly salaries overall and by job title: 25th percentile,
    median, 75th percentile) and, for PWD and PERM, processing (days from receipt to decision over the
    last year next to the national figures). uscis has the USCIS H-1B approvals and denials by fiscal
    year for the petitioner names linked to this employer. Also lists the reported names combined into
    this employer and why. If ready is false, the summary is still being computed — retry shortly.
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
    count_only: bool = False,
) -> dict[str, Any]:
    """Rank H-1B petitioners by USCIS approvals and denials, 25 per page.

    query: petitioner name prefix. Filters as in get_uscis_h1b_approvals.
    sort: "approvals" (default), "initial" (initial approvals), "denials", "denialRate", "name".
    Each petitioner has a key (use with compare_uscis_h1b_petitioners) and, when linked to a DOL employer,
    profile (a slug for get_employer_profile).
    count_only: return only totalCount, the number of petitioners matching the filters (spellings of one
    petitioner combined; with sort "denialRate", only those with enough decisions to rank).
    """
    params = {
        **_fy_range(fiscal_year, from_year, to_year),
        **_filters(q=query.strip(), state=state.upper(), industry=industry),
        "sort": sort, "page": max(page, 1),
    }
    if count_only:
        params["count"] = "only"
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
    "county:06085", "area:41940", or a bare ZIP) to find the level from the current OFLC table. The
    thresholds in effect when registration opens may differ: wage.preview2027 gives LaborLens's estimate of
    the level under DOL's new wage rule (from February 9, 2027), and each scenario then adds the chance at
    that estimated level.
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
        preview = _wage_preview(wages.get("release"), ladder, annual_wage)
        if preview:
            result["wage"]["preview2027"] = preview
    if wage_level is not None and wage_level not in LEVELS:
        return {"error": "wage_level must be 1, 2, 3 or 4."}

    preview_met = result.get("wage", {}).get("preview2027", {}).get("levelMet")
    preview_level = max(1, preview_met) if preview_met is not None else None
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
        entry = {
            "key": scenario["key"], "label": scenario.get("label"), "registrations": scenario["registrations"],
            "selections": scenario["selections"], "why": scenario.get("why"), "chancePercent": chances,
            "overallSelectedPercent": pct(odds["selectedTotal"] / (scenario["registrations"] * per_person)),
        }
        if preview_level and preview_level != wage_level:
            entry["chancePercentAt2027EstimatedLevel"] = {
                ("withUsMasters" if d else "withoutUsMasters"): {
                    f"level{preview_level}": pct((odds["advanced"] if d else odds["regular"])[preview_level - 1])}
                for d in degrees
            }
        out.append(entry)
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


# DOL's final rule (91 FR, Dec. 11, 2026) resets the four levels from Feb. 9, 2027; DOL has not yet
# published the revised tables. LaborLens estimates them from the July 2026 table only.
WAGE_RULE_URL = "https://www.govinfo.gov/content/pkg/FR-2026-12-11/html/2026-25225.htm"


def _round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def _normal_quantile(p: float) -> float:
    """Winitzki's inverse error function approximation, scaled to a standard normal."""
    log_tail = math.log(4 * p * (1 - p))
    a = 0.147
    term = 2 / (math.pi * a) + log_tail / 2
    return math.copysign(1, p - 0.5) * math.sqrt(2 * (math.sqrt(term**2 - log_tail / a) - term)) if p != 0.5 else 0.0


def _is_preview_baseline(release: dict[str, Any] | None) -> bool:
    return bool(release) and release.get("id") == "OFLC_Wages_2026-27" and release.get("updatedOn") == "2026-07-01"


def _estimate_wage_levels(yearly: list[float] | None) -> list[int] | None:
    """LaborLens's estimate of the 2027 thresholds: fit a lognormal to the old Level I and IV endpoints
    (means of the bottom third and upper two-thirds), then take the new rule's 34th and 88th percentiles
    and divide the dollar gap in thirds (20 CFR 656.40(b)(2)(i))."""
    if not yearly or len(yearly) != 4 or not all(
        isinstance(v, (int, float)) and math.isfinite(v) and v > 0 and (i == 0 or v >= yearly[i - 1]) for i, v in enumerate(yearly)
    ):
        return None
    lower, upper = yearly[0], yearly[3]
    if lower == upper:
        return None
    mean = (lower + 2 * upper) / 3
    sigma = _normal_quantile(1 / 3) - _normal_quantile(lower / (3 * mean))
    quantile = lambda p: mean * math.exp(sigma * _normal_quantile(p) - sigma**2 / 2)
    first, fourth = quantile(0.34), quantile(0.88)
    step = (fourth - first) / 3
    return [_round_half_up(v / 100) * 100 for v in (first, first + step, fourth - step, fourth)]


def _wage_preview(release: dict[str, Any] | None, ladder: list[float] | None, annual_wage: float | None) -> dict[str, Any] | None:
    if not _is_preview_baseline(release):
        return None
    projected = _estimate_wage_levels(ladder)
    if not projected:
        return None
    preview: dict[str, Any] = {
        "effective": "2027-02-09",
        "estimatedThresholds": projected,
        "change": [_round_half_up(p - c) for p, c in zip(projected, ladder)],
        "note": "LaborLens estimate for planning only: DOL has not yet published the revised wage tables under "
                "its final rule, scheduled to take effect February 9, 2027.",
        "rule": WAGE_RULE_URL,
    }
    if annual_wage is not None:
        met = _level_met(annual_wage, projected)
        preview["levelMet"] = met
        preview["next"] = None if met >= 4 else {
            "level": met + 1, "yearly": projected[met], "raise": max(0, _round_half_up(projected[met] - annual_wage))}
        if met == 0:
            preview["belowLevelI"] = ("Below the estimated Level I. For the lottery this counts as one entry only if "
                                      "another valid wage source supports the offer.")
    return preview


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
    For the current 2026-27 table, preview2027 adds LaborLens's estimate of the thresholds under DOL's new
    wage rule (from February 9, 2027) and, with annual_wage, the level that salary would meet then.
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
    for table in ("alc", "edc"):
        preview = _wage_preview(result.get("release"), (result.get(table) or {}).get("yearly"), annual_wage)
        if preview:
            result.setdefault("preview2027", {})[table] = preview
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


# ── PWD and PERM processing times ────────────────────────────────────────────
# Ports of LaborLens's frontend readings (frontend/src/utils/processingTimes.js), so answers match
# the /processing-times page. They read public figures; they are not a case's status.

CaseType = Literal["perm", "pwd-perm", "pwd-h1b", "pwd-h2b", "pwd-cw1"]
CASE_TYPES: dict[str, dict[str, str]] = {
    "perm": {"label": "PERM labor certification", "program": "perm", "queue": "PERM"},
    "pwd-perm": {"label": "Prevailing wage for a PERM case", "program": "pwd", "queue": "PERM"},
    "pwd-h1b": {"label": "Prevailing wage for an H-1B case", "program": "pwd", "queue": "H-1B"},
    "pwd-h2b": {"label": "Prevailing wage for an H-2B case", "program": "pwd", "queue": "H-2B"},
    "pwd-cw1": {"label": "Prevailing wage for a CW-1 case", "program": "pwd", "queue": "CW-1"},
}
MONTH_DAYS = 365.25 / 12
DECIDED_STATUSES = {"perm": {"CERTIFIED", "CERTIFIED-EXPIRED", "CERTIFIED - EXPIRED", "DENIED"}, "pwd": {"DETERMINATION ISSUED"}}


def _day(value: Any) -> dt.date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value[:10]):
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def _add_days(day: str, days: float) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=_round_half_up(days))).isoformat()


def _days_between(start: str, end: str) -> int:
    return (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days


def _month_number(month: str) -> int:
    year, number = month[:7].split("-")
    return int(year) * 12 + int(number) - 1


def _month_of(number: int) -> str:
    return f"{number // 12}-{number % 12 + 1:02d}"


def _latest_measured(months: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((m for m in reversed(months) if m.get("p50") is not None and not m.get("incomplete")), None)


def _queue_pace(history: list[dict[str, Any]], queue: str, source: str) -> dict[str, Any] | None:
    """Receipt months a PWD queue moved per calendar month between the oldest and newest FLAG snapshots."""
    points = []
    for entry in history or []:
        row = next((r for r in entry.get("pwdQueues") or [] if r.get("queue") == queue), None)
        if _day(entry.get("pwdAsOf")) and row and row.get(source):
            points.append({"asOf": entry["pwdAsOf"], "month": row[source]})
    if len(points) < 2:
        return None
    first, last = points[0], points[-1]
    span = _days_between(first["asOf"], last["asOf"])
    if span < 45:
        return None
    return {"monthsPerMonth": (_month_number(last["month"]) - _month_number(first["month"])) / (span / MONTH_DAYS),
            "from": first, "to": last}


def _perm_averages(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = ((data.get("flag") or {}).get("perm") or {}).get("averageDays") or []
    review = [r for r in rows if re.search(r"analyst review", r.get("queue", ""), re.I)]
    return sorted(review or rows, key=lambda r: r["periodDays"])


def _processing_estimate(data: dict[str, Any], case_type: str, filed: str, source: str, today: str) -> dict[str, Any]:
    kind = CASE_TYPES[case_type]
    if not _day(filed):
        return {"error": "filed_date must be a full date, YYYY-MM-DD."}
    if filed > today:
        return {"error": "filed_date must be on or before today."}
    if filed < "2010-01-01":
        return {"error": "filed_date must be in 2010 or later."}
    elapsed = _days_between(filed, today)
    months = (((data.get("disclosures") or {}).get(kind["program"]) or {}).get("queues") or {}).get(kind["queue"]) or []
    basis = _latest_measured(months)
    recent = basis and {
        "decidedMonth": basis["month"], "casesMeasured": basis["measured"],
        "days": {k: basis[k] for k in ("p25", "p50", "p75", "p90")},
        "decisionBy": {"early(p25)": _add_days(filed, basis["p25"]), "typical(p50)": _add_days(filed, basis["p50"]),
                       "late(p75)": _add_days(filed, basis["p75"]), "slow(p90)": _add_days(filed, basis["p90"])},
    }
    result: dict[str, Any] = {"caseType": kind["label"], "filed": filed, "today": today, "daysWaited": elapsed,
                              "recentlyDecidedCases": recent, "dol": None, "overdue": bool(recent and elapsed > recent["days"]["p90"])}
    if kind["program"] == "perm":
        averages = _perm_averages(data)
        latest = next((r for r in averages if r["periodDays"] == 30), averages[0] if averages else None)
        if latest:
            result["dol"] = {"asOf": data["flag"]["perm"].get("averageDaysAsOf"), "averageDays": averages,
                             "days": latest["days"], "periodDays": latest["periodDays"], "expected": _add_days(filed, latest["days"])}
        return result
    pwd = (data.get("flag") or {}).get("pwd") or {}
    processing = next((r for r in pwd.get("queues") or [] if r.get("queue") == kind["queue"]), {}).get(source)
    if not processing:
        return result
    filed_month = filed[:7]
    gap = _month_number(filed_month) - _month_number(processing)
    remaining = next((r for r in pwd.get("remaining") or [] if r.get("queue") == kind["queue"]), {}).get("months") or []
    pace = _queue_pace(data.get("history"), kind["queue"], source)
    dol: dict[str, Any] = {
        "asOf": pwd["asOf"], "processingReceiptMonth": processing, "wageSource": source, "filedMonth": filed_month,
        "monthsAhead": gap, "position": "ahead" if gap > 0 else "current" if gap == 0 else "past",
        "stillWaitingFromEarlierMonths": sum(r["count"] for r in remaining if r["month"] < filed_month) if remaining else None,
        "stillWaitingFromSameMonth": next((r["count"] for r in remaining if r["month"] == filed_month), None),
        "listedThrough": remaining[-1]["month"] if remaining else None,
        "pace": pace,
        "monthsBehind": _month_number(pwd["asOf"][:7]) - _month_number(processing),
        "reach": None, "reachBasis": None,
    }
    if gap > 0:
        moving = pace and pace["monthsPerMonth"] > 0.05
        dol["reach"] = _add_days(pwd["asOf"], gap / (pace["monthsPerMonth"] if moving else 1) * MONTH_DAYS)
        dol["reachBasis"] = ("at the pace the queue moved between FLAG pages" if moving
                             else "if DOL stays the same number of months behind")
    result["dol"] = dol
    return result


def _case_timing(data: dict[str, Any], program: str, status: Any, visa: Any, decided: Any, elapsed: int) -> dict[str, Any] | None:
    """Where one decided case's days from receipt to decision sit among cases decided the same month."""
    if program not in DECIDED_STATUSES or str(status or "").strip().upper() not in DECIDED_STATUSES[program]:
        return None
    if program == "perm":
        queue = "PERM"
    else:
        v = str(visa or "").strip().upper()
        queue = ("PERM" if v.startswith("PERM") else "H-1B" if re.match(r"(H-1B|E-3)", v)
                 else "H-2B" if v.startswith("H-2B") else "CW-1" if v.startswith("CW-1") else None)
    months = (((data.get("disclosures") or {}).get(program) or {}).get("queues") or {}).get(queue) if queue else None
    if not months:
        return None
    month = decided[:7] if isinstance(decided, str) else None
    entry = next((m for m in months if m["month"] == month), None)
    timing: dict[str, Any] = {"queue": queue, "decidedMonth": month, "daysReceiptToDecision": elapsed,
                              "coverage": {"from": months[0]["month"], "to": months[-1]["month"]}, "decidedThatMonth": entry}
    if not entry or entry.get("p50") is None:
        return timing
    position = ("fastest tenth" if elapsed < entry["p10"] else "faster than about three in four" if elapsed < entry["p25"]
                else "middle half" if elapsed <= entry["p75"] else "slower than about three in four" if elapsed <= entry["p90"]
                else "slowest tenth")
    timing.update({"position": position + " of cases decided that month", "daysVsMedian": elapsed - entry["p50"]})
    return timing


@mcp.tool(annotations=READ_ONLY)
async def get_processing_times(
    case_type: CaseType = "perm",
    filed_date: str = "",
    wage_source: Literal["oews", "nonOews"] = "oews",
    months: int = 12,
) -> dict[str, Any]:
    """How long DOL takes on PERM and prevailing wage (PWD) cases, and an estimate for one case.

    case_type: "perm", or a PWD request by the case it is for: "pwd-perm", "pwd-h1b", "pwd-h2b", "pwd-cw1".
    Returns what DOL's FLAG processing-times page says now (for PWD, the receipt month it is working on
    and requests still waiting by receipt month; for PERM, average analyst-review days), and days from
    receipt to decision of cases in DOL's disclosure files: the last year pooled and the last N decision
    months (10th-90th percentiles; PERM also counts denials).
    filed_date (YYYY-MM-DD, the date DOL received the case) adds an estimate: when cases filed then were
    typically decided, whether it is overdue, and DOL's own position for that receipt month.
    wage_source: for PWD, "oews" (OEWS wage survey) or "nonOews" (another wage source).
    Estimates only, from public figures; for a case's actual status see DOL's FLAG case status search.
    """
    if case_type not in CASE_TYPES:
        return {"error": f"case_type must be one of {', '.join(CASE_TYPES)}."}
    data = await _get("/api/processing-times")
    if not isinstance(data, dict) or "error" in data:
        return data
    kind = CASE_TYPES[case_type]
    program, queue = kind["program"], kind["queue"]
    flag = (data.get("flag") or {}).get(program) or {}
    if program == "pwd":
        pick = lambda key: next((r for r in flag.get(key) or [] if r.get("queue") == queue), None)
        dol_now = {"asOf": flag.get("asOf"), "processing": pick("queues"), "redeterminations": pick("redeterminations"),
                   "centerDirectorReviews": pick("centerDirectorReviews"),
                   "stillWaitingByReceiptMonth": (pick("remaining") or {}).get("months")}
    else:
        dol_now = flag
    disclosed = (data.get("disclosures") or {}).get(program) or {}
    recent = disclosed.get("recent") or {}
    result: dict[str, Any] = {
        "caseType": kind["label"],
        "dolNow": dol_now,
        "disclosures": {
            "latestDecision": disclosed.get("latestDecision"),
            "lastYear": {"from": recent.get("from"), "to": recent.get("to"), **((recent.get("queues") or {}).get(queue) or {})},
            "byDecisionMonth": ((disclosed.get("queues") or {}).get(queue) or [])[-max(1, months):],
            "note": f"Days from receipt to decision; months with fewer than {(data.get('disclosures') or {}).get('minCases')} "
                    "measured cases have no percentiles.",
        },
        "source": data.get("source"),
    }
    if filed_date.strip():
        result["estimate"] = _processing_estimate(data, case_type, filed_date.strip(), wage_source, dt.date.today().isoformat())
    return result


# ── Visa Bulletin and green card timeline ────────────────────────────────────

VB_CATEGORIES: dict[str, dict[str, Any]] = {
    "EB1": {"label": "EB-1: priority workers", "perm": False},
    "EB2": {"label": "EB-2: advanced degree or exceptional ability", "perm": True},
    "EB3": {"label": "EB-3: skilled worker or professional", "perm": True},
    "EW": {"label": "EB-3: other workers", "perm": True},
}
VB_COUNTRIES = {
    "ALL": "All other countries", "CN": "China (mainland-born)", "IN": "India", "MX": "Mexico",
    "PH": "Philippines", "ESGH": "El Salvador, Guatemala and Honduras", "VN": "Vietnam",
}
VB_ALIASES = {
    "eb1": "EB1", "eb2": "EB2", "eb3": "EB3", "eb3-other": "EW", "ew": "EW", "eb3 other": "EW",
    "all": "ALL", "row": "ALL", "china": "CN", "india": "IN", "mexico": "MX", "philippines": "PH",
    "central-america": "ESGH", "vietnam": "VN",
}


def _vb_key(value: str, keys: dict[str, Any], default: str) -> str | None:
    value = value.strip()
    if not value:
        return default
    key = VB_ALIASES.get(value.lower(), value.upper().replace("-", ""))
    return key if key in keys else None


def _cutoff_of(entry: dict[str, Any] | None, chart: str, category: str, country: str) -> Any:
    """A month's cutoff; a country without its own column is charged to all other countries. None if absent."""
    row = ((entry or {}).get(chart) or {}).get(category)
    if not row:
        return None
    if country in row:
        return row[country]
    return None if country in (entry.get("columns") or []) else row.get("ALL")


def _series_of(data: dict[str, Any], chart: str, category: str, country: str) -> list[dict[str, Any]]:
    points = ({"month": e["month"], "value": _cutoff_of(e, chart, category, country)} for e in data.get("months") or [])
    return [p for p in points if p["value"] is not None]


def _is_current(value: Any, pd: str) -> bool:
    return value == "C" or (bool(_day(value)) and pd < value)


def _pace_of(points: list[dict[str, Any]], window: int) -> dict[str, Any] | None:
    dated = [p for p in points if _day(p["value"])]
    if not dated:
        return None
    end = dated[-1]
    start = next(p for p in dated if _month_number(p["month"]) >= _month_number(end["month"]) - window)
    months = _month_number(end["month"]) - _month_number(start["month"])
    if months < window / 2:
        return None
    return {"windowMonths": window, "from": start, "to": end, "months": months,
            "daysPerMonth": _days_between(start["value"], end["value"]) / months}


def _reach_at(pace: dict[str, Any] | None, pd: str) -> dict[str, Any] | None:
    if not pace:
        return None
    remaining = _days_between(pace["to"]["value"], pd)
    if remaining < 0:
        return {"month": pace["to"]["month"], "months": 0, "pace": pace}
    if pace["daysPerMonth"] <= 0:
        return {"month": None, "months": None, "stalled": True, "pace": pace}
    months = math.ceil(remaining / pace["daysPerMonth"])
    if months > 600:
        return {"month": None, "months": months, "tooFar": True, "pace": pace}
    return {"month": _month_of(_month_number(pace["to"]["month"]) + months), "months": months, "pace": pace}


def _fiscal_year(month: str) -> int:
    return int(month[:4]) + (1 if int(month[5:7]) >= 10 else 0)


def _green_card_timeline(data: dict[str, Any], processing: dict[str, Any] | None, category: str, country: str,
                         pd: str, today: str) -> dict[str, Any]:
    if not _day(pd):
        return {"error": "priority_date must be a full date, YYYY-MM-DD."}
    if pd > today:
        return {"error": "priority_date must be on or before today."}
    if pd < "1990-01-01":
        return {"error": "priority_date must be in 1990 or later."}
    newest = (data.get("months") or [None])[-1]
    if not newest:
        return {"error": "No Visa Bulletin months are available."}
    designated = next(({"chart": c, "value": v} for c in ("final", "filing", "unknown")
                       if (v := _cutoff_of(newest, c, category, country)) is not None), None)
    final_points = _series_of(data, "final", category, country)
    final = None
    if final_points:
        latest = final_points[-1]
        known = next((p for p in reversed(final_points) if p["value"] != "U"), None) if latest["value"] == "U" else latest
        final = {**latest, "known": known, "current": _is_current(known["value"], pd) if known else False,
                 "stale": latest["month"] != newest["month"],
                 "earlierFiscalYear": _fiscal_year(latest["month"]) < _fiscal_year(newest["month"])}
    result: dict[str, Any] = {
        "priorityDate": pd, "today": today, "daysWaited": _days_between(pd, today),
        "bulletinMonth": newest["month"], "bulletinUrl": newest.get("bulletinUrl"),
        "canFileAdjustmentNow": designated and {**designated, "current": _is_current(designated["value"], pd),
                                                "chartMeaning": "final = Final Action Dates, filing = Dates for Filing, "
                                                                "the chart USCIS designated for filing this month"},
        "finalAction": final, "finalActionReach": [],
    }
    if final and final["known"] and not final["current"] and _day(final["known"]["value"]):
        final["behindDays"] = _days_between(final["known"]["value"], pd)
        reaches = [r for w in (12, 36) if (r := _reach_at(_pace_of(final_points, w), pd))]
        # Two windows that start at the same point are the same reading.
        result["finalActionReach"] = [r for i, r in enumerate(reaches)
                                      if i == 0 or r["pace"]["from"]["month"] != reaches[0]["pace"]["from"]["month"]]
    if VB_CATEGORIES[category]["perm"] and processing:
        averages = ((processing.get("flag") or {}).get("perm") or {}).get("averageDays") or []
        average = next((r for r in averages if re.search(r"analyst review", r.get("queue", ""), re.I) and r["periodDays"] == 30),
                       averages[0] if averages else None)
        if average:
            expected = _add_days(pd, average["days"])
            result["permStep"] = {"averageDays": average["days"], "asOf": processing["flag"]["perm"].get("averageDaysAsOf"),
                                  "expectedDecision": expected, "past": expected <= today,
                                  "note": "If the PERM was filed on the priority date, when DOL's recent analyst-review "
                                          "average would decide it."}
    result["note"] = ("Cutoff movement is a reading of the past, not a prediction: cutoffs can stand still or move back. "
                      "A priority date is current when it is earlier than the cutoff; C means all dates are current, "
                      "U means unavailable.")
    return result


def _change_of(data: dict[str, Any], chart: str, category: str, country: str, month: str) -> dict[str, Any] | None:
    points = _series_of(data, chart, category, country)
    index = next((i for i, p in enumerate(points) if p["month"] == month), -1)
    if index <= 0:
        return None
    before, now = points[index - 1], points[index]
    if now["value"] == before["value"]:
        return {"months": 0, "since": before["month"]}
    if not _day(now["value"]) or not _day(before["value"]):
        return {"months": None, "since": before["month"], "from": before["value"]}
    return {"months": round(_days_between(before["value"], now["value"]) / MONTH_DAYS, 1), "since": before["month"]}


@mcp.tool(annotations=READ_ONLY)
async def get_visa_bulletin(
    category: str = "EB2",
    country: str = "ALL",
    months: int = 12,
    priority_date: str = "",
) -> dict[str, Any]:
    """Employment-based Visa Bulletin cutoff dates, as USCIS lists them each month, and a green card
    timeline for one priority date.

    category: "EB1", "EB2", "EB3" or "EW" (EB-3 other workers). country of birth: "ALL" (all other
    countries), "CN", "IN", "MX", "PH", "ESGH" (El Salvador, Guatemala, Honduras) or "VN"; names like
    "india" also work. Returns the newest month's cutoffs for every category and country, then the chosen
    category and country's cutoffs over the last N months on both charts: final (Final Action Dates, when
    a green card can be approved) and filing (Dates for Filing). USCIS's page for a month copies the one
    chart it designates for filing adjustment of status, so a month may have only one.
    priority_date (YYYY-MM-DD, usually the PERM filing date) adds a timeline: whether adjustment can be
    filed now, how far Final Action Dates are behind, when they would reach the date at the pace of the
    last 1 and 3 years, and for EB-2/EB-3 when DOL's current PERM average would decide a PERM filed then.
    """
    cat = _vb_key(category, VB_CATEGORIES, "EB2")
    ctry = _vb_key(country, VB_COUNTRIES, "ALL")
    if not cat or not ctry:
        return {"error": f"category must be one of {', '.join(VB_CATEGORIES)}; country one of {', '.join(VB_COUNTRIES)}."}
    data = await _get("/api/visa-bulletin")
    if not isinstance(data, dict) or "error" in data:
        return data
    all_months = data.get("months") or []
    if not all_months:
        return {"error": "No Visa Bulletin months are available yet.", "source": data.get("source")}
    newest = all_months[-1]
    history = []
    for entry in all_months[-max(1, months):]:
        row = {"month": entry["month"]}
        for chart in ("final", "filing", "unknown"):
            value = _cutoff_of(entry, chart, cat, ctry)
            if value is not None:
                row[chart] = value
        history.append(row)
    result: dict[str, Any] = {
        "category": {"key": cat, "label": VB_CATEGORIES[cat]["label"]},
        "country": {"key": ctry, "label": VB_COUNTRIES[ctry]},
        "newest": {k: newest.get(k) for k in ("month", "columns", "final", "filing", "unknown", "bulletinUrl", "url")},
        "changeFromPreviousMonth": {chart: _change_of(data, chart, cat, ctry, newest["month"]) for chart in ("final", "filing")},
        "history": history,
        "source": data.get("source"),
    }
    if priority_date.strip():
        processing = await _get("/api/processing-times") if VB_CATEGORIES[cat]["perm"] else None
        if isinstance(processing, dict) and "error" in processing:
            processing = None
        result["timeline"] = _green_card_timeline(data, processing, cat, ctry, priority_date.strip(), dt.date.today().isoformat())
    return result


if __name__ == "__main__":
    mcp.run()
