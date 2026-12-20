# One command for the PhD scout: fetch supervisors' papers, rank them by domain, save everything to profiles\default\data\scout-report.txt
Set-Location "$PSScriptRoot\.."
$out = "profiles\default\data\scout-report.txt"
"Chimera scout report $(Get-Date -Format s)" | Out-File $out -Encoding utf8
foreach ($step in @(@("sync"), @("match", "--domain", "health", "-n", "8"), @("match", "--domain", "iot", "-n", "8"), @("match", "--domain", "agriculture", "-n", "8"))) {
  "`n===== chimera scout $($step -join ' ') =====" | Tee-Object -FilePath $out -Append
  & .\.venv\Scripts\chimera scout @step 2>&1 | Tee-Object -FilePath $out -Append
}
Write-Host "`nSaved to $out. Tell Claude it is done."
