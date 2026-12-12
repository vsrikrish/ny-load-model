# The neural networks: multilayer perceptrons, averaged over training seeds.
#
# Each network is acorn-julia's: two hidden layers of 100 ReLU units and a linear output, inputs standardized. Networks
# trained from different random seeds differ (on the 2016 test of the baseline, NYCA error ranged 1.93-2.01% across
# three seeds), so predictions are the mean over seeds.
#
# A saved model is one JSON file, <name>.network.json: the model's kind and fields, and its ensemble (input and output
# names, the mean and scale that standardize each input, and each seed's layers). scripts/export_networks.py writes
# this file from the Python package's pickles.

"""One trained network: `weights[k]` has one row per input of layer `k` and one column per output."""
struct Network
    weights::Vector{Matrix{Float64}}
    biases::Vector{Vector{Float64}}
end

"""Outputs for the standardized inputs `Z` (one row per sample): ReLU on every layer but the last, which is linear."""
function forward(net::Network, Z::AbstractMatrix{Float64})
    H = Z
    n = length(net.weights)
    for k in 1:n
        H = H * net.weights[k] .+ permutedims(net.biases[k])
        k < n && (H = max.(H, 0.0))
    end
    return H
end

"""Networks trained from several seeds on the same standardized inputs; predictions are their mean."""
struct Ensemble
    features::Vector{String}
    targets::Vector{String}
    mean::Vector{Float64}
    scale::Vector{Float64}
    networks::Vector{Network}
end

"""
    predict(e::Ensemble, X)

The ensemble's mean prediction for the inputs `X` (a table with a column per feature, in any order): a DataFrame with
one column per target.
"""
function predict(e::Ensemble, X::AbstractDataFrame)
    isempty(e.networks) && error("the ensemble has no trained networks")
    Z = (Matrix{Float64}(X[!, e.features]) .- permutedims(e.mean)) ./ permutedims(e.scale)
    P = sum(forward(net, Z) for net in e.networks) ./ length(e.networks)
    return DataFrame(P, e.targets)
end

as_matrix(rows) = Matrix{Float64}(permutedims(reduce(hcat, [Float64.(r) for r in rows])))

function ensemble_from_dict(d)
    networks = [Network([as_matrix(l["weights"]) for l in n["layers"]],
                        [Float64.(l["biases"]) for l in n["layers"]]) for n in d["networks"]]
    return Ensemble(String.(d["features"]), String.(d["targets"]), Float64.(d["mean"]), Float64.(d["scale"]),
                    networks)
end

ensemble_dict(e::Ensemble) = Dict(
    "features" => e.features, "targets" => e.targets, "mean" => e.mean, "scale" => e.scale,
    "networks" => [Dict("layers" => [Dict("weights" => [collect(r) for r in eachrow(W)], "biases" => b)
                                     for (W, b) in zip(n.weights, n.biases)]) for n in e.networks])
