"""
PJM's hourly total load from FERC Form 714: download and preparation.

FERC Form 714 (Annual Electric Balancing Authority Area and Planning Area Report) includes each planning area's hourly
demand. FERC publishes the filings; Catalyst Cooperative's Public Utility Data Liberation project (PUDL) publishes their
hourly demand as one table, `out_ferc714__hourly_planning_area_demand`, under the Creative Commons Attribution 4.0
license, which requires attribution. `download` fetches that table from PUDL's release v2026.12.0 (161 MB), and
`prepare` takes PJM's rows (FERC respondent 230, PJM Interconnection, LLC) and their `demand_reported_mwh`.

PUDL converts each hour to UTC as Eastern Standard Time. PUDL's hours are right through 2015, but from 2016 PJM's hours
are in prevailing Eastern time, so in daylight saving time PUDL's hours are one hour late: in July 2016 and July 2017
they match EIA-930's PJM demand, which EIA gives in UTC, best when moved one hour earlier, and in January 2017 as they
are. `prepare` therefore reads the 2016 and later hours as prevailing Eastern time. On the day the clocks go forward,
the row for 02:00, which prevailing time does not have, is dropped. On the day they go back, the row for 01:00, which
prevailing time has twice, is dropped, and the two UTC hours it could belong to are interpolated. Read this way, the
series matches PJM's own metered load by transmission zone (`PJM`, checked inside the lab), apart from May 2018 and
OVEC's load from 1 December 2018, when OVEC joined PJM. In January to May 2015 the monthly totals are 6% to 21% below
the same months of 2014 and 2016, and October 2015 is also low, so 2015 should not be used.
"""
module FERC714

using DataFrames, Dates, Downloads, Parquet2, TimeZones
using ..NYLoadModel: complete_hours

const PUDL_VERSION = "v2026.12.0"
const TABLE = "out_ferc714__hourly_planning_area_demand"
const URL = "https://s3.us-west-2.amazonaws.com/pudl.catalyst.coop/$PUDL_VERSION/$TABLE.parquet"
const PJM_RESPONDENT = 230           # respondent_id_ferc714_csv: PJM Interconnection, LLC
const PREVAILING_FROM = 2016         # first year whose hours are in prevailing Eastern time
const EASTERN = "America/New_York"
const EST_OFFSET = Hour(5)

file_name() = "$TABLE.parquet"

"""
    download(out_dir; verbose=true)

Download PUDL's table to `out_dir` (not downloaded again if it is already there), and return its path.
"""
function download(out_dir::AbstractString; verbose::Bool=true)
    mkpath(out_dir)
    p = joinpath(out_dir, file_name())
    if !isfile(p)
        verbose && println("downloading $(basename(p)) from PUDL $PUDL_VERSION")
        Downloads.download(URL, p * ".part")
        mv(p * ".part", p)
    end
    return p
end

"""
    to_utc(pudl_utc)

UTC hour beginnings for PJM's rows: PUDL's time through 2015; from 2016, the clock time PUDL read as Eastern Standard
Time (its UTC minus 5 hours), read instead as prevailing Eastern time. Hours that prevailing time does not have, or has
twice, become `missing`.
"""
function to_utc(pudl_utc::AbstractVector{DateTime})
    tz = TimeZone(EASTERN)
    return map(pudl_utc) do t
        clock = t - EST_OFFSET
        year(clock) >= PREVAILING_FROM || return t
        readings = collect(TimeZones.interpret(clock, tz, TimeZones.Local))
        length(readings) == 1 ? DateTime(astimezone(only(readings), tz"UTC")) : missing
    end
end

"""
    prepare(raw_dir, first_year, last_year; max_interp_hours=3)

PJM's hourly load (MW) in UTC: a `time` column (hour beginning) and one column, PJM. A load of 0 MW or less is treated
as missing. Inside the series, up to `max_interp_hours` hours of each gap are filled by linear interpolation (the first
ones, if the gap is longer); the rest stay missing (NaN).
"""
function prepare(raw_dir::AbstractString, first_year::Integer, last_year::Integer; max_interp_hours::Integer=3)
    ds = Parquet2.Dataset(joinpath(raw_dir, file_name()))
    df = DataFrame(ds; copycols=false)
    rows = findall(isequal(PJM_RESPONDENT), df.respondent_id_ferc714_csv)
    isempty(rows) && throw(ArgumentError("no rows for FERC respondent $PJM_RESPONDENT (PJM)"))
    time = to_utc(DateTime.(df.datetime_utc[rows]))
    load = [ismissing(x) ? NaN : Float64(x) for x in df.demand_reported_mwh[rows]]
    keep = .!ismissing.(time)
    out = DataFrame("time" => DateTime.(time[keep]), "PJM" => load[keep])
    allunique(out.time) || throw(ArgumentError("PJM's FERC 714 series has repeated hours"))
    sort!(out, "time")
    out = out[first_year .<= year.(out.time) .<= last_year, :]
    out.PJM = [x > 0 ? x : NaN for x in out.PJM]
    return complete_hours(out; max_interp_hours)
end

end
