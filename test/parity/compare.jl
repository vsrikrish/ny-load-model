# Compares the Julia port with the Python package's outputs from write_python.py, given the same inputs.
#
# Usage, from the repository root: julia --project=. test/parity/compare.jl <directory written by write_python.py>
# Calendar features and holiday dates must be identical; temperatures must agree to within TOL.
using CSV, DataFrames, Dates, NYLoadModel
const M = NYLoadModel
const TOL = 1e-10

dir = only(ARGS)
rd(f) = M.read_table(joinpath(dir, f))
asfloat(df) = coalesce.(Matrix(select(df, Not("time"))), NaN)
failures = String[]

function check(name, ok, detail)
    println(rpad(name, 32), ok ? "ok    " : "FAILED", " ", detail)
    ok || push!(failures, name)
end
function check_close(name, jl, py)
    A, B = asfloat(jl), asfloat(py)
    same = names(jl) == names(py) && jl.time == py.time && size(A) == size(B) && isequal(isnan.(A), isnan.(B))
    d = same ? maximum(abs.(A .- B)[.!isnan.(A)]) : Inf
    check(name, same && d <= TOL, "max |difference| $d")
end

for (cal, tz) in [("US", "America/New_York"), ("ON", "America/Toronto"), ("US", "America/Chicago")]
    py = rd("calendar_$(cal)_$(split(tz, "/")[2]).parquet")
    jl = M.calendar_features(py.time; timezone=tz, holidays=cal)
    same = names(jl) == names(py) && isequal(asfloat(jl), asfloat(py))
    check("calendar $cal $tz", same, "$(nrow(py)) hours, $(first(py.time)) to $(last(py.time))")
end
for cal in ["US", "ON"]
    py = Date.(CSV.read(joinpath(dir, "holidays_$cal.csv"), DataFrame).date)
    jl = M.holiday_dates(cal, Date(1950, 1, 1), Date(2150, 12, 31))
    check("holiday dates $cal", jl == py, "$(length(py)) dates, 1950-2150")
end

temp = rd("temp_in.parquet")
for c in names(temp)[2:end]
    temp[!, c] = Float64.(coalesce.(temp[!, c], NaN))
end
filled = M.fill_gaps(temp)
check_close("fill_gaps", filled, rd("fill_gaps.parquet"))
check_close("temperature_inputs", M.temperature_inputs(filled), rd("temperature_inputs.parquet"))
check_close("previous_mean, with gaps", M.previous_mean(temp), rd("previous_mean_gaps.parquet"))

zones = M.zone_temperature(rd("cells_in.parquet"), M.read_neighbor_weights())
check_close("zone_temperature", zones, rd("zone_temperature.parquet"))
regions = rd("region_temperature.parquet")
for g in names(regions)[2:end]
    check_close("region_temperature $g", M.region_temperature(zones, g), select(regions, "time", g))
end

isempty(failures) || error("parity check failed: $(join(failures, ", "))")
