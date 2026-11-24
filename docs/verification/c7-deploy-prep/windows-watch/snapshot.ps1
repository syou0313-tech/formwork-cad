#requires -Version 5.1
# Read-only evidence. Outputs hashes/counts, never task commands or registry values.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
function Get-Digest($Value) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $json = ConvertTo-Json -InputObject $Value -Depth 20 -Compress
        return [Convert]::ToBase64String($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($json)))
    } finally { $sha.Dispose() }
}
$tasks = @(Get-ScheduledTask | Sort-Object TaskPath,TaskName | ForEach-Object {
    $xml = Export-ScheduledTask -TaskPath $_.TaskPath -TaskName $_.TaskName
    [ordered]@{ Name = $_.TaskPath + $_.TaskName; Hash = Get-Digest $xml }
})
$registry = @(
    'HKCU:\Software\Microsoft\PowerShell',
    'HKCU:\Software\Policies\Microsoft\Windows\PowerShell',
    'HKLM:\SOFTWARE\Microsoft\PowerShell',
    'HKLM:\SOFTWARE\Policies\Microsoft\Windows\PowerShell',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run',
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce'
) | ForEach-Object {
    $path = $_
    $values = @()
    if (Test-Path -LiteralPath $path) {
        $keys = @((Get-Item -LiteralPath $path)) + @(Get-ChildItem -LiteralPath $path -Recurse)
        $values = @($keys | Sort-Object Name | ForEach-Object {
            $key = $_
            $entries = @($key.GetValueNames() | Sort-Object | ForEach-Object {
                [ordered]@{ Name = $_; Kind = [string]$key.GetValueKind($_); Value = $key.GetValue($_) }
            })
            [ordered]@{ Name = $key.Name; Values = $entries }
        })
    }
    [ordered]@{ Path = $path; Keys = $values.Count; Hash = Get-Digest $values }
}
$folders = @(
    (Join-Path $env:USERPROFILE 'Downloads'),
    (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'),
    (Join-Path $env:LOCALAPPDATA 'formwork-cad-watch')
) | ForEach-Object {
    $path = $_
    $exists = Test-Path -LiteralPath $path
    $entries = @()
    if ($exists) {
        $entries = @(Get-ChildItem -LiteralPath $path -Recurse -Force -File | Sort-Object FullName | ForEach-Object {
            [ordered]@{ Path = $_.FullName; Length = $_.Length; LastWriteTimeUtc = $_.LastWriteTimeUtc.ToString('o') }
        })
    }
    [ordered]@{ Path = $path; Exists = $exists; Files = $entries.Count; Hash = Get-Digest $entries }
}
[ordered]@{
    PowerShell = $PSVersionTable.PSVersion.ToString()
    Policies = @(Get-ExecutionPolicy -List | Select-Object Scope,ExecutionPolicy)
    TaskCount = $tasks.Count
    TaskHash = Get-Digest $tasks
    Registry = @($registry)
    Files = @($folders)
} | ConvertTo-Json -Depth 8
