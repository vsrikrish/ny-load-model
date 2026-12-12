# Zonal temperature: reading it and deriving the inputs the networks use.
#
# The zonal temperatures come from acorn-julia, whose `climate_utils.tgw_to_zones` averages the TGW (IM3 Thermodynamic
# Global Warming) 2 m air temperature over each NYISO load zone, weighting grid cells by their area inside the zone,
# and whose 01_baseline notebook writes one file per TGW experiment, `zonal_T2C_<experiment>.csv` (columns: zone, time
# in UTC, T2C in degrees C). This package reads those files; extracting them from TGW stays in acorn-julia.
#
# For the neighboring regions, scripts/hopper/extract_tgw_cells.py extracts TGW's temperature at the grid cells in the
# packaged table `neighbor_weights.csv`, and `zone_temperature` averages them into each load zone's temperature with the
# table's population weights. PJM's network models PJM's total load, so its temperature is the population-weighted
# mean over all 20 transmission zones (`read_neighbor_weights("PJM")`).
#
# A time series is a DataFrame whose first column, `time`, holds UTC `DateTime`s, one row per hour.

const PREVIOUS_HOURS = 24
# one temperature for a network of several GenX zones' total load
const POOLED = Dict("PJM" => ["PJM_East", "PJM_Rest"])
const DATA_DIR = joinpath(@__DIR__, "ny_load_model", "data")

"""Read a .parquet or .csv file into a DataFrame; columns with no missing values get a type without `Missing`."""
function read_table(path)
    df = endswith(lowercase(path), ".parquet") ? DataFrame(Parquet2.Dataset(path); copycols=true) :
         CSV.read(path, DataFrame)
    return disallowmissing!(df; error=false)
end

"""Write `df` to a .parquet (zstd-compressed) or .csv file, making its directory if needed, and return the path. In a
CSV file, times are written as 2019-01-01 05:00:00, with no offset."""
function write_table(path::AbstractString, df::AbstractDataFrame)
    mkpath(dirname(abspath(path)))
    if endswith(lowercase(path), ".parquet")
        Parquet2.writefile(path, df; compression_codec=Dict(c => :zstd for c in names(df)))
    else
        CSV.write(path, df; dateformat="yyyy-mm-dd HH:MM:SS")
    end
    return path
end

const OFFSET_RE = r"(Z|[+-]\d\d:?\d\d)$"

"""A time as a UTC `DateTime`. A `DateTime`, a `Date` (at 00:00) and a string with no offset are taken as UTC; a
`ZonedDateTime` and a string ending in an offset (`Z`, `+00:00`, `-0500`) are converted. Other date-time types are
taken as UTC too, such as the `Durations.Timestamp` that CSV.jl 1.3 makes of a time with no offset
(1980-01-01T00:00:00)."""
utc(t::DateTime) = t
utc(t::ZonedDateTime) = DateTime(astimezone(t, tz"UTC"))
utc(t::Dates.AbstractDateTime) = DateTime(t)
utc(t::Date) = DateTime(t)
function utc(s::AbstractString)
    s = replace(strip(s), 'T' => ' ')
    offset = Minute(0)
    m = match(OFFSET_RE, s)
    if m !== nothing
        o = m.captures[1]
        if o != "Z"
            digits = replace(o[2:end], ":" => "")
            offset = Minute((o[1] == '-' ? -1 : 1) * (60 * parse(Int, digits[1:2]) + parse(Int, digits[3:4])))
        end
        s = s[1:(m.offset - 1)]
    end
    fmt = length(s) == 10 ? dateformat"yyyy-mm-dd" : length(s) == 16 ? dateformat"yyyy-mm-dd HH:MM" :
          dateformat"yyyy-mm-dd HH:MM:SS"
    t = length(s) > 19 ? DateTime(s[1:19], fmt) + Millisecond(round(Int, 1000 * parse(Float64, "0" * s[20:end]))) :
        DateTime(s, fmt)
    return t - offset
end

"""
    read_zonal_temperature(path; var="T2C", zones=ZONES)

Hourly temperature by zone as a wide frame: a `time` column (UTC) and one column per zone in `zones` (by default
NYISO's A-K), sorted by time. Reads acorn-julia's long format (columns `zone` or `ZONE`, `time`, and `var`) or a wide
table (times in a `time` column, or else in the first column, and one column per zone), as .csv or .parquet.
"""
function read_zonal_temperature(path; var::AbstractString="T2C", zones=ZONES)
    df = read_table(path)
    cols = Dict(lowercase(c) => c for c in names(df))
    if haskey(cols, "zone") && var in names(df)
        long = DataFrame("time" => utc.(df[!, get(cols, "time", "time")]), "zone" => string.(df[!, cols["zone"]]),
                         "value" => Float64.(df[!, var]))
        g = combine(groupby(long, ["time", "zone"]), "value" => mean => "value")
        wide = unstack(g, "time", "zone", "value")
    else
        tcol = get(cols, "time", names(df)[1])
        wide = rename(df, tcol => "time")
        wide.time = utc.(wide.time)
    end
    missing_zones = [z for z in zones if !(z in names(wide))]
    isempty(missing_zones) || throw(ArgumentError("$path: no temperature for zones $missing_zones"))
    out = select(wide, "time", (z => (x -> Float64.(coalesce.(x, NaN))) => z for z in zones)...)
    return sort!(out, "time")
