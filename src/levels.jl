# The electrification level: how much of the full-adoption building load a scenario takes, by sector and zone.
#
# A level of 1 means every building in the NYISO region has the upgrade package. The level for a model year is set by
# the scenario: a faster pace of electrification is a higher level reached by that year. Levels can be one number per
# sector or one per zone, and `calibrate_levels` derives them from target annual increments (for example the EFS
# electrification scenarios behind a GenX case, which use 2012 weather, so calibrate in the 2012 weather year).
#
# Levels are a Dict from zone to level; full-adoption load is a table with `time` and one column per zone.

"""The same level in every zone."""
statewide(level::Real, zones=ZONES) = Dict(z => Float64(level) for z in zones)

zone_columns(df) = [c for c in names(df) if c != "time"]

"""
    calibrate_levels(full_adoption, target_twh)

Levels that make the annual increment equal the target. `full_adoption` is hourly load at full adoption (MW) by zone,
for one year of the calibration weather. `target_twh` is a number (statewide TWh: one level for every zone) or a Dict
of TWh by zone (one level per zone; zones not given keep level 0).
"""
function calibrate_levels(full_adoption::AbstractDataFrame, target_twh)
    zones = zone_columns(full_adoption)
    energy = Dict(z => sum(full_adoption[!, z]) / 1e6 for z in zones)     # MWh -> TWh
    if target_twh isa Real
        total = sum(values(energy))
        total > 0 || throw(ArgumentError("full-adoption energy is not positive"))
        return statewide(target_twh / total, zones)
    end
    target = Dict(z => Float64(get(target_twh, z, 0.0)) for z in zones)
    bad = [z for z in zones if target[z] > 0 && energy[z] <= 0]
    isempty(bad) || throw(ArgumentError("zones $bad have a target but no full-adoption energy"))
    return Dict(z => energy[z] > 0 ? target[z] / energy[z] : 0.0 for z in zones)
end

"""Hourly load (MW) at the given levels (zones without a level get 0)."""
function apply_levels(full_adoption::AbstractDataFrame, levels::AbstractDict)
    out = copy(full_adoption)
    for z in zone_columns(out)
        out[!, z] = out[!, z] .* get(levels, z, 0.0)
    end
    return out
end
