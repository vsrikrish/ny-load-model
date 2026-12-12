# The command line: julia --project=. -m NYLoadModel <command> --help for each command's options. The commands that
# train networks are in the Python package only.

"""Years from "1980-2019", "1983" or "1983,1999"."""
function years_arg(s::AbstractString)
    out = Int[]
    for part in split(s, ",")
        a, b = occursin("-", part) ? split(part, "-"; limit=2) : (part, part)
        append!(out, parse(Int, a):parse(Int, b))
    end
    return out
end

"""Levels from a number (one level in every zone) or a CSV file with columns zone and level."""
function read_levels(value::AbstractString)
    x = tryparse(Float64, value)
    x === nothing || return statewide(x)
    t = CSV.read(value, DataFrame; types=Dict(:zone => String))
    return Dict(zip(t.zone, Float64.(t.level)))
end

"""The settings for the command line. With `testing`, a parse error throws rather than exiting."""
function cli_settings(; testing::Bool=false)
    kw = testing ? (; exc_handler=ArgParse.debug_handler, exit_after_help=false) : (;)
    s = ArgParseSettings(; prog="julia --project=. -m NYLoadModel",
                         description="Hourly load for New York's 11 NYISO zones from weather.", kw...)
    @add_arg_table! s begin
        "download-nyiso"
            help = "download NYISO palIntegrated zips and write hourly UTC zonal load"
            action = :command
        "download-isone"
            help = "download ISO-NE SMD hourly workbooks and write hourly UTC zonal load (reads the .xlsx " *
                   "workbooks of 2017-2019, not the .xls ones of 2003-2016)"
            action = :command
        "download-ieso"
            help = "download IESO demand reports and write hourly UTC load"
            action = :command
        "download-pjm"
            help = "download PJM's metered load from Data Miner and write hourly UTC load by transmission zone " *
                   "(needs PJM_DATAMINER_KEY; PJM's terms allow internal use only)"
            action = :command
        "download-ferc714"
            help = "download PUDL's FERC Form 714 hourly demand table and write PJM's hourly UTC total load " *
                   "(public data)"
            action = :command
        "neighbor-temperature"
            help = "average a file of TGW cell temperatures (scripts/hopper/extract_tgw_cells.py) into the " *
                   "temperature of every zone in neighbor_weights.csv"
            action = :command
        "download-stock"
            help = "download NREL NYISO aggregates for one upgrade"
            action = :command
        "calibrate"
            help = "electrification levels that meet target annual increments"
            action = :command
        "build"
            help = "write sienna_ny load series and configs for weather years"
            action = :command
    end
    for (cmd, dir, years_help) in [("download-nyiso", "--zip-dir", "e.g. 2002-2019"),
                                   ("download-isone", "--raw-dir", "e.g. 2017-2019"),
                                   ("download-ieso", "--raw-dir", "e.g. 2002-2019"),
                                   ("download-pjm", "--raw-dir", "e.g. 2002-2019"),
                                   ("download-ferc714", "--raw-dir",
                                    "e.g. 2006-2019; the PJM network is to be trained on 2014 and 2016-2019")]
        add_arg_table!(s[cmd],
                       "--years", Dict(:required => true, :help => years_help),
                       dir, Dict(:required => true),
                       "--out", Dict(:required => true, :help => "hourly load, .parquet or .csv"))
    end
    add_arg_table!(s["download-ieso"], "--kind",
                   Dict(:default => "ontario", :range_tester => in(keys(IESO.URLS)),
                        :help => "ontario: Ontario Demand (from 2002); zonal: the ten zones (from 2003)"))
    add_arg_table!(s["download-pjm"], "--pause",
                   Dict(:arg_type => Float64, :default => 10.0, :help => "seconds between requests to PJM"))
    @add_arg_table! s["neighbor-temperature"] begin
        "--cells"
            required = true
            help = "cell temperatures, .parquet"
        "--out"
            required = true
            help = "zone temperatures, .parquet"
    end
    @add_arg_table! s["download-stock"] begin
        "--stock"
            required = true
            range_tester = in(keys(RELEASES))
            help = "resstock or comstock"
        "--upgrade"
            arg_type = Int
            help = "default: resstock 1, comstock 32"
        "--cache-dir"
            required = true
    end
    @add_arg_table! s["calibrate"] begin
        "--model"
            required = true
            help = "a building model (.network.json)"
        "--temperature"
            required = true
        "--year"
            arg_type = Int
            required = true
            help = "weather year of the targets (EFS: 2012)"
        "--target-twh"
            required = true
            help = "statewide TWh, or a CSV file with columns zone and twh"
        "--out"
            required = true
            help = "CSV file of zone and level"
    end
    @add_arg_table! s["build"] begin
        "--temperature"
            required = true
        "--years"
            required = true
        "--series-dir"
            required = true
            help = "sienna_ny TIMESERIES_DIR"
        "--config-dir"
            help = "sienna_ny <run>/config/load (configs are written only if given)"
        "--baseline-model"
            help = "a baseline model (.network.json)"
        "--resstock-model"
            help = "a ResStock model (.network.json)"
        "--comstock-model"
            help = "a ComStock model (.network.json)"
        "--resstock-level"
            default = "0"
            help = "a number, or a CSV file with columns zone and level"
        "--comstock-level"
            default = "0"
        "--calendar-year"
            default = string(SIENNA_YEAR)
            help = "year whose days of week and holidays are used; 'own' for each weather year's own"
        "--baseline-year"
            arg_type = Int
            help = "baseline network's year input (default: last training year)"
    end
    return s
