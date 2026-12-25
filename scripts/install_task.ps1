# Registers the "Bindu" scheduled task for the current user.
# Trigger: at log on, 30 s delay. Runs as a normal user, only when logged on.
# `--supervise` restarts Bindu after a crash: the task's own restart settings only cover
# a failed launch. No time limit; works on battery.
# Priority 5 = normal: the default for tasks (7) makes listening lag on a busy laptop.
# -Start also starts it now.

param(
    [string]$Exe = "$env:LOCALAPPDATA\Programs\Bindu\Bindu.exe",
    [switch]$Start
)

if (-not (Test-Path $Exe)) {
    Write-Error "Bindu.exe not found at $Exe. Run scripts\build.bat first."
    exit 1
}

$user = "$env:USERDOMAIN\$env:USERNAME"

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = "PT30S"

$action = New-ScheduledTaskAction -Execute $Exe -Argument "--supervise" -WorkingDirectory (Split-Path $Exe)

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

$settings = New-ScheduledTaskSettingsSet `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -Priority 5 `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName "Bindu" -Trigger $trigger -Action $action `
    -Principal $principal -Settings $settings -Force | Out-Null

Write-Host "Task 'Bindu' registered: starts $Exe 30 s after you log on."

if ($Start) {
    Start-ScheduledTask -TaskName "Bindu"
    Write-Host "Started."
}