end

"""Fill, in place, the first `limit` values of each run of NaNs that has a value on both sides, by linear
interpolation between the values on either side (pandas' `interpolate(limit=limit, limit_area="inside")`)."""
function interpolate_inside!(x::AbstractVector{Float64}, limit::Integer)
    n = length(x)
    i = 1
    while i <= n
        if isnan(x[i])
            j = i
            while j <= n && isnan(x[j])
                j += 1
            end
            if i > 1 && j <= n                                  # a value before (i - 1) and after (j)
                a, b, len = x[i - 1], x[j], j - i + 1
                for k in i:min(j - 1, i + limit - 1)
                    x[k] = a + (b - a) * (k - i + 1) / len
                end
            end
            i = j
        else
            i += 1
        end
    end
    return x
end

"""Mean over the non-NaN values, or NaN if there are none."""
function nanmean(v)
    s, c = 0.0, 0
    for x in v
        isnan(x) || (s += x; c += 1)
    end
    return c == 0 ? NaN : s / c
end

"""
    fill_gaps(temp; max_interp_hours=6)

Fill missing hours: gaps of up to `max_interp_hours` by linear interpolation; longer ones from the other zones' mean
plus this zone's mean offset from it in the same calendar month. Meant for station records, which have outages;
gridded model output such as TGW has no gaps.
"""
function fill_gaps(temp::AbstractDataFrame; max_interp_hours::Integer=6)
    times = collect(minimum(temp.time):Hour(1):maximum(temp.time))
    out = leftjoin(DataFrame("time" => times), temp; on="time")
    sort!(out, "time")
    zones = [n for n in names(temp) if n != "time"]
    for z in zones
        out[!, z] = interpolate_inside!(Float64.(coalesce.(out[!, z], NaN)), max_interp_hours)
    end
    X = Matrix{Float64}(out[!, zones])
    months = month.(out.time)
    for j in eachindex(zones)
        miss = isnan.(view(X, :, j))
        any(miss) || continue
        others = [nanmean(X[r, k] for k in eachindex(zones) if k != j) for r in axes(X, 1)]
        diff = X[:, j] .- others
        offset = Dict(m => nanmean(diff[months .== m]) for m in unique(months))
        for r in findall(miss)
            X[r, j] = others[r] + offset[months[r]]
        end
    end
    out[!, zones] = X
    return out
end

"""
    previous_mean(temp; hours=PREVIOUS_HOURS)

Mean of the previous `hours` rows (not including the current one), column by column, skipping NaNs. A row with no
non-NaN value in the previous `hours` rows (the first row, for one) takes its own value; the others average what
there is.
"""
function previous_mean(temp::AbstractDataFrame; hours::Integer=PREVIOUS_HOURS)
    out = DataFrame()
    "time" in names(temp) && (out.time = temp.time)
    for z in names(temp)
        z == "time" && continue
        x = Float64.(coalesce.(temp[!, z], NaN))
        prev = similar(x)
        for i in eachindex(x)
            m = i > 1 ? nanmean(view(x, max(1, i - hours):(i - 1))) : NaN
            prev[i] = isnan(m) ? x[i] : m
        end
        out[!, z] = prev
    end
    return out
end

"""`T2C_<zone>` and `T24_<zone>` (previous-24-hour mean) for each zone, after the `time` column."""
function temperature_inputs(temp::AbstractDataFrame; zones=ZONES)
    prev = previous_mean(select(temp, collect(zones)))
    out = DataFrame("time" => temp.time)
    for z in zones
        out[!, "T2C_$z"] = Float64.(temp[!, z])
    end
    for z in zones
        out[!, "T24_$z"] = prev[!, z]
    end
    return out
end

"""Weighted mean over zones (weights normalized to sum to 1); zones missing from `weights` get weight 0."""
function weighted(temp::AbstractDataFrame, weights::AbstractDict)
    zones = [n for n in names(temp) if n != "time"]
    w = [Float64(get(weights, z, 0.0)) for z in zones]
    sum(w) > 0 || throw(ArgumentError("weights sum to zero"))
    return Matrix{Float64}(temp[!, zones]) * (w ./ sum(w))