end

thousands(n::Integer) = replace(string(n), r"(?<=\d)(?=(\d{3})+$)" => ",")

"""Run one command from the arguments `args` (as in `ARGS`)."""
function run_command(args::AbstractVector{<:AbstractString}; testing::Bool=false)
    parsed = parse_args(args, cli_settings(; testing))
    parsed === nothing && return 0                   # --help, when testing
    cmd = parsed["%COMMAND%"]
    a = parsed[cmd]
    if startswith(cmd, "download-") && cmd != "download-stock"
        first_year, last_year = extrema(years_arg(a["years"]))
        if cmd == "download-nyiso"
            NYISO.download(first_year, last_year, a["zip-dir"])
            load = NYISO.prepare(a["zip-dir"], first_year, last_year)
        elseif cmd == "download-isone"
            ISONE.download(first_year, last_year, a["raw-dir"])
            load = ISONE.prepare(a["raw-dir"], first_year, last_year)
        elseif cmd == "download-ieso"
            IESO.download(a["kind"], first_year, last_year, a["raw-dir"])
            load = IESO.prepare(a["raw-dir"], first_year, last_year; kind=a["kind"])
        elseif cmd == "download-ferc714"
            FERC714.download(a["raw-dir"])
            load = FERC714.prepare(a["raw-dir"], first_year, last_year)
        else
            PJM.download(first_year, last_year, a["raw-dir"]; pause=a["pause"])
            load = PJM.prepare(a["raw-dir"], first_year, last_year)
        end
        write_table(a["out"], load)
        nan_hours = join(["$c $(count(isnan, load[!, c]))" for c in names(load) if c != "time"], ", ")
        println("$(a["out"]): $(thousands(nrow(load))) hours; missing hours by zone: $nan_hours")
    elseif cmd == "neighbor-temperature"
        zones = zone_temperature(read_table(a["cells"]), read_neighbor_weights())
        for c in names(zones)
            c == "time" || (zones[!, c] = Float32.(zones[!, c]))
        end
        write_table(a["out"], zones)
        println("$(a["out"]): $(thousands(nrow(zones))) hours, $(ncol(zones) - 1) zones")
    elseif cmd == "download-stock"
        upgrade = something(a["upgrade"], DEFAULT_UPGRADE[a["stock"]])
        paths = download_aggregates(a["stock"], upgrade, a["cache-dir"])
        println("$(length(paths)) files in $(dirname(first(paths)))")
    elseif cmd == "calibrate"
        full = predict(load_model(a["model"]), read_zonal_temperature(a["temperature"]);
                       times=standard_hours(a["year"]))
        x = tryparse(Float64, a["target-twh"])
        target = x !== nothing ? x : let t = CSV.read(a["target-twh"], DataFrame; types=Dict(:zone => String))
            Dict(zip(t.zone, Float64.(t.twh)))
        end
        lev = calibrate_levels(full, target)
        table = DataFrame(zone=ZONES, level=[lev[z] for z in ZONES])
        write_table(a["out"], table)
        show(stdout, MIME("text/plain"), transform(table, "level" => (l -> round.(l; digits=4)) => "level");
             summary=false, eltypes=false)
        println()
    elseif cmd == "build"
        sectors, sector_levels = Dict{String, SectorModel}(), Dict{String, Any}()
        for name in ("resstock", "comstock")
            path = a["$name-model"]
            if path !== nothing
                sectors[name] = load_model(path)
                sector_levels[name] = read_levels(a["$name-level"])
            end
        end
        summary = build(a["temperature"], years_arg(a["years"]), a["series-dir"]; config_dir=a["config-dir"],
                        baseline=a["baseline-model"] === nothing ? nothing : load_model(a["baseline-model"]),
                        sectors, sector_levels,
                        calendar_year=a["calendar-year"] == "own" ? nothing : parse(Int, a["calendar-year"]),
                        baseline_year=a["baseline-year"])
        stats = combine(groupby(summary, "component"; sort=false), nrow => "years",
                        "twh" => (x -> round(mean(x); digits=1)) => "twh_mean",
                        "twh" => (x -> round(minimum(x); digits=1)) => "twh_min",
                        "twh" => (x -> round(maximum(x); digits=1)) => "twh_max",
                        "peak_mw" => (x -> round(mean(x); digits=0)) => "peak_mw_mean",
                        "peak_mw" => (x -> round(maximum(x); digits=0)) => "peak_mw_max")
        show(stdout, MIME("text/plain"), stats; summary=false, eltypes=false)
        println()
    end
    return 0
end

(@main)(args) = run_command(args)
