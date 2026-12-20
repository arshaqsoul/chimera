# Keeps Chimera fetching and analysing on a schedule (see chimera.toml). Register with Task Scheduler "At log on".
Set-Location "$PSScriptRoot\.."
.\.venv\Scripts\chimera daemon
