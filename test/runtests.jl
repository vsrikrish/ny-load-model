using DataFrames
using Dates
using NYLoadModel
using Test

const M = NYLoadModel

dowof(f) = [argmax(collect(r[M.DOW_COLUMNS])) - 1 for r in eachrow(f)]

@testset "timefeatures" begin
    @testset "standard hours drop 29 February" begin
        t = M.standard_hours(2016)
        @test length(t) == 8760
        @test !any(x -> month(x) == 2 && day(x) == 29, t)
        @test first(t) == DateTime(2016, 1, 1) && last(t) == DateTime(2016, 12, 31, 23)
    end

    @testset "to_sienna_index" begin
        df = DataFrame("time" => M.standard_hours(1983), "A" => collect(0.0:8759.0))
        out = M.to_sienna_index(df)
        @test names(out) == ["datetime", "A"]
        @test first(out.datetime) == DateTime(2019, 1, 1) && last(out.datetime) == DateTime(2019, 12, 31, 23)
        @test out.A == df.A
        @test_throws ArgumentError M.to_sienna_index(df[1:end-1, :])
    end

    @testset "day of week is New York time across DST" begin
        # 2016-07-04 03:00 UTC is 23:00 EDT on Sunday 3 July; 2016-01-04 04:00 UTC is 23:00 EST on Sunday 3 January
        t = DateTime.(["2016-07-04T03:00", "2016-07-04T04:00", "2016-01-04T04:00", "2016-01-04T05:00"])
        f = M.calendar_features(t)
        @test dowof(f) == [6, 0, 6, 0]
        @test all(sum(Matrix(f[!, M.DOW_COLUMNS]); dims=2) .== 1)
        @test f.hour == [3, 4, 4, 5]                    # hour stays UTC
    end

    @testset "holidays in New York time" begin
        # Independence Day 2016 (Monday): 04:00 UTC on 4 July is 00:00 EDT, a holiday; 03:00 UTC is still 3 July
        f = M.calendar_features(DateTime.(["2016-07-04T03:00", "2016-07-04T04:00", "2016-12-26T12:00"]))
        @test f.holiday == [0.0, 1.0, 1.0]              # Christmas 2016 observed on Monday 26 December
    end

    @testset "local time after 2037 follows the current DST rule" begin
        # Thursday 4 July 2080: 04:00 UTC is 00:00 EDT (a holiday), 03:00 UTC still 3 July; in EST both would be 3 July
        t = DateTime.(["2080-07-04T03:00", "2080-07-04T04:00", "2080-01-01T04:00", "2080-01-01T05:00"])
        f = M.calendar_features(t)
        @test f.holiday == [0.0, 1.0, 0.0, 1.0]         # New Year's Day 2080 (Monday) begins at 05:00 UTC, in EST
        @test M.same_calendar_year(2100, 2038) == 2027  # both start on a Friday and are not leap years
    end

    @testset "same_position" begin
        m = M.same_position(M.standard_hours(1983), 2019)
        @test first(m) == DateTime(2019, 1, 1) && length(m) == 8760
        m = M.same_position(M.standard_hours(2016), 2019)
        @test m[24 * 59 + 1] == DateTime(2019, 3, 1)    # 1 March 2016 follows 28 February
        @test_throws ArgumentError M.same_position([DateTime(2016, 2, 29)], 2019)
    end

    @testset "Ontario holidays" begin
        on = M.holiday_dates("ON", Date(2018, 1, 1), Date(2021, 12, 31))
        expected = Date.(["2019-02-18",                  # Family Day, third Monday of February
                          "2019-04-19",                  # Good Friday
                          "2019-05-20",                  # Victoria Day, the Monday before 25 May
                          "2018-07-02",                  # Canada Day 2018 (a Sunday) observed on Monday
                          "2019-08-05",                  # Civic Holiday, first Monday of August
                          "2019-09-02",                  # Labour Day
                          "2019-10-14",                  # Thanksgiving, second Monday of October
                          "2021-12-27", "2021-12-28"])   # Christmas (Sat) and Boxing Day (Sun) 2021: Mon and Tue
        @test issubset(expected, on)
        @test !(Date(2019, 7, 4) in on) && !(Date(2019, 11, 28) in on)    # US holidays are not Ontario's
        @test !(Date(2007, 2, 19) in M.holiday_dates("ON", Date(2007, 1, 1), Date(2007, 12, 31)))   # no Family Day
    end

    @testset "US federal holidays" begin
        us = M.holiday_dates("US", Date(2021, 1, 1), Date(2022, 1, 31))
        @test Date(2021, 6, 18) in us                   # Juneteenth 2021 (Saturday) observed on Friday 18 June
        @test Date(2021, 12, 31) in us                  # New Year's Day 2022 (Saturday) observed on Friday
        @test Date(2021, 11, 25) in us                  # Thanksgiving, fourth Thursday of November
        @test Date(2021, 5, 31) in us                   # Memorial Day, last Monday of May
        @test !any(year(d) < 1986 && month(d) == 1 && day(d) > 1 for d in
                   M.holiday_dates("US", Date(1985, 1, 1), Date(1985, 12, 31)))   # no MLK Day before 1986
        @test [M.easter(y) for y in (2019, 2024, 2038)] == Date.(["2019-04-21", "2024-03-31", "2038-04-25"])
    end

    @testset "calendar features: time zone and calendar" begin
        # 05:30 UTC on Monday 18 February 2019 is 00:30 EST (Family Day in Ontario) and 23:30 CST on Sunday 17 February
        t = [DateTime(2019, 2, 18, 5, 30)]
        on = M.calendar_features(t; holidays="ON")
        chicago = M.calendar_features(t; timezone="America/Chicago")
        @test on.holiday[1] == 1.0 && dowof(on) == [0]
        @test dowof(chicago) == [6]
        @test M.calendar_features(t).holiday[1] == 1.0  # also Presidents' Day in the US calendar
        @test_throws ArgumentError M.calendar_features(t; holidays="QC")
    end
