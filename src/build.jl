# From zonal temperature to sienna_ny's load files, one weather year at a time.

"""
    build(temperature, years, series_dir; config_dir=nothing, baseline=nothing, sectors=Dict(), sector_levels=Dict(),
          calendar_year=SIENNA_YEAR, baseline_year=nothing, var="T2C", verbose=true)

Write load_<component>_<year>.csv for each weather year in `years` and, if `config_dir` is given, the configs.

`temperature` is a path to a zonal temperature file (`read_zonal_temperature`) or a wide table. `sectors` maps
"resstock" and "comstock" to a `SectorModel`, and `sector_levels` maps them to a level Dict by zone. `calendar_year`
is the year whose days of week and holidays are used (default 2019, sienna_ny's calendar); `nothing` uses each weather
year's own calendar. `baseline_year` is the baseline network's year input (default: its last training year). Returns
annual energy (TWh) and peak (MW) by year and component, also written to <series_dir>/load_summary.csv.
"""
function build(temperature, years, series_dir::AbstractString; config_dir=nothing, baseline=nothing,
               sectors=Dict{String, SectorModel}(), sector_levels=Dict{String, Any}(), calendar_year=SIENNA_YEAR,
               baseline_year=nothing, var::AbstractString="T2C", verbose::Bool=true)
    temp = temperature isa AbstractDataFrame ? temperature : read_zonal_temperature(temperature; var)
    baseline === nothing && isempty(sectors) &&
        throw(ArgumentError("no baseline or building model given: nothing to build"))
    missing_levels = sort(collect(setdiff(keys(sectors), keys(sector_levels))))
    isempty(missing_levels) || throw(ArgumentError("no electrification level for $missing_levels"))
    names_ = sort(collect(keys(sectors)); by=n -> (n == "resstock" ? 0 : n == "comstock" ? 1 : 2, n))
    rows = DataFrame(year=Int[], component=String[], twh=Float64[], peak_mw=Float64[])
    energy = Dict{String, Vector{Dict{String, Float64}}}()
    for y in years
        has_full_year(temp, y) || throw(ArgumentError("the temperature record does not cover all of $y"))
        times = standard_hours(y)
        out = Pair{String, DataFrame}[]
        baseline === nothing ||
            push!(out, "baseline" => predict(baseline, temp; times, year=baseline_year, calendar_year))
        for name in names_
            full = predict(sectors[name], temp; times, calendar_year)
            push!(out, name => apply_levels(full, sector_levels[name]))
        end
        for (name, load) in out
            write_series(load, name, y, series_dir)
            M = Matrix{Float64}(load[!, ZONES])
            push!(get!(energy, name, Dict{String, Float64}[]), Dict(z => sum(load[!, z]) for z in ZONES))
            push!(rows, (y, name, sum(M) / 1e6, maximum(sum(M; dims=2))))
        end
        verbose && println("$y: " * join(["$(r.component) $(round(r.twh; digits=1)) TWh"
                                          for r in eachrow(last(rows, length(out)))], ", "))
    end
    if config_dir !== nothing
        for (name, e) in energy
            mean_energy = Dict(z => sum(d[z] for d in e) / length(e) for z in ZONES)
            part = name == "baseline" ? baseline_participation() :
                   sector_participation(name, sectors[name].upgrade)
            write_config(name, part, config_dir; zone_energy=mean_energy)
        end
    end
    if nrow(rows) > 0
        mkpath(series_dir)
        CSV.write(joinpath(series_dir, "load_summary.csv"), rows)
    end
    return rows
end
