"""Slave volume: master_vol x risk_pct/100 x contract-size ratio, snapped
DOWN to the slave symbol's volume step, clamped to [min, max]. The contract
normalization keeps risk_pct an honest percentage of RISK when the slave
broker's contract spec differs from the master's."""
import math


def compute_slave_volume(master_volume: float, risk_pct: int,
                         master_contract: float, slave_contract: float,
                         vol_min: float, vol_max: float,
                         vol_step: float) -> tuple[float, bool]:
    if master_volume <= 0 or risk_pct <= 0 or master_contract <= 0 \
            or slave_contract <= 0 or vol_step <= 0:
        return 0.0, False
    raw = master_volume * (risk_pct / 100.0) * (master_contract / slave_contract)
    # Snap DOWN to the step grid (never risk more than asked); 1e-9 kills fp dust.
    snapped = math.floor(raw / vol_step + 1e-9) * vol_step
    snapped = round(snapped, 8)
    if snapped < vol_min:
        return vol_min, True
    if snapped > vol_max:
        return vol_max, True
    return snapped, False
