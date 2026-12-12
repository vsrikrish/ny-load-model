"""
Historical PJM load by transmission zone: download from Data Miner and preparation.

PJM's terms allow internal use of Data Miner's data only and forbid redistributing it, or anything derived from it,
without a PJM membership (the guide's wording is quoted in docs/design.md). In this repository the files go under
data/, which git ignores. Do not commit them, the networks trained on them or the series those networks predict.

The feed is hrl_load_metered: one row per load area and hour, with the hour's beginning in UTC
(datetime_beginning_utc), a zone label, the load area and the load in MW. A query covers at most 366 days and returns
at most 50,000 rows, so `download` asks for one calendar year (UTC) at a time and pages through it.

The feed's zone labels change over the years. In the 2002-2019 data the load area AE (zone AECO) is labeled AEP in
2002 and CNCT in 2003-2014, DPL is labeled CNCT in 2003-2014, and JC, ME and PN are labeled GPU through 2014 (years in
Eastern time). `prepare` therefore assigns each row to a zone by its load area (LOAD_AREAS) and sums each zone's load
areas. Some load areas are split or renamed. On 1 June 2015 AEP is split into AEPAPT, AEPIMP, AEPKPT and AEPOPT (one
per operating company), PEP into PEPCO and SMECO, and DPL into DPLCO and EASTON. On 1 January 2017 AE is renamed AECO,
and from 1 June 2017 VMEU is reported as a load area of its own. RTO (PJM's total) is left out, and so is OVEC (in PJM
from 1 December 2018), whose data are too short to train on.

The API needs a subscription key from apiportal.pjm.com, read from the environment variable PJM_DATAMINER_KEY and
sent in the Ocp-Apim-Subscription-Key header; this module neither prints it nor writes it to disk.

ZONES lists the zones, named as in neighbor_weights.csv.
"""
module PJM

using CSV, DataFrames, Dates, Downloads, JSON, URIs
using ..NYLoadModel: MISSING_STRINGS, complete_hours, utc, wide

const API = "https://api.pjm.com/api/v1/hrl_load_metered"
const KEY_VARIABLE = "PJM_DATAMINER_KEY"
const FIELDS = ["datetime_beginning_utc", "zone", "load_area", "mw", "is_verified"]
const ROWS_PER_PAGE = 50_000
const LOAD_AREAS = Dict("AE" => "AECO", "AECO" => "AECO", "VMEU" => "AECO", "BC" => "BGE", "DPL" => "DPL",
                        "DPLCO" => "DPL", "EASTON" => "DPL", "JC" => "JCPL", "PE" => "PECO", "PEP" => "PEPCO",
                        "PEPCO" => "PEPCO", "SMECO" => "PEPCO", "PS" => "PSEG", "RECO" => "RECO", "ME" => "METED",
                        "PN" => "PENELEC", "PLCO" => "PPL", "UGI" => "PPL", "OE" => "ATSI", "PAPWR" => "ATSI",
                        "AP" => "APS", "CE" => "COMED", "DOM" => "DOM", "AEP" => "AEP", "AEPAPT" => "AEP",
                        "AEPIMP" => "AEP", "AEPKPT" => "AEP", "AEPOPT" => "AEP", "DAY" => "DAY", "DEOK" => "DEOK",
                        "DUQ" => "DUQ", "EKPC" => "EKPC")
const LEFT_OUT = Set(["RTO", "OVEC"])
const ZONES = ["AECO", "BGE", "DPL", "JCPL", "PECO", "PEPCO", "PSEG", "RECO", "METED", "PENELEC", "PPL", "ATSI", "APS",
               "COMED", "DOM", "AEP", "DAY", "DEOK", "DUQ", "EKPC"]

function api_key()
    key = strip(get(ENV, KEY_VARIABLE, ""))
    isempty(key) && error("set the environment variable $KEY_VARIABLE to a Data Miner API key (apiportal.pjm.com)")
    return key
end

"""Seconds to wait: Retry-After when it is a number of seconds, otherwise 30 s more after each attempt."""
function retry_seconds(header, attempt::Integer)
    s = header === nothing ? nothing : tryparse(Int, strip(header))
    return s === nothing ? 30 * (attempt + 1) : max(1, s)
end

"""
    fetch_page(params, key; retries=5)

One page of hrl_load_metered as parsed JSON. When PJM returns status 429 (too many requests) or a 5xx error, waits
(the Retry-After seconds, or 30 s more after each attempt) and retries, up to `retries` times.
"""
function fetch_page(params::AbstractDict, key::AbstractString; retries::Integer=5)
    url = API * "?" * escapeuri(params)
    headers = ["Ocp-Apim-Subscription-Key" => key, "Accept" => "application/json"]
    for attempt in 0:retries
        body = IOBuffer()
        r = Downloads.request(url; headers, output=body, throw=false, timeout=300)
        r isa Downloads.RequestError && throw(r)
        200 <= r.status < 300 && return JSON.parse(String(take!(body)))
        if attempt == retries || !(r.status == 429 || r.status >= 500)
            error("Data Miner returned HTTP status $(r.status)")
        end
        retry_after = nothing
        for (k, v) in r.headers
            lowercase(k) == "retry-after" && (retry_after = v)
        end
        sleep(retry_seconds(retry_after, attempt))
    end
    error("unreachable")
