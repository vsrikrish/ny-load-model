# Prediction with saved networks, the building data helpers, allocation, levels and the sienna_ny files. The networks
# here are small and built by hand; the tests of training stay in the Python package, with the training code.
using CSV, DataFrames, Dates, Random, Statistics, Test
using NYLoadModel
const N = NYLoadModel

"""A one-network ensemble with random weights: inputs `features`, one hidden layer of `hidden` units."""
function toy_ensemble(features, targets; hidden=8, seed=1)
    rng = Xoshiro(seed)
    net = N.Network([randn(rng, length(features), hidden) ./ 4, randn(rng, hidden, length(targets)) ./ 4],
                    [randn(rng, hidden) ./ 4, fill(10.0, length(targets))])
    return N.Ensemble(collect(features), collect(targets), randn(rng, length(features)),
                      1 .+ rand(rng, length(features)), [net])
end

function synthetic_temperature(years)
    t = collect(DateTime(first(years), 1, 1):Hour(1):DateTime(last(years), 12, 31, 23))
    rng = Xoshiro(1)
    season = 10 .- 12 .* cos.(2π .* (dayofyear.(t) .- 15) ./ 365)
    temp = DataFrame("time" => t)
    for z in N.ZONES
        temp[!, z] = season .+ 2 .* sin.(2π .* hour.(t) ./ 24) .+ randn(rng, length(t))
    end
    return temp
end

baseline_toy() = N.BaselineModel(copy(N.ZONES), toy_ensemble(N.baseline_feature_names(), N.ZONES), [2014, 2015],
                                 N.NY_TZ, "US")
sector_toy() = N.SectorModel("resstock", 1, Dict(z => 1 / 11 for z in N.ZONES),
                             Dict(z => 1.0 + 0.1k for (k, z) in enumerate(N.ZONES)),
                             toy_ensemble(N.building_feature_names(), ["y"]), Dict{String, Any}())

@testset "networks" begin
    @testset "forward pass" begin
        # one hidden ReLU layer, linear output: y = 2 * max(x1 - x2, 0) + 1
        net = N.Network([reshape([1.0, -1.0], 2, 1), reshape([2.0], 1, 1)], [[0.0], [1.0]])
        e = N.Ensemble(["a", "b"], ["y"], [0.0, 0.0], [1.0, 1.0], [net, net])
        @test N.predict(e, DataFrame(a=[3.0, 1.0], b=[1.0, 3.0])).y == [5.0, 1.0]
        e2 = N.Ensemble(["a", "b"], ["y"], [1.0, 0.0], [2.0, 1.0], [net])         # standardized: (a - 1) / 2
        @test N.predict(e2, DataFrame(b=[0.0], a=[5.0])).y == [5.0]              # columns found by name
    end

    @testset "baseline: shapes and the year input" begin
        m, temp = baseline_toy(), synthetic_temperature(2014:2015)
        @test N.default_year(m) == 2015
        p = N.predict(m, temp; times=N.standard_hours(2015))
        @test names(p) == ["time"; N.ZONES] && nrow(p) == 8760 && !any(isnan, Matrix(p[!, N.ZONES]))
        times = N.standard_hours(2014)
        @test all(==(2015), N.baseline_features(temp; times, year=2015).year)
        @test all(==(2014), N.baseline_features(temp; times).year)
        fixed, own = N.predict(m, temp; times), N.predict(m, temp; times, year=:actual)
        @test Matrix(fixed[!, N.ZONES]) != Matrix(own[!, N.ZONES])
        @test Matrix(fixed[!, N.ZONES]) == Matrix(N.predict(m, temp; times, year=2015)[!, N.ZONES])
        @test_throws ArgumentError N.predict(m, temp; times=N.standard_hours(2016))
    end

    @testset "saving and loading models" begin
        dir = mktempdir()
        temp = synthetic_temperature(2015:2015)
        times = N.standard_hours(2015)[1:48]
        for m in (baseline_toy(), sector_toy())
            path = N.save_model(joinpath(dir, "m.network.json"), m)
            again = N.load_model(path)
            @test typeof(again) == typeof(m)
            @test Matrix(N.predict(again, temp; times)[!, N.ZONES]) == Matrix(N.predict(m, temp; times)[!, N.ZONES])
        end
        region = N.BaselineModel(["ME", "NH"], toy_ensemble(N.baseline_feature_names(["ME", "NH"]), ["ME", "NH"]),
                                 [2019], N.NY_TZ, "ON")
        again = N.load_model(N.save_model(joinpath(dir, "r.network.json"), region))
        @test again.zones == ["ME", "NH"] && again.holidays == "ON"
    end

    @testset "sector model: zones differ only by their scale in the same weather" begin
        m, temp = sector_toy(), synthetic_temperature(2018:2019)
        for z in N.ZONES[2:end]
            temp[!, z] = temp.A
        end
        p = N.predict(m, temp; times=N.target_hours((1, 2, 12)))
        @test nrow(p) == (31 + 28 + 31) * 24
        ratios = Matrix(p[!, N.ZONES]) ./ [m.zone_scale[z] for z in N.ZONES]'
        @test maximum(std(ratios; dims=2)) < 1e-9
    end
