# Time conventions and calendar inputs.
#
# Times inside the package are `DateTime`s in UTC, one per hour. sienna_ny's series hold one year of 8,760 UTC hours,
# starting at 00:00 UTC on 1 January, with 29 February removed, relabeled onto the 2019 calendar (`to_sienna_index`).
#
# Day of week and holidays are taken in the region's local time (New York's by default), since load follows local
# schedules; hour and day of year stay in UTC, as in acorn-julia's load model. The holiday flag uses the US federal
# calendar for New York and the US neighbors, and Ontario's public holidays for IESO.

const ZONES = [string(c) for c in "ABCDEFGHIJK"]
const NY_TZ = "America/New_York"
const SIENNA_YEAR = 2019
const DOW_COLUMNS = ["dow_$k" for k in 0:6]          # Monday = 0, local time

# Holidays follow the rules of pandas.tseries.holiday, which the Python version uses: each rule gives one date a
# year, moved by its observance rule, and dates before the rule's first date are dropped.

"""The `n`th `dow` (Dates.Monday, ...) on or after `Date(y, m, d)`."""
nth_weekday(y, m, d, dow, n) = Dates.tonext(Date(y, m, d), dow; same=true) + Week(n - 1)

"""Saturday to the Friday before, Sunday to the Monday after."""
nearest_workday(d::Date) = dayofweek(d) == Saturday ? d - Day(1) : dayofweek(d) == Sunday ? d + Day(1) : d

"""Saturday or Sunday to the following Monday."""
next_monday(d::Date) = dayofweek(d) == Saturday ? d + Day(2) : dayofweek(d) == Sunday ? d + Day(1) : d

"""For the second of two adjacent holidays: Saturday to Monday; Sunday or Monday to Tuesday."""
function next_monday_or_tuesday(d::Date)
    w = dayofweek(d)
    w in (Saturday, Sunday) && return d + Day(2)
    w == Monday && return d + Day(1)
    return d
end

"""Western Easter Sunday, by the anonymous Gregorian algorithm; it gives the same dates as dateutil's `easter`."""
function easter(y::Integer)
    a, b, c = y % 19, y ÷ 100, y % 100
    d, e = b ÷ 4, b % 4
    f = (b + 8) ÷ 25
    g = (b - f + 1) ÷ 3
    h = (19a + b - d - g + 15) % 30
    i, k = c ÷ 4, c % 4
    l = (32 + 2e + 2i - h - k) % 7
    m = (a + 11h + 22l) ÷ 451
    month = (h + l - 7m + 114) ÷ 31
    day = (h + l - 7m + 114) % 31 + 1
    return Date(y, month, day)
end

"""The last Monday before 25 May (18 May when 25 May is itself a Monday)."""
function victoria_day(y)
    d = Date(y, 5, 25)
    k = dayofweek(d) - 1                                   # Monday = 0
    return d - Day(k == 0 ? 7 : k)
end

struct HolidayRule
    name::String
    date::Function           # year -> observed date
    first::Date              # dates before this are dropped
end
HolidayRule(name, date) = HolidayRule(name, date, Date(1, 1, 1))

const US_FEDERAL = [
    HolidayRule("New Year's Day", y -> nearest_workday(Date(y, 1, 1))),
    HolidayRule("Birthday of Martin Luther King, Jr.", y -> nth_weekday(y, 1, 1, Monday, 3), Date(1986, 1, 1)),
    HolidayRule("Washington's Birthday", y -> nth_weekday(y, 2, 1, Monday, 3)),
    HolidayRule("Memorial Day", y -> Dates.toprev(Date(y, 5, 31), Monday; same=true)),
    HolidayRule("Juneteenth National Independence Day", y -> nearest_workday(Date(y, 6, 19)), Date(2021, 6, 18)),
    HolidayRule("Independence Day", y -> nearest_workday(Date(y, 7, 4))),
    HolidayRule("Labor Day", y -> nth_weekday(y, 9, 1, Monday, 1)),
    HolidayRule("Columbus Day", y -> nth_weekday(y, 10, 1, Monday, 2)),
    HolidayRule("Veterans Day", y -> nearest_workday(Date(y, 11, 11))),
    HolidayRule("Thanksgiving Day", y -> nth_weekday(y, 11, 1, Thursday, 4)),
    HolidayRule("Christmas Day", y -> nearest_workday(Date(y, 12, 25))),
]

# Ontario's public holidays, and the Civic Holiday (first Monday in August), which is not a statutory holiday: Ontario
# Demand on it averaged 8% below the other Mondays from 20 July to 20 August in 2003-2019, and was lower in 14 of the
# 17 years. A holiday that falls on a weekend is flagged on the following Monday, the day it is observed; when Christmas
# is observed on a Monday, Boxing Day is flagged on the Tuesday. Family Day starts in 2008.
const ONTARIO = [
    HolidayRule("New Year's Day", y -> next_monday(Date(y, 1, 1))),
    HolidayRule("Family Day", y -> nth_weekday(y, 2, 1, Monday, 3), Date(2008, 1, 1)),
    HolidayRule("Good Friday", y -> easter(y) - Day(2)),
    HolidayRule("Victoria Day", victoria_day),
    HolidayRule("Canada Day", y -> next_monday(Date(y, 7, 1))),
    HolidayRule("Civic Holiday", y -> nth_weekday(y, 8, 1, Monday, 1)),
    HolidayRule("Labour Day", y -> nth_weekday(y, 9, 1, Monday, 1)),
    HolidayRule("Thanksgiving", y -> nth_weekday(y, 10, 1, Monday, 2)),
    HolidayRule("Christmas Day", y -> next_monday(Date(y, 12, 25))),
    HolidayRule("Boxing Day", y -> next_monday_or_tuesday(Date(y, 12, 26))),
]

