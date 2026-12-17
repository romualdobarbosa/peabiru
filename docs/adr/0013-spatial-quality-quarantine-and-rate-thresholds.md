# Quarantine bad readings and fail the pipeline on rates, not on single readings

GPS noise guarantees some readings outside the city, impossible jumps and off-route points, so failing on any single one would mean a pipeline that never passes. Each failing reading goes to a quarantine table with its reason, and the pipeline fails when the rate for any reason crosses a threshold. Thresholds are calibrated on sample collections and recorded in this ADR once known; the README reports the actual rates.
