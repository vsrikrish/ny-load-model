"""
    NYLoadModel

Hourly electricity load for New York's 11 NYISO zones, and for its neighbors, from weather. This is the Julia port of
the Python package `ny_load_model`, made one module at a time. It contains the modules included below; the baseline
and building networks are in the Python package only.
"""
module NYLoadModel

using CSV
using DataFrames
using Dates
using LinearAlgebra
using Parquet2
using Statistics
using TimeZones

include("timefeatures.jl")
include("weather.jl")
include("series.jl")

# load readers, one module per source
include("nyiso.jl")
include("isone.jl")
include("ieso.jl")
include("pjm.jl")
include("ferc714.jl")

end
