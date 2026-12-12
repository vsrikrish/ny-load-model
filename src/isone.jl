"""
Historical ISO-NE zonal load: download and preparation.

The source is ISO New England's SMD hourly data, one workbook per year, with a sheet for each of the eight load zones
and one for the system. Each sheet has one row per local date and hour ending (1-24) in Eastern prevailing time. The
load is the real-time demand column (DEMAND to 2015, RT_Demand from 2016), which the 2019 workbook's Notes sheet
defines as "Non-PTF Demand for wholesale market settlement from revenue quality metering ... the sum of
non-dispatchable load assets, station service load assets, and unmetered load assets. Starting on June 1, 2018, this
total also includes the grossed up demand response value." The eight zones sum to the system sheet's demand in every
year 2003-2019.

Every day has 24 rows, including the two DST days. Hour ending 2 matches no clock hour in spring and two in fall: in
2003-2015 it is 0 on the spring day and the sum of the two repeated hours on the fall day; from 2016 it is
interpolated in spring and averaged in fall. `prepare` drops hour ending 2 on both days. In spring the other 23 rows
cover the day; in fall the two clock hours it combined are interpolated from hours ending 1 and 3.

The 2003 file starts on 1 March 2003. The sheets for SEMA, WCMA and NEMA are named SEMASS, WCMASS and NEMASSBOST
before 2016; this module uses the later names. `read_year` reads the .xlsx workbooks (2017-2019). It checks a file's
first four bytes for the zip signature and stops with an error on any other file, such as the legacy .xls workbooks
(2003-2016), which the Python package's `isone` module reads.
"""
module ISONE

using DataFrames, Dates, Downloads, TimeZones, XLSX
using ..NYLoadModel: complete_hours, wide

const ZONES = ["ME", "NH", "VT", "CT", "RI", "SEMA", "WCMA", "NEMA"]
const OLD_NAMES = Dict("SEMASS" => "SEMA", "WCMASS" => "WCMA", "NEMASSBOST" => "NEMA")
const TIMEZONE = "America/New_York"
const BASE = "https://www.iso-ne.com/static-assets/documents/"
# where each year's workbook is posted (from ISO Express's zonal information list, 2026-12-09)
const PATHS = merge(Dict(y => "markets/hstdata/znl_info/hourly/$(y)_smd_hourly.xls" for y in 2003:2013),
                    Dict(2014 => "2015/05/2014_smd_hourly.xls",
                         2015 => "2015/02/smd_hourly.xls",
                         2016 => "2016/02/smd_hourly.xls",
                         2017 => "2017/02/2017_smd_hourly.xlsx",
                         2018 => "2018/02/2018_smd_hourly.xlsx",
                         2019 => "2019/02/2019_smd_hourly.xlsx"))

file_name(year::Integer) = "$(year)_smd_hourly.$(last(split(PATHS[year], '.')))"

"""
    download(first_year, last_year, out_dir; verbose=true)

Download the yearly workbooks to `out_dir` (a file already in `out_dir` is not downloaded again), and return their
paths.
"""
function download(first_year::Integer, last_year::Integer, out_dir::AbstractString; verbose::Bool=true)
    missing_years = [y for y in first_year:last_year if !haskey(PATHS, y)]
    isempty(missing_years) || throw(ArgumentError("no ISO-NE SMD hourly file listed for $missing_years " *
                                                  "(have $(minimum(keys(PATHS)))-$(maximum(keys(PATHS))))"))
    mkpath(out_dir)
    paths = String[]
    for year in first_year:last_year
        p = joinpath(out_dir, file_name(year))
        if !isfile(p)
            verbose && println("downloading $(basename(p))")
            Downloads.download(BASE * PATHS[year], p * ".part")
            mv(p * ".part", p)
        end
        push!(paths, p)
    end
    return paths
end

as_date(x::Date) = x
as_date(x::DateTime) = Date(x)
as_date(x::AbstractString) = occursin('/', x) ? Date(strip(x)[1:10], dateformat"mm/dd/yyyy") : Date(strip(x)[1:10])
as_int(x::Real) = Int(x)
as_int(x::AbstractString) = parse(Int, strip(x))
as_float(x::Real) = Float64(x)
as_float(x) = (v = x isa AbstractString ? tryparse(Float64, strip(x)) : nothing; v === nothing ? NaN : v)

