# Archived outputs before decision D1

These files are the frozen analysis outputs produced by commit 361b2ad, **before** the drift monitor was restricted to promised escalations (decision D1 in PLAN.md).
In that code the CUSUM was also updated by completed background escalations. They are kept unchanged for comparison; see `../monitor_sensitivity.csv` for the old-vs-new values of the affected quantities.
Only the promise-lane variants (DIA+G = `dia` and its ablations) can differ; the hard-path results and the default DIA (`hfb_safe`) do not use the monitor.