end

@testset "weather" begin
    @testset "previous 24-hour mean" begin
        temp = DataFrame("time" => DateTime(2000, 1, 1) .+ Hour.(0:47), "A" => collect(0.0:47.0))
        prev = M.previous_mean(temp).A
        @test prev[1] == 0.0                            # no previous hours: its own value
        @test prev[2] == 0.0                            # mean of hour 0
        @test prev[25] == sum(0:23) / 24                # hours 0-23
        @test prev[48] == sum(23:46) / 24
    end

    @testset "previous mean skips missing hours" begin
        temp = DataFrame("time" => DateTime(2000, 1, 1) .+ Hour.(0:3), "A" => [1.0, NaN, 3.0, 5.0])
        @test M.previous_mean(temp).A == [1.0, 1.0, 1.0, 2.0]
    end

    @testset "fill_gaps interpolates the first hours of a gap, then uses the other zones" begin
        t = DateTime(2000, 1, 1) .+ Hour.(0:11)
        a = [0.0, 1.0, NaN, NaN, 4.0, NaN, NaN, NaN, NaN, NaN, 10.0, 11.0]
        b = collect(0.0:11.0) .+ 2.0
        out = M.fill_gaps(DataFrame("time" => t, "A" => a, "B" => b); max_interp_hours=3)
        @test out.A[3:4] ≈ [2.0, 3.0]
        @test out.A[6:8] ≈ [5.0, 6.0, 7.0]              # the first three hours of the five-hour gap
        @test out.A[9:10] ≈ [8.0, 9.0]                  # the rest: B minus A's mean offset (-2) in January
    end

    @testset "read_zonal_temperature, long and wide" begin
        dir = mktempdir()
        long = joinpath(dir, "long.csv")
        open(long, "w") do io
            println(io, "zone,time,T2C")
            for (k, z) in enumerate(M.ZONES), h in 0:2
                println(io, "$z,2000-01-01 0$h:00:00+00:00,$(k + h)")
            end
        end
        temp = M.read_zonal_temperature(long)
        @test names(temp) == ["time"; M.ZONES]
        @test temp.time == DateTime(2000, 1, 1) .+ Hour.(0:2)
        @test temp.K == [11.0, 12.0, 13.0]
        wide = joinpath(dir, "wide.csv")
        open(wide, "w") do io
            println(io, "time,", join(M.ZONES, ","))
            println(io, "2000-01-01T05:00:00-05:00,", join(1:11, ","))
        end
        @test M.read_zonal_temperature(wide).time == [DateTime(2000, 1, 1, 10)]
        # times with no offset, which CSV.jl reads as Durations.Timestamp, not as strings
        for stamp in ("2000-01-01T05:00:00", "2000-01-01 05:00:00")
            open(wide, "w") do io
                println(io, "time,", join(M.ZONES, ","))
                println(io, stamp, ",", join(1:11, ","))
            end
            @test M.read_zonal_temperature(wide).time == [DateTime(2000, 1, 1, 5)]
            open(long, "w") do io
                println(io, "zone,time,T2C")
                println(io, join(("$z,$stamp,1.5" for z in M.ZONES), "\n"))
            end
            @test M.read_zonal_temperature(long).time == [DateTime(2000, 1, 1, 5)]
        end
        @test_throws ArgumentError M.read_zonal_temperature(wide; zones=["A", "Z"])
    end

    @testset "zone and region temperatures" begin
        w = M.read_neighbor_weights()
        cells = unique(M.cell_name.(w.x, w.y))
        df = DataFrame("time" => DateTime(2000, 1, 1) .+ Hour.(0:4))
        for (k, c) in enumerate(cells)
            df[!, c] = 10.0 .+ 0.01 .* k .+ collect(0.0:4.0)
        end
        zones = M.zone_temperature(df, w)
        @test names(zones) == ["time"; unique(w.zone)]
        pooled = M.zone_temperature(df, M.read_neighbor_weights("PJM"))
        @test names(pooled) == ["time", "PJM"]
        @test M.region_temperature(zones, "PJM").PJM ≈ pooled.PJM
        ieso = M.zone_temperature(df, M.read_neighbor_weights("IESO"))
        @test M.region_temperature(zones, "IESO").IESO ≈ ieso[!, 2]
        @test_throws ArgumentError M.region_temperature(select(zones, "time", "ON"), "PJM")
        @test_throws ArgumentError M.read_neighbor_weights("XX")
        uniform = DataFrame("time" => df.time); foreach(c -> uniform[!, c] .= 1.5, cells)
        @test all(Matrix(M.zone_temperature(uniform, w)[!, 2:end]) .≈ 1.5)
    end

    @testset "has_full_year" begin
        t = M.standard_hours(2016)
        temp = DataFrame("time" => t, "A" => ones(8760))
        @test M.has_full_year(temp, 2016)
        temp.A[5] = NaN
        @test !M.has_full_year(temp, 2016)
        @test !M.has_full_year(temp[1:end-1, :], 2016)
    end
end

include("readers.jl")
include("networks.jl")
include("cli.jl")
