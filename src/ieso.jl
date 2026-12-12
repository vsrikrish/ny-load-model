"""
Historical Ontario (IESO) load: download and preparation.

The sources are IESO's public hourly demand reports, one CSV per year:
- PUB_Demand_<YYYY>.csv (from 1 May 2002): Ontario Demand, which IESO defines as the "loads within Ontario which is
  supplied from the market plus all line losses incurred on the IESO-controlled grid", and Market Demand, which adds
  exports;
- PUB_DemandZonal_<YYYY>.csv (from 1 May 2003): demand in IESO's ten zones, with Ontario Demand, the zones' total and
  that total minus Ontario Demand. The zones do not sum to Ontario Demand (in 2019 the difference averaged 57 MW and
  ranged from -2,772 to +1,713 MW). In 35 hours, all in 2016, every zone reads 0; `prepare` treats those hours as
  missing. The zones' levels shift: Ottawa's mean load drops from 1,264 MW in 2012 to 932 MW in 2013 as East's rises,
  and the two shift again in 2018, likely as load is reassigned between them. Bruce, the zone around the nuclear
  station, is often slightly negative.
Each file has three comment lines starting with a backslash, then one row per date and hour ending (1-24) in Eastern
Standard Time all year, so every day has 24 rows. Load supplied by generators outside IESO's market is not in either
report.

IESO's website terms of use (read 2026-12-09) license the reports for use and reproduction if each copy carries
IESO's copyright notice and a reference to those terms.
"""
module IESO

using CSV, DataFrames, Dates, Downloads
using ..NYLoadModel: MISSING_STRINGS, complete_hours

const URLS = Dict("ontario" => "https://reports-public.ieso.ca/public/Demand/PUB_Demand_{year}.csv",
                  "zonal" => "https://reports-public.ieso.ca/public/DemandZonal/PUB_DemandZonal_{year}.csv")
const FIRST_YEAR = Dict("ontario" => 2002, "zonal" => 2003)
const ZONES = ["Northwest", "Northeast", "Ottawa", "East", "Toronto", "Essa", "Bruce", "Southwest", "Niagara", "West"]
const EST_OFFSET = Hour(5)

url(kind, year) = replace(URLS[kind], "{year}" => string(year))
file_name(kind, year) = last(split(url(kind, year), '/'))

"""
    download(kind, first_year, last_year, out_dir; verbose=true)

Download one report ("ontario" or "zonal") for each year to `out_dir` (a file already in `out_dir` is not downloaded
again), and return their paths.
"""
function download(kind::AbstractString, first_year::Integer, last_year::Integer, out_dir::AbstractString;
                  verbose::Bool=true)
    haskey(URLS, kind) || throw(ArgumentError("kind must be one of $(sort(collect(keys(URLS))))"))
    first_year >= FIRST_YEAR[kind] || throw(ArgumentError("IESO's $kind report starts in $(FIRST_YEAR[kind])"))
    mkpath(out_dir)
    paths = String[]
    for year in first_year:last_year
        p = joinpath(out_dir, file_name(kind, year))
        if !isfile(p)
            verbose && println("downloading $(basename(p))")
            Downloads.download(url(kind, year), p * ".part")
            mv(p * ".part", p)
        end
        push!(paths, p)
    end
    return paths
end

as_float(x::Real) = Float64(x)
as_float(x::AbstractString) = something(tryparse(Float64, strip(x)), NaN)
as_float(::Missing) = NaN

"""
    read_year(path)

One report as a table: `time` (hour-beginning UTC) and the report's load columns.
"""
function read_year(path::AbstractString)
    df = CSV.read(path, DataFrame; comment="\\", stripwhitespace=true, missingstring=MISSING_STRINGS)
    rename!(df, strip.(names(df)))
    hour = [x isa AbstractString ? parse(Int, strip(x)) : Int(x) for x in df.Hour]
    all(h -> 1 <= h <= 24, hour) || throw(ArgumentError("$path: hours outside 1-24"))
    # dates are written 2019-01-01, or 2017/01/01 in the 2017 zonal report
    date = [x isa Date ? x : Date(replace(strip(string(x))[1:10], '/' => '-')) for x in df.Date]
    # hour ending h in EST began at h-1:00 EST, which is 5 hours behind UTC
    out = DataFrame("time" => DateTime.(date) .+ Hour.(hour .- 1) .+ EST_OFFSET)
    for c in names(df)
        c in ("Date", "Hour") && continue
        out[!, c] = as_float.(df[!, c])
    end
    return out
end

"""
    prepare(raw_dir, first_year, last_year; kind="ontario", max_interp_hours=3)

Hourly load (MW) in UTC: a `time` column (hour beginning), then for kind "ontario" one column, ON (Ontario Demand),
and for "zonal" the ten zones (ZONES). Up to `max_interp_hours` hours of each gap are filled by linear interpolation
(the first ones, if the gap is longer); the rest stay missing (NaN).
"""
function prepare(raw_dir::AbstractString, first_year::Integer, last_year::Integer; kind::AbstractString="ontario",
                 max_interp_hours::Integer=3)
    df = vcat([read_year(joinpath(raw_dir, file_name(kind, y))) for y in first_year:last_year]...; cols=:union)
    allunique(df.time) || throw(ArgumentError("repeated hours across the yearly reports"))
    if kind == "ontario"
        load = DataFrame("time" => df.time, "ON" => df[!, "Ontario Demand"])
    else
        load = select(df, "time", ZONES)
        zero = [all(==(0), r) for r in eachrow(Matrix(load[!, ZONES]))]   # hours in which every zone reads 0
        load[zero, ZONES] .= NaN
    end
    return complete_hours(load; max_interp_hours)
end

end