end

@testset "building data" begin
    @testset "read_increase: hours and sign" begin
        dir = mktempdir()
        stamps = DateTime(2018, 1, 1, 0, 15):Minute(15):DateTime(2018, 1, 1, 3)
        df = DataFrame("timestamp" => Dates.format.(stamps, "yyyy-mm-dd HH:MM:SS"), N.SAVINGS => -250.0)
        p = joinpath(dir, "up01-nyiso-x.csv")      # -250 kWh per 15 min = +1 MW over an hour
        CSV.write(p, df)
        inc = N.read_increase([p, p])
        # steps ending 00:15-01:00 EST form the hour starting 00:00 EST = 05:00 UTC
        @test inc.time == DateTime(2018, 1, 1, 5) .+ Hour.(0:2)
        @test inc.increase_MW ≈ fill(2.0, 3)
    end

    @testset "features from the look-back rows equal those from the whole record" begin
        temp = synthetic_temperature(2014:2015)
        temp.A[5000:5010] .= NaN                               # a gap, which previous_mean skips
        for times in (N.standard_hours(2015)[100:300], temp.time[3:50], temp.time[4990:5020])
            whole = N.DataFrame("time" => temp.time, "T2C" => temp.A)
            whole.T24 = N.previous_mean(whole).T2C
            expected = N.at_times(whole, times)
            got = N.building_features(temp.time, temp.A; times)
            @test isequal(got.T2C, expected.T2C) && isequal(got.T24, expected.T24)
            tin = N.temperature_inputs(temp)
            @test isequal(Matrix(N.baseline_features(temp; times)[!, names(tin)[2:end]]),
                          Matrix(N.at_times(tin, times)[!, 2:end]))
        end
    end

    @testset "target hours and file names" begin
        t = N.target_hours()
        @test length(t) == 8760 && first(t) == DateTime(2018, 1, 1, 5) && last(t) == DateTime(2019, 1, 1, 4)
        w = N.target_hours((1, 2, 12))
        @test length(w) == (31 + 28 + 31) * 24 && first(w) == DateTime(2018, 1, 1, 5)
        @test N.aggregate_names(1, "warehouse") == ["up01-nyiso-warehouse.csv", "up1-nyiso-warehouse.csv"]
        @test N.aggregate_names(32, "warehouse")[1] == "up32-nyiso-warehouse.csv"
    end
end

@testset "allocation" begin
    @testset "baseline participation reproduces test_run" begin
        ours = N.baseline_participation()
        ref = CSV.read(joinpath(@__DIR__, "..", "tests", "data", "test_run_load_baseline_config.csv"), DataFrame)
        @test ours.zone == String.(ref.zone) && ours.bus_id == ref.bus_id
        @test ours.participation_factor ≈ ref.participation_factor
    end

    for (stock, upgrade) in [("resstock", nothing), ("comstock", nothing), ("comstock", 31)]
        @testset "participation and shares: $stock $upgrade" begin
            p = N.sector_participation(stock, upgrade)
            sums = combine(groupby(p, "zone"), "participation_factor" => sum => "s")
            @test all(isapprox.(sums.s, 1.0)) && sort(unique(p.zone)) == N.ZONES
            @test all(>(0), p.participation_factor)
            s = N.zone_shares(stock, upgrade)
            @test sort(collect(keys(s))) == N.ZONES && sum(values(s)) ≈ 1.0 && all(>(0), values(s))
            county = N.shipped_county_increase(stock, upgrade)[!, N.TARGET_COLUMN[stock]]
            @test sum(values(N.zone_target(stock, upgrade))) ≈ sum(county)     # the zone targets add up
        end
    end

    @testset "county buses and the shipped county table" begin
        cb = N.county_buses()
        @test length(unique(cb.county)) == 62                              # every county in New York
        @test all(isapprox.(combine(groupby(cb, "county"), "weight" => sum => "w").w, 1.0))
        split = combine(groupby(cb, "county"), "zone" => (z -> length(unique(z))) => "n")
        @test split.county[split.n .> 1] == ["Westchester"]
        @test Set(cb.zone[cb.county .== "Westchester"]) == Set(["H", "I"])
        @test issubset(N.shipped_county_increase("resstock").county, cb.county)
        # New York totals against the NYISO hourly aggregates (TWh, 2018): ResStock upgrade 1 58.431; ComStock upgrade
        # 32 2.385 (Jan, Feb and Dec: 2.481), upgrade 31 -1.521 (1.630)
        c32, c31 = N.shipped_county_increase("comstock", 32), N.shipped_county_increase("comstock", 31)
        @test isapprox(sum(N.shipped_county_increase("resstock", 1).annual_mwh) / 1e6, 58.431; atol=1e-3)
        @test isapprox(sum(c32.annual_mwh) / 1e6, 2.385; atol=1e-3)
        @test isapprox(sum(c31.annual_mwh) / 1e6, -1.521; atol=1e-3)
        @test isapprox(sum(c32.winter_mwh) / 1e6, 2.481; rtol=0.01)
        @test isapprox(sum(c31.winter_mwh) / 1e6, 1.630; rtol=0.01)
        @test_throws KeyError N.zone_shares("resstock", 99)
    end