end

"""
    read_neighbor_weights(genx_zone=nothing)

The packaged population weights for the neighbors' zone temperatures (scripts/make_neighbor_weights.py), for every
GenX zone or for one of NENG_Rest, PJM_East, PJM_Rest and IESO. "PJM" gives the rows of PJM_East and PJM_Rest with
their zone set to PJM, so that `zone_temperature` averages all 20 transmission zones by population into one
temperature, for the network of PJM's total load.
"""
function read_neighbor_weights(genx_zone::Union{Nothing, AbstractString}=nothing)
    w = CSV.read(joinpath(DATA_DIR, "neighbor_weights.csv"), DataFrame; types=Dict(:unit => String))
    genx_zone === nothing && return w
    if haskey(POOLED, genx_zone)
        out = w[in.(w.genx_zone, Ref(POOLED[genx_zone])), :]
        out.zone .= genx_zone
        return out
    end
    genx_zone in w.genx_zone ||
        throw(ArgumentError("unknown GenX zone $(repr(genx_zone)); the table has $(sort(unique(w.genx_zone)))"))
    return w[w.genx_zone .== genx_zone, :]
end

cell_name(x, y) = "x$(x)_y$(y)"

"""
    zone_temperature(cells, weights)

Each zone's temperature: the mean of the temperatures at the cells of the zone's rows in `weights`, weighted by their
`weight` column (rows that share a cell add their weights). `cells` has a `time` column and one column per cell,
named `x<x>_y<y>` (the output of scripts/hopper/extract_tgw_cells.py); `weights` has columns zone, x, y and weight
(`read_neighbor_weights`). Returns `time` and one column per zone, in the order the zones first appear in `weights`.
"""
function zone_temperature(cells::AbstractDataFrame, weights::AbstractDataFrame)
    cellcol = cell_name.(weights.x, weights.y)
    missing_cells = sort(setdiff(unique(cellcol), names(cells)))
    isempty(missing_cells) ||
        throw(ArgumentError("no temperature for $(length(missing_cells)) cells, e.g. $(first(missing_cells, 3))"))
    out = DataFrame("time" => cells.time)
    for zone in unique(weights.zone)
        rows = weights.zone .== zone
        by_cell = Dict{String, Float64}()
        for (c, wt) in zip(cellcol[rows], weights.weight[rows])
            by_cell[c] = get(by_cell, c, 0.0) + wt
        end
        cs = sort(collect(keys(by_cell)))
        w = [by_cell[c] for c in cs]
        out[!, zone] = Matrix{Float64}(cells[!, cs]) * (w ./ sum(w))
    end
    return out
end

"""
    region_temperature(zone_temp, genx_zone)

One temperature for a GenX zone, or for "PJM" (PJM_East and PJM_Rest together), from its zones' temperatures
(`zone_temperature`'s output for every zone in neighbor_weights.csv): the mean of the zones' temperatures weighted by
each zone's total weight in the table. This equals the single column `zone_temperature` gives with
`read_neighbor_weights(genx_zone)` for "PJM", since both are the population-weighted mean over the same rows.
Returns a frame with `time` and one column named by the value of `genx_zone` (for example `PJM`).
"""
function region_temperature(zone_temp::AbstractDataFrame, genx_zone::AbstractString)
    w = read_neighbor_weights()
    members = get(POOLED, genx_zone, [genx_zone])
    issubset(members, w.genx_zone) || throw(ArgumentError("unknown GenX zone $(repr(genx_zone))"))
    sub = w[in.(w.genx_zone, Ref(members)), :]
    by_zone = combine(groupby(sub, "zone"; sort=true), "weight" => sum => "weight")
    missing_zones = sort(setdiff(by_zone.zone, names(zone_temp)))
    isempty(missing_zones) || throw(ArgumentError("no temperature for zones $missing_zones"))
    t = Matrix{Float64}(zone_temp[!, by_zone.zone]) * (by_zone.weight ./ sum(by_zone.weight))
    return DataFrame("time" => zone_temp.time, genx_zone => t)
end

"""Whether `temp` has all 8,760 standard hours of year `y`, with no NaN."""
function has_full_year(temp::AbstractDataFrame, y::Integer)
    rows = (year.(temp.time) .== y)
    standard = rows .& .!((month.(temp.time) .== 2) .& (day.(temp.time) .== 29))
    zones = [n for n in names(temp) if n != "time"]
    return count(standard) == 8760 && !any(isnan, Matrix{Float64}(temp[rows, zones]))
end
