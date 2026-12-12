# The command line, run through run_command on small files.
using CSV, DataFrames, Dates, Test
using NYLoadModel
const C = NYLoadModel

@testset "command line" begin
    @test C.years_arg("1980-1982,1999") == [1980, 1981, 1982, 1999]
    @test C.years_arg("1983") == [1983]
    @test C.read_levels("0.5") == C.statewide(0.5)
    dir = mktempdir()
    CSV.write(joinpath(dir, "levels.csv"), DataFrame(zone=["A", "J"], level=[0.2, 0.4]))
    @test C.read_levels(joinpath(dir, "levels.csv")) == Dict("A" => 0.2, "J" => 0.4)
    @test_throws C.ArgParse.ArgParseError C.run_command(["build", "--years", "2015"]; testing=true)
    @test_throws C.ArgParse.ArgParseError C.run_command(["download-stock", "--stock", "x", "--cache-dir", dir];
                                                        testing=true)

    @testset "tables round trip" begin
        df = DataFrame(time=DateTime(2019, 1, 1, 5) .+ Hour.(0:2), A=[1.0, NaN, 3.0])
        for f in ("t.parquet", "t.csv")
            back = C.read_table(C.write_table(joinpath(dir, "sub", f), df))
            @test C.utc.(back.time) == df.time && isequal(back.A, df.A)
        end
        @test readlines(joinpath(dir, "sub", "t.csv"))[2] == "2019-01-01 05:00:00,1.0"
    end

    @testset "build and calibrate" begin
        temp = synthetic_temperature(2015:2015)
        C.write_table(joinpath(dir, "temp.parquet"), temp)
        sector = sector_toy()
        base = C.save_model(joinpath(dir, "baseline.network.json"), baseline_toy())
        res = C.save_model(joinpath(dir, "resstock.network.json"), sector)
        out = redirect_stdout(devnull) do
            C.run_command(["build", "--temperature", joinpath(dir, "temp.parquet"), "--years", "2015",
                           "--series-dir", joinpath(dir, "ts"), "--config-dir", joinpath(dir, "cfg"),
                           "--baseline-model", base, "--resstock-model", res, "--resstock-level", "0.5"])
        end
        @test out == 0
        @test isfile(joinpath(dir, "cfg", "load_baseline_config.csv"))
        full = C.predict(sector, temp; times=C.standard_hours(2015), calendar_year=2019)
        s = CSV.read(joinpath(dir, "ts", "load_resstock_2015.csv"), DataFrame)
        @test Matrix(s[!, C.ZONES]) ≈ 0.5 .* Matrix(full[!, C.ZONES])

        redirect_stdout(devnull) do
            C.run_command(["calibrate", "--model", res, "--temperature", joinpath(dir, "temp.parquet"),
                           "--year", "2015", "--target-twh", "0.25", "--out", joinpath(dir, "lev.csv")])
        end
        lev = C.read_levels(joinpath(dir, "lev.csv"))
        own = C.predict(sector, temp; times=C.standard_hours(2015))          # calibrate uses the year's own calendar
        @test sum(Matrix(C.apply_levels(own, lev)[!, C.ZONES])) / 1e6 ≈ 0.25
    end

    @testset "neighbor-temperature" begin
        w = C.read_neighbor_weights()
        cells = DataFrame("time" => DateTime(2019, 1, 1) .+ Hour.(0:3))
        for c in unique(C.cell_name.(w.x, w.y))
            cells[!, c] = fill(-2.5, 4)
        end
        C.write_table(joinpath(dir, "cells.parquet"), cells)
        redirect_stdout(devnull) do
            C.run_command(["neighbor-temperature", "--cells", joinpath(dir, "cells.parquet"),
                           "--out", joinpath(dir, "zones.parquet")])
        end
        z = C.read_table(joinpath(dir, "zones.parquet"))
        @test names(z) == ["time"; unique(w.zone)] && nrow(z) == 4
        @test all(eltype(z[!, c]) == Float32 && all(==(-2.5f0), z[!, c]) for c in names(z)[2:end])
    end
end
