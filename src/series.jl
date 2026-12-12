# Helpers for hourly tables, shared by the load readers.

# Strings read as missing in the CSV files: eight of pandas' default missing-value strings. Of these, the NYISO and IESO
# files for 2002-2019 contain only "" and "null" (11 loads in NYISO's January 2016 zip).
const MISSING_STRINGS = ["", "null", "NULL", "NA", "N/A", "NaN", "nan", "#N/A"]

"""
    complete_hours(df; max_interp_hours=0)

Return `df` with a row for every hour from its first to its last time, sorted by time, with NaN wherever a value is
missing. `df` has a `time` column of unique UTC hours and one or more value columns. Up to `max_interp_hours` hours of
each gap inside a column are filled by linear interpolation (the first ones, if the gap is longer); the rest stay NaN.
"""
function complete_hours(df::AbstractDataFrame; max_interp_hours::Integer=0)
    allunique(df.time) || throw(ArgumentError("repeated hours"))
    out = leftjoin(DataFrame("time" => collect(minimum(df.time):Hour(1):maximum(df.time))), df; on="time")
    sort!(out, "time")
    for c in names(out)
        c == "time" && continue
        x = Float64.(coalesce.(out[!, c], NaN))
        max_interp_hours > 0 && interpolate_inside!(x, max_interp_hours)
        out[!, c] = x
    end
    return out
end

"""
    wide(long, value; combine=nothing, columns)

A wide table from a long one with columns `time`, `zone` and `value`: one row per time, one column per entry of
`columns` that occurs in `long.zone`, in that order. Rows sharing a time and zone are combined with `combine` (a
function of their non-missing values); with `combine=nothing`, each time and zone may have only one row. A time and
zone whose rows are all missing get NaN; a time with no row for a zone gets `missing`.
"""
function wide(long::AbstractDataFrame, value::AbstractString; combine=nothing, columns)
    g = groupby(long, ["time", "zone"])
    if combine === nothing
        length(g) == nrow(long) || throw(ArgumentError("two rows for one zone and hour"))
    end
    f = combine === nothing ? only : combine
    reduce_rows(v) = (x = collect(skipmissing(v)); isempty(x) ? NaN : Float64(f(x)))
    agg = DataFrames.combine(g, value => reduce_rows => value)
    out = unstack(agg, "time", "zone", value)
    return select(out, "time", [c for c in columns if c in names(out)])
end

"""
    at_times(df, times)

The rows of `df` (a table with a `time` column) at `times`, in that order, with NaN in every value column where `df`
has no row for a time (as pandas' `reindex` does).
"""
function at_times(df::AbstractDataFrame, times::AbstractVector{DateTime})
    pos = Dict(t => i for (i, t) in enumerate(df.time))
    rows = [get(pos, t, 0) for t in times]
    out = DataFrame("time" => collect(times))
    for c in names(df)
        c == "time" && continue
        x = Float64.(coalesce.(df[!, c], NaN))
        out[!, c] = [r == 0 ? NaN : x[r] for r in rows]
    end
    return out
end

"""
    lookback_rows(df, times; hours=PREVIOUS_HOURS)

The rows of `df` that `previous_mean` needs for the values at `times`: from `hours` rows before the first of `times`
to the last of them. `previous_mean` looks back over rows, not hours, so its values at `times` are the same from these
rows as from all of `df`. With `df.time` not sorted, all of `df`.
"""
function lookback_rows(df::AbstractDataFrame, times::AbstractVector{DateTime}; hours::Integer=PREVIOUS_HOURS)
    (isempty(times) || !issorted(df.time)) && return df
    first_row = searchsortedfirst(df.time, minimum(times))
    last_row = searchsortedlast(df.time, maximum(times))
    return df[max(1, first_row - hours):last_row, :]
end