end

year_params(year, start_row, rows_per_page=ROWS_PER_PAGE) =
    Dict("rowCount" => rows_per_page, "startRow" => start_row, "fields" => join(FIELDS, ","),
         "datetime_beginning_utc" => "$year-01-01 00:00 to $year-12-31 23:59", "sort" => "datetime_beginning_utc",
         "order" => "asc")

"""
    fetch_year(year, key; pause=10.0, fetch=fetch_page, log=println, rows_per_page=ROWS_PER_PAGE)

Every row of one UTC calendar year, page by page, `pause` seconds apart.
"""
function fetch_year(year::Integer, key::AbstractString; pause::Real=10.0, fetch=fetch_page, log=println,
                    rows_per_page::Integer=ROWS_PER_PAGE)
    rows, start, total = Any[], 1, nothing
    while true
        page = fetch(year_params(year, start, rows_per_page), key)
        items = page["items"]
        append!(rows, items)
        total = get(page, "totalRows", nothing)
        log("  $year: rows $start-$(start + length(items) - 1)" * (total === nothing ? "" : " of $total"))
        (length(items) < rows_per_page || (total !== nothing && length(rows) >= total)) && break
        start += rows_per_page
        sleep(pause)
    end
    total === nothing || length(rows) == total || error("$year: got $(length(rows)) rows, PJM reported $total")
    return DataFrame([f => [r[f] for r in rows] for f in FIELDS])
end

file_name(year::Integer) = "hrl_load_metered_$year.csv"

"""
    download(first_year, last_year, out_dir; pause=10.0, fetch=fetch_page, verbose=true)

Download each year to `out_dir` as hrl_load_metered_<year>.csv (a file already in `out_dir` is not downloaded again,
so the key is needed only when a year is missing), and return their paths.
"""
function download(first_year::Integer, last_year::Integer, out_dir::AbstractString; pause::Real=10.0,
                  fetch=fetch_page, verbose::Bool=true)
    log = verbose ? println : (_ -> nothing)
    mkpath(out_dir)
    paths = String[]
    for year in first_year:last_year
        p = joinpath(out_dir, file_name(year))
        if !isfile(p)
            log("downloading $(basename(p))")
            CSV.write(p * ".part", fetch_year(year, api_key(); pause, fetch, log))
            mv(p * ".part", p)
            sleep(pause)
        end
        push!(paths, p)
    end
    return paths
end

"""One year's rows, with `time` as UTC hour beginnings."""
function read_year(path::AbstractString)
    df = CSV.read(path, DataFrame; types=Dict("zone" => String, "load_area" => String,
                                              "datetime_beginning_utc" => String),
                  missingstring=MISSING_STRINGS)
    df.time = utc.(df.datetime_beginning_utc)
    return df
end

"""
    prepare(raw_dir, first_year, last_year; max_interp_hours=3)

Hourly load (MW) by zone in UTC: a `time` column (hour beginning), then a column for each zone of ZONES that the files
have, in ZONES' order.

A zone's load is the sum of its load areas' rows (LOAD_AREAS). A zone-hour of 0 MW or less is treated as missing; in
the 2002-2019 data these are APS's hours until 1 April 2002 and RECO's until 1 March 2002 (Eastern time), before they
joined PJM, and ATSI's first hour, 00:00 Eastern time on 1 June 2011. A zone's hours before its first positive load,
including those before it joined PJM, are missing. Inside a zone's series, up to `max_interp_hours` hours of each gap
are filled by linear interpolation (the first ones, if the gap is longer); the rest stay missing (NaN). An unknown
load area, or a load area reported twice in one hour, is an error.
"""
function prepare(raw_dir::AbstractString, first_year::Integer, last_year::Integer; max_interp_hours::Integer=3)
    df = vcat([read_year(joinpath(raw_dir, file_name(y))) for y in first_year:last_year]...; cols=:union)
    unknown = setdiff(Set(df.load_area), keys(LOAD_AREAS), LEFT_OUT)
    isempty(unknown) || throw(ArgumentError("load areas not in LOAD_AREAS: $(sort(collect(unknown)))"))
    df = df[haskey.(Ref(LOAD_AREAS), df.load_area), :]
    nrow(unique(df, ["time", "load_area"])) == nrow(df) ||
        throw(ArgumentError("a load area is reported twice in the same hour"))
    long = DataFrame("time" => df.time, "zone" => [LOAD_AREAS[a] for a in df.load_area],
                     "mw" => [ismissing(x) ? missing : Float64(x) for x in df.mw])
    load = wide(long, "mw"; combine=sum, columns=ZONES)
    for z in names(load)[2:end]
        load[!, z] = [ismissing(x) || !(x > 0) ? NaN : x for x in load[!, z]]
    end
    return complete_hours(load; max_interp_hours)
end

end
