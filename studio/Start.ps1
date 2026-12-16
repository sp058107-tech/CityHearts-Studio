$roots = @("$env:USERPROFILE\miniconda3", "$env:LOCALAPPDATA\miniconda3", "$env:ProgramData\miniconda3", "$env:USERPROFILE\anaconda3", "$env:ProgramData\anaconda3", $env:CONDA_PREFIX) | Where-Object { $_ }
$envs = @($env:CONDA_PREFIX, "$env:USERPROFILE\.conda\envs\mica") + @($roots | ForEach-Object { Join-Path $_ 'envs\mica' })
$envs = @($envs | Where-Object { $_ -and (Test-Path (Join-Path $_ 'python.exe')) })
if (!$envs.Count) { Add-Type -AssemblyName System.Windows.Forms; $d=New-Object Windows.Forms.FolderBrowserDialog; $d.Description='Select the existing mica environment folder'; if ($d.ShowDialog() -ne 'OK') { exit 1 }; $envs=@($d.SelectedPath) }
foreach ($e in $envs) { if (!(Test-Path "$e\python.exe")) { continue }; $old=$env:PATH; $env:PATH="$e;$e\Library\bin;$e\Scripts;$old"; & "$e\python.exe" -c 'import torch, tkinter, PIL, numpy' 2>$null; if ($LASTEXITCODE -eq 0) { if (Test-Path "$e\pythonw.exe") { Start-Process -FilePath "$e\pythonw.exe" -ArgumentList ('"' + "$PSScriptRoot\studio.py" + '"') -WorkingDirectory $PSScriptRoot; exit 0 }; & "$e\python.exe" "$PSScriptRoot\studio.py"; exit $LASTEXITCODE }; $env:PATH=$old }
Write-Host 'No usable Python environment found.'; exit 1
