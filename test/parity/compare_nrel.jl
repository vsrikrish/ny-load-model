# Compares the Julia NREL readers (read_increase, county_increase) with the Python ones (write_nrel_python.py).
#
# Usage, from the repository root:
#     julia --project=. test/parity/compare_nrel.jl <NREL cache directory> <directory written by the Python script>
# The cache directory is the one given to scripts/make_county_increase.py.
# Each table must have the same hours or counties and values within TOL (MW, or MWh for the county tables).
using DataFrames, NYLoadModel
const N = NYLoadModel
const TOL = 1e-6

cache, ref = ARGS
failures = String[]
function check(name, jl, py, key)
    cols = [c for c in names(py) if c != key]
    same = names(jl) == names(py) && isequal(string.(jl[!, key]), string.(py[!, key]))
    d = same ? maximum(maximum(abs.(coalesce.(jl[!, c], NaN) .- coalesce.(py[!, c], NaN)) |> x -> filter(!isnan, x);
                               init=0.0) for c in cols) : Inf
    nan_same = same && all(isequal(isnan.(coalesce.(jl[!, c], NaN)), isnan.(coalesce.(py[!, c], NaN))) for c in cols)
    ok = nan_same && d <= TOL
    println(rpad(name, 28), ok ? "ok     " : "FAILED ", "$(nrow(py)) rows, max |difference| $d")
    ok || push!(failures, name)
end
for (stock, upgrade) in [("resstock", 1), ("comstock", 31), ("comstock", 32)]
    paths = sort(filter(endswith(".csv"), readdir(joinpath(cache, stock, "upgrade=$upgrade"); join=true)))
    check("increase $stock $upgrade", N.read_increase(paths),
          N.read_table(joinpath(ref, "increase_$(stock)_$upgrade.parquet")), "time")
    annual = joinpath(cache, stock, "annual")
    upgrade_file = first(filter(isfile, joinpath.(annual, N.annual_names(upgrade))))
    base = stock == "comstock" ? joinpath(annual, only(N.annual_names(0))) : nothing
    check("county $stock $upgrade", N.county_increase(stock, upgrade_file; baseline_file=base),
          N.read_table(joinpath(ref, "county_$(stock)_$upgrade.parquet")), "county")
end
isempty(failures) || error("parity check failed: $(join(failures, ", "))")
