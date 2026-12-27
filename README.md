# LaborLens MCP

An MCP (Model Context Protocol) server that exposes [LaborLens](https://laborlens.fyi) — a U.S. Department of Labor prevailing wage (PWD), PERM labor certification, and H-1B LCA search tool, with OFLC prevailing wage levels, PWD and PERM processing times, Visa Bulletin cutoffs, USCIS H-1B approvals, I-140 statistics and H-1B lottery results — as tools for Claude and other MCP-compatible AI assistants.

![LaborLens MCP in the MCP Inspector: estimate_h1b_lottery_odds for a $180k software developer in San Jose with a U.S. master's](screenshot.png)

## Tools

### DOL cases and employers

| Tool | Description |
|---|---|
| `search_pwd_cases` | Search PWD cases |
| `search_perm_cases` | Search PERM labor certification cases (includes linked PWD dates) |
| `search_h1b_cases` | Search H-1B / H-1B1 / E-3 Labor Condition Applications |
| `get_case` | Fetch every disclosed field for a PWD, PERM, or H-1B case by its ID; for a decided PWD or PERM case, how its processing time compares with cases decided that month |
| `get_search_insights` | Totals, cases per year, and outcomes for any search |
| `get_available_years` | Years with data for a program |
| `search_employers` | Find employers by name, ranked by filing volume |
| `list_employers` | Browse the employer directory sorted by filings or name |
| `get_employer_profile` | Employer summary: filings per year, top jobs, wages, recent salaries by job title, processing times against national figures, USCIS approvals, worksites, metros, combined names |
| `get_map_options` | Years and occupations available for the wage map |
| `get_wage_map` | Filings and median wages by state and metro area, per year and occupation |
| `get_local_wage_map` | One state's filings and median wages by county, city and ZIP code |

### OFLC prevailing wage levels

| Tool | Description |
|---|---|
| `search_occupations` | Find SOC codes by code or title words |
| `suggest_occupations_for_job_title` | SOC codes employers used for a job title on recent H-1B LCAs |
| `search_wage_places` | Find a ZIP code, county or OFLC wage area to look up |
| `get_prevailing_wage_levels` | Levels I–IV (ALC and ACWIA/EDC) for an occupation and place; which level a salary meets, now and under LaborLens's estimate of the 2027 thresholds |
| `compare_wage_areas` | An occupation's Levels I–IV in every wage area, optionally by state or against a salary |
| `get_employer_h1b_pay` | An employer's recent certified H-1B offers for an occupation: wage percentiles and levels |
| `get_case_wage_context` | A case's prevailing and offered wages against the OFLC levels |

### USCIS data and the H-1B lottery

| Tool | Description |
|---|---|
| `get_uscis_h1b_approvals` | H-1B petition approvals and denials (initial and continuing) by year, state, industry |
| `list_uscis_h1b_petitioners` | Rank petitioners by approvals, denials or denial rate, or count those matching |
| `compare_uscis_h1b_petitioners` | Up to 4 petitioners' yearly approvals and denials |
| `get_uscis_h1b_breakdown` | Approvals and denials per state or per industry over a year range |
| `get_i140_statistics` | I-140 receipts, approvals, denials and pending by quarter, state, country and category |
| `get_h1b_lottery_results` | Registrations, selections and selection rates for each cap year |
| `estimate_h1b_lottery_odds` | LaborLens's estimate of next year's selection chance by wage level and U.S. master's, including at the estimated 2027 level |

### Processing times and green cards

| Tool | Description |
|---|---|
| `get_processing_times` | PERM and PWD processing times from DOL's FLAG page and disclosure files, with an estimate for a filing date |
| `get_visa_bulletin` | Employment-based Visa Bulletin cutoffs by category and country, and a green card timeline for a priority date |

The three case searches accept the same filters: employer name prefix (`company`), exact reported name (`employer`), employer identity (`employer_group`, the `groupId` from `search_employers` — covers every spelling and former name), employer `location`, `worksite` / `worksite_state`, `case_number`, `job_title`, decision/determination year, `received_year`, plus `sort` and pagination. By default results return immediately with `hasNextPage`; pass `exact_total: true` for `totalCount`.

## Requirements

- Python 3.15+
- [uv](https://docs.astral.sh/uv/)
- `mcp` Python SDK 2.x (uses `MCPServer`, formerly `FastMCP`)

## Setup

```bash
git clone https://github.com/blueandhack/LaborLens-MCP
cd LaborLens-MCP
uv sync
```

## Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "laborlens": {
      "command": "/opt/homebrew/bin/uv",
      "args": ["run", "--directory", "/path/to/LaborLens-MCP", "python", "server.py"],
      "env": {
        "LABORLENS_URL": "https://laborlens.fyi"
      }
    }
  }
}
```

Restart Claude Desktop after saving.

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LABORLENS_URL` | `https://laborlens.fyi` | Base URL of the LaborLens API |

## Data Source

Case data comes from the [U.S. Department of Labor](https://www.dol.gov/agencies/eta/foreign-labor/performance) OFLC Performance Data disclosure files; wage levels from the [OFLC wage tables](https://flag.dol.gov/wage-data/wage-data-downloads); processing times from DOL's [FLAG processing times](https://flag.dol.gov/processingtimes) page; Visa Bulletin cutoffs as [USCIS](https://www.uscis.gov/green-card/green-card-processes-and-procedures/visa-availability-priority-dates/adjustment-of-status-filing-charts-from-the-visa-bulletin) lists them; H-1B approvals, I-140 statistics and lottery results from [USCIS](https://www.uscis.gov/tools/reports-and-studies). The lottery odds, the 2027 wage threshold estimates, processing-time estimates and green card timelines are LaborLens's own readings of these figures, not official numbers.