const HOLIDAY_CALENDARS = Dict("US" => US_FEDERAL, "ON" => ONTARIO)

"""
    holiday_dates(holidays, start, stop)

Dates flagged as holidays from `start` to `stop` (inclusive), sorted, for a calendar in `HOLIDAY_CALENDARS` ("US",
the federal calendar, or "ON", Ontario's).
"""
function holiday_dates(holidays::AbstractString, start::Date, stop::Date)
    haskey(HOLIDAY_CALENDARS, holidays) ||
        throw(ArgumentError("unknown holiday calendar $(repr(holidays)); " *
                            "known: $(sort(collect(keys(HOLIDAY_CALENDARS))))"))
    out = Date[]
    for rule in HOLIDAY_CALENDARS[holidays], y in (year(start) - 1):(year(stop) + 1)
        d = rule.date(y)
        max(start, rule.first) <= d <= stop && push!(out, d)
    end
    return sort!(unique!(out))
end

"""The 8,760 UTC hours of `year` with 29 February removed."""
function standard_hours(year::Integer)
    t = DateTime(year, 1, 1):Hour(1):DateTime(year, 12, 31, 23)
    return [x for x in t if !(month(x) == 2 && day(x) == 29)]
end

"""
    to_sienna_index(df)

Relabel one standard year (8,760 rows of UTC hours) onto sienna_ny's 2019 calendar: the result has a `datetime`
column of 2019's standard hours followed by `df`'s columns other than `time` and `datetime`.
"""
function to_sienna_index(df::AbstractDataFrame)
    nrow(df) == 8760 || throw(ArgumentError("expected 8760 hourly rows, got $(nrow(df))"))
    out = select(df, Not(intersect(names(df), ["time", "datetime"])))
    insertcols!(out, 1, "datetime" => standard_hours(SIENNA_YEAR))
    return out
end

"""
    same_position(times, calendar_year)

Map the hours of one standard year onto the same positions in `calendar_year`'s standard year. Used to give a weather
year the day-of-week and holiday calendar of another year (by default sienna_ny's 2019), so that weekdays line up
with the timestamps sienna_ny assigns.
"""
function same_position(times::AbstractVector{DateTime}, calendar_year::Integer)
    y = year(first(times))
    pos = Dict(t => k for (k, t) in enumerate(standard_hours(y)))
    all(t -> haskey(pos, t), times) ||
        throw(ArgumentError("times are not all in the standard hours of $y (29 February or another year?)"))
    target = standard_hours(calendar_year)
    return [target[pos[t]] for t in times]
end

"""The latest year before `before` with the same calendar as `y`: its 1 January falls on the same weekday, and it is a
leap year exactly when `y` is."""
function same_calendar_year(y::Integer, before::Integer)
    w, leap = dayofweek(Date(y, 1, 1)), isleapyear(y)
    for c in (before - 1):-1:(before - 28)
        dayofweek(Date(c, 1, 1)) == w && isleapyear(c) == leap && return c
    end
    error("no year with the calendar of $y in the 28 years before $before")
end

"""
    local_time(t, tz)

The local time in `tz` of the UTC time `t`. By default TimeZones.jl computes transitions only through 2037, and a zone
with later changes ends at `tz.cutoff` (2038-03-14 for New York). For `t` at or after the cutoff, the offset is taken
from the same date and time in `same_calendar_year(year(t), year(tz.cutoff))`. This puts DST changes on the dates
that the zone's latest rule gives, as Python's zoneinfo (and so pandas) does after 2037, provided that rule was
already in force in that year. In New York, Toronto and Chicago the offsets equal zoneinfo's for every hour from 2038
to 2100.
"""
function local_time(t::DateTime, tz::TimeZone)
    cutoff = tz isa VariableTimeZone ? tz.cutoff : nothing
    if cutoff === nothing || t < cutoff
        return DateTime(astimezone(ZonedDateTime(t, tz"UTC"), tz))
    end
    ref = same_calendar_year(year(t), year(cutoff))
    tr = DateTime(ref, month(t), day(t), hour(t), minute(t), second(t), millisecond(t))
    return t + (DateTime(astimezone(ZonedDateTime(tr, tz"UTC"), tz)) - tr)
end

"""
    calendar_features(times; timezone=NY_TZ, holidays="US")

Calendar inputs for the UTC hours `times`: `time`, then `hour` and `day_of_year` in UTC, day of week one-hot (`dow_0` =
Monday) and a `holiday` flag, the last two in `timezone`. `holidays` is a key of `HOLIDAY_CALENDARS`.
"""
function calendar_features(times::AbstractVector{DateTime}; timezone::AbstractString=NY_TZ,
                           holidays::AbstractString="US")
    haskey(HOLIDAY_CALENDARS, holidays) ||
        throw(ArgumentError("unknown holiday calendar $(repr(holidays)); " *
                            "known: $(sort(collect(keys(HOLIDAY_CALENDARS))))"))
    tz = TimeZone(timezone)
    local_dates = [Date(local_time(t, tz)) for t in times]
    local_dow = dayofweek.(local_dates) .- 1                               # Monday = 0
    hol = isempty(times) ? Set{Date}() : Set(holiday_dates(holidays, minimum(local_dates), maximum(local_dates)))
    out = DataFrame("time" => collect(times), "hour" => hour.(times), "day_of_year" => dayofyear.(times))
    for k in 0:6
        out[!, "dow_$k"] = Float64.(local_dow .== k)
    end
    out[!, "holiday"] = Float64.(in.(local_dates, Ref(hol)))
    return out
end