end

function full_adoption()
    rng = Xoshiro(0)
    out = DataFrame("time" => N.standard_hours(2012))
    for z in N.ZONES
        out[!, z] = 100 .* rand(rng, 8760)
    end
    return out
end

@testset "levels" begin
    f = full_adoption()
    lev = N.calibrate_levels(f, 0.5)
    @test sum(Matrix(N.apply_levels(f, lev)[!, N.ZONES])) / 1e6 ≈ 0.5
    @test length(unique(values(lev))) == 1
    lev = N.calibrate_levels(f, Dict("A" => 0.1, "J" => 0.3))
    e = Dict(z => sum(N.apply_levels(f, lev)[!, z]) / 1e6 for z in N.ZONES)
    @test e["A"] ≈ 0.1 && e["J"] ≈ 0.3 && all(e[z] == 0 for z in N.ZONES if !(z in ("A", "J")))
end

@testset "sienna_ny files" begin
    dir = mktempdir()
    f = full_adoption()
    f.time = N.standard_hours(1983)
    path = N.write_series(f, "resstock", 1983, dir)
    @test basename(path) == "load_resstock_1983.csv"
    lines = readlines(path)
    @test split(lines[1], ",") == ["datetime"; N.ZONES] && length(lines) == 8761
    @test startswith(lines[2], "2019-01-01 00:00:00,") && startswith(lines[end], "2019-12-31 23:00:00,")
    @test Matrix(CSV.read(path, DataFrame)[!, N.ZONES]) ≈ Matrix(f[!, N.ZONES])

    p = N.baseline_participation()
    c = CSV.read(N.write_config("baseline", p, dir; zone_energy=Dict(z => 1.0e6 for z in N.ZONES)), DataFrame)
    @test names(c) == ["zone", "bus_id", "load_MW", "total_zonal", "participation_factor", "Name"]
    @test c.Name[1] == "base_00" && c.load_MW ≈ c.participation_factor .* 1.0e6
    p2 = copy(p)
    p2.participation_factor[1] = 0.5
    @test_throws ArgumentError N.write_config("baseline", p2, dir)
    c = CSV.read(N.write_config("comstock", N.sector_participation("comstock"), dir), DataFrame)
    @test "bus_load_MW" in names(c) && c.Name[1] == "com_00"
end

@testset "build" begin
    dir = mktempdir()
    base, sector = baseline_toy(), sector_toy()
    temp = synthetic_temperature(2015:2015)
    summary = N.build(temp, [2015], joinpath(dir, "ts"); config_dir=joinpath(dir, "cfg"), baseline=base,
                      sectors=Dict("resstock" => sector), sector_levels=Dict("resstock" => N.statewide(0.5)),
                      verbose=false)
    @test Set(summary.component) == Set(["baseline", "resstock"])
    for name in ("baseline", "resstock")
        s = CSV.read(joinpath(dir, "ts", "load_$(name)_2015.csv"), DataFrame)
        @test nrow(s) == 8760 && names(s) == ["datetime"; N.ZONES]
        c = CSV.read(joinpath(dir, "cfg", "load_$(name)_config.csv"), DataFrame)
        @test all(isapprox.(combine(groupby(c, "zone"), "participation_factor" => sum => "s").s, 1.0))
    end
    full = N.predict(sector, temp; times=N.standard_hours(2015), calendar_year=2019)    # build's default calendar
    s = CSV.read(joinpath(dir, "ts", "load_resstock_2015.csv"), DataFrame)
    @test Matrix(s[!, N.ZONES]) ≈ 0.5 .* Matrix(full[!, N.ZONES])
    @test_throws ArgumentError N.build(temp, [2016], joinpath(dir, "ts"); baseline=base, verbose=false)
end