"""
    read_year(path)

One workbook as a long table: date, hour_ending, zone, load (MW).
"""
function read_year(path::AbstractString)
    magic = open(io -> read(io, 4), path)
    magic == UInt8['P', 'K', 3, 4] ||
        throw(ArgumentError("$path is not an .xlsx workbook (a zip file); this package does not read the legacy " *
                            ".xls workbooks (2003-2016), which the Python package's isone module reads"))
    xf = XLSX.readxlsx(path)
    frames = DataFrame[]
    for sheet in XLSX.sheetnames(xf)
        zone = get(OLD_NAMES, strip(sheet), strip(sheet))
        zone in ZONES || continue
        df = DataFrame(XLSX.gettable(xf[sheet]))
        cols = names(df)
        load_col = cols[findfirst(c -> uppercase(c) in ("RT_DEMAND", "DEMAND"), cols)]
        push!(frames, DataFrame("date" => as_date.(df[!, 1]), "hour_ending" => as_int.(df[!, 2]),
                                "zone" => zone, "load" => as_float.(coalesce.(df[!, load_col], NaN))))
    end
    found = Set(f.zone[1] for f in frames)
    found == Set(ZONES) || throw(ArgumentError("$path: zones $(sort(setdiff(ZONES, found))) not found"))
    return vcat(frames...)
end

"""UTC time of the local midnight at the start of `d`."""
midnight_utc(d::Date, tz::TimeZone) = DateTime(astimezone(ZonedDateTime(DateTime(d), tz), tz"UTC"))

"""Hours in each local date (23 on the spring DST day, 25 on the fall one, 24 otherwise)."""
day_length(d::Date, tz::TimeZone) = Dates.value(midnight_utc(d + Day(1), tz) - midnight_utc(d, tz)) ÷ 3_600_000

"""
    to_utc(long; timezone=TIMEZONE)

Hour-beginning UTC times (column `time`) for rows labeled by local date and hour ending (1-24), 24 rows per day. On a
DST day the row for hour ending 2 is dropped. Each other row begins (hour ending - 1) hours after local midnight,
plus, from hour ending 3 on a DST day, the day's length minus 24: -1 h in spring (the hour ending 03:00 EDT began at
01:00 EST) and +1 h in fall (after the repeated hour).
"""
function to_utc(long::AbstractDataFrame; timezone::AbstractString=TIMEZONE)
    tz = TimeZone(timezone)
    days = unique(long.date)
    lengths = Dict(d => day_length(d, tz) for d in days)
    midnights = Dict(d => midnight_utc(d, tz) for d in days)
    len = [lengths[d] for d in long.date]
    dst = len .!= 24
    keep = .!(dst .& (long.hour_ending .== 2))
    out = long[keep, :]
    len, dst = len[keep], dst[keep]
    shift = ifelse.(dst .& (out.hour_ending .>= 3), len .- 24, 0)
    out.time = [midnights[d] for d in out.date] .+ Hour.(out.hour_ending .- 1 .+ shift)
    return out
end

"""
    prepare(raw_dir, first_year, last_year; max_interp_hours=3)

Hourly load (MW) by zone in UTC: a `time` column (hour beginning) and columns ZONES. Up to `max_interp_hours` hours of
each gap are filled by linear interpolation (the first ones, if the gap is longer); the rest stay missing (NaN).
"""
function prepare(raw_dir::AbstractString, first_year::Integer, last_year::Integer; max_interp_hours::Integer=3)
    long = to_utc(vcat([read_year(joinpath(raw_dir, file_name(y))) for y in first_year:last_year]...))
    nrow(unique(long, ["time", "zone"])) == nrow(long) ||
        throw(ArgumentError("two rows for one zone and hour after converting to UTC"))
    return complete_hours(wide(long, "load"; columns=ZONES); max_interp_hours)
end

end
