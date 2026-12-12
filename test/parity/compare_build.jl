# Runs the build of write_build_python.py in Julia, from the models' .network.json files, and compares every file.
#
# Usage, from the repository root:
#     julia --project=. test/parity/compare_build.jl <temperature> <model directory> <years> <Python output directory>
# Series and configs must have the same rows, columns and labels, and numbers within TOL (MW, or MWh for the configs'
# informational columns).
using CSV, DataFrames, NYLoadModel
const M = NYLoadModel
const TOL = 1e-6

temperature, model_dir, years, py_dir = ARGS
jl_dir = mktempdir()
base = first(filter(isfile, joinpath.(model_dir, ["baseline.network.json", "baseline_airport.network.json"])))
summary = M.build(temperature, parse.(Int, split(years, ",")), joinpath(jl_dir, "series");
                  config_dir=joinpath(jl_dir, "config"), baseline=M.load_model(base),
                  sectors=Dict("resstock" => M.load_model(joinpath(model_dir, "resstock_up01.network.json")),
                               "comstock" => M.load_model(joinpath(model_dir, "comstock_up32.network.json"))),
                  sector_levels=Dict("resstock" => M.statewide(0.5), "comstock" => M.statewide(0.25)))
println(summary)

failures = String[]
for sub in ("series", "config"), f in sort(readdir(joinpath(py_dir, sub)))
    py = CSV.read(joinpath(py_dir, sub, f), DataFrame)
    path = joinpath(jl_dir, sub, f)
    if !isfile(path)
        println(rpad(f, 32), "FAILED not written in Julia")
        push!(failures, f)
        continue
    end
    jl = CSV.read(path, DataFrame)
    numeric = [c for c in names(py) if eltype(py[!, c]) <: Union{Missing, AbstractFloat}]
    labels = setdiff(names(py), numeric)
    same = names(jl) == names(py) && nrow(jl) == nrow(py) &&
           all(isequal(string.(jl[!, c]), string.(py[!, c])) for c in labels)
    d = same ? maximum([maximum(abs.(coalesce.(jl[!, c], NaN) .- coalesce.(py[!, c], NaN)); init=0.0)
                        for c in numeric]; init=0.0) : Inf
    ok = same && d <= TOL
    println(rpad(f, 32), ok ? "ok     " : "FAILED ", "$(nrow(py)) rows, max |difference| $d")
    ok || push!(failures, f)
end
isempty(failures) || error("parity check failed: $(join(failures, ", "))")
