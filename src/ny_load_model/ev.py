"""Electric vehicle charging load: not implemented yet.

The EV model is to come from Vivek (as of 2026-12-08 the group is checking on an existing one). Until then a
sienna_ny run keeps its own load_ev_config.csv and load_ev_<year>.csv, which sienna_ny always reads.
"""


def ev_load(*args, **kwargs):
    raise NotImplementedError("the EV load model has not been added yet; keep the run's existing load_ev files")
