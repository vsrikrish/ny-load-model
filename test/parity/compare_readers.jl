# Compares the Julia load readers with the Python ones (write_readers_python.py) on the same raw files.
#
# Usage, from the repository root:
#     julia --project=. test/parity/compare_readers.jl <raw data directory> <directory written by the Python script>
# Each table must have the same hours and columns, NaN in the same places, and values within TOL. Tables the Python
# script did not write are skipped. The line printed for pjm (hours, missing count) comes from Data Miner data and must
# not leave the lab.
using DataFrames, Dates, NYLoadModel
using NYLoadModel: NYISO, ISONE, IESO, FERC714, PJM
const TOL = 1e-9

raw, ref = ARGS
tables = Dict(
    "nyiso" => () -> NYISO.prepare(joinpath(raw, "nyiso"), 2002, 2019),
    "isone" => () -> ISONE.prepare(joinpath(raw, "isone"), 2017, 2019),
    "ieso_ontario" => () -> IESO.prepare(joinpath(raw, "ieso"), 2002, 2019),
    "ieso_zonal" => () -> IESO.prepare(joinpath(raw, "ieso"), 2003, 2019; kind="zonal"),
    "ferc714" => () -> FERC714.prepare(joinpath(raw, "ferc714"), 2006, 2019),
    "pjm" => () -> PJM.prepare(joinpath(raw, "pjm"), 2002, 2019),
)
failures = String[]
for name in sort(collect(keys(tables)))
    path = joinpath(ref, "$name.parquet")
    isfile(path) || continue
    py = NYLoadModel.read_table(path)
    t0 = time()
    jl = tables[name]()
    secs = round(time() - t0; digits=1)
    A = Matrix{Float64}(jl[!, Not("time")])
    B = coalesce.(Matrix(py[!, Not("time")]), NaN)
    same = names(jl) == names(py) && jl.time == py.time && size(A) == size(B) && isequal(isnan.(A), isnan.(B))
    d = same ? maximum(abs.(A .- B)[.!isnan.(A)]; init=0.0) : Inf
    ok = same && d <= TOL
    println(rpad(name, 14), ok ? "ok     " : "FAILED ", "$(nrow(jl)) hours x $(ncol(jl) - 1) columns, ",
            "$(count(isnan, A)) missing, max |difference| $d, $(secs) s")
    if !same
        println("   names $(names(jl) == names(py)), times $(jl.time == py.time), sizes $(size(A)) $(size(B))")
    end
    ok || push!(failures, name)
end
isempty(failures) || error("parity check failed: $(join(failures, ", "))")
