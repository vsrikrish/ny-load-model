"""
Historical NYISO zonal load: download and preparation.

The source is NYISO's integrated real-time actual load (palIntegrated), one zip per month of daily CSV files, at
https://mis.nyiso.com/public/csv/palIntegrated/<YYYYMM01>palIntegrated_csv.zip. Each row is one zone and one hour,
stamped in local time with a "Time Zone" column (EST or EDT), which this module uses to convert to UTC. In 2004 and
2005 New York City and Long Island are reported as one zone, N.Y.C._LONGIL, split here 2.5:1 into J and K as
acorn-julia's 01_nyiso_load.py does.
"""
module NYISO

using CSV, DataFrames, Dates, Downloads, Statistics, ZipArchives
using ..NYLoadModel: MISSING_STRINGS, ZONES, complete_hours, wide

const URL = "https://mis.nyiso.com/public/csv/palIntegrated/{stamp}palIntegrated_csv.zip"
const NAMES = Dict("WEST" => "A", "GENESE" => "B", "CENTRL" => "C", "NORTH" => "D", "MHK VL" => "E",
                   "CAPITL" => "F", "HUD VL" => "G", "MILLWD" => "H", "DUNWOD" => "I", "N.Y.C." => "J",
                   "LONGIL" => "K")
const COMBINED = "N.Y.C._LONGIL"
const SPLIT = ["J" => 2.5 / 3.5, "K" => 1.0 / 3.5]

month_stamps(first_year, last_year) = ["$(y)$(lpad(m, 2, '0'))01" for y in first_year:last_year for m in 1:12]
file_name(stamp) = "$(stamp)palIntegrated_csv.zip"
url(stamp) = replace(URL, "{stamp}" => stamp)

"""
    download(first_year, last_year, zip_dir; verbose=true)

Download the monthly zips to `zip_dir` (each already there is kept), and return their paths.
"""
function download(first_year::Integer, last_year::Integer, zip_dir::AbstractString; verbose::Bool=true)
    mkpath(zip_dir)
    paths = String[]
    for stamp in month_stamps(first_year, last_year)
        p = joinpath(zip_dir, file_name(stamp))
        if !isfile(p)
            verbose && println("downloading $(basename(p))")
            part = p * ".part"
            Downloads.download(url(stamp), part)
            zip_test(ZipReader(read(part)))
            mv(part, p)
        end
        push!(paths, p)
    end
    return paths
end

"""One month's zip as one table: the daily CSV files, in name order."""
function read_month(path::AbstractString)
    z = ZipReader(read(path))
    types = Dict("Time Stamp" => String, "Time Zone" => String, "Name" => String)
    frames = [CSV.read(zip_readentry(z, name), DataFrame; types, missingstring=MISSING_STRINGS)
              for name in sort(zip_names(z))]
    return vcat(frames...; cols=:union)
end

"""
    prepare(zip_dir, first_year, last_year; max_interp_hours=3)

Hourly load (MW) by zone in UTC: a `time` column and columns A-K. Up to `max_interp_hours` hours of each gap are
filled by linear interpolation (the first ones, if the gap is longer); the rest stay missing (NaN).
"""
function prepare(zip_dir::AbstractString, first_year::Integer, last_year::Integer; max_interp_hours::Integer=3)
    d = vcat([read_month(joinpath(zip_dir, file_name(s))) for s in month_stamps(first_year, last_year)]...;
             cols=:union)
    local_time = DateTime.(d[!, "Time Stamp"], dateformat"mm/dd/yyyy HH:MM:SS")
    offset = [strip(z) == "EDT" ? Hour(4) : Hour(5) for z in d[!, "Time Zone"]]
    load = [ismissing(x) ? missing : Float64(x) for x in d[!, "Integrated Load"]]
    utc = local_time .+ offset
    parts = DataFrame[]
    keep = haskey.(Ref(NAMES), d.Name)
    push!(parts, DataFrame("time" => utc[keep], "zone" => [NAMES[n] for n in d.Name[keep]], "load" => load[keep]))
    comb = d.Name .== COMBINED
    for (z, f) in SPLIT
        push!(parts, DataFrame("time" => utc[comb], "zone" => fill(z, count(comb)), "load" => load[comb] .* f))
    end
    long = vcat(parts...)
    return complete_hours(wide(long, "load"; combine=mean, columns=ZONES); max_interp_hours)
end

end
