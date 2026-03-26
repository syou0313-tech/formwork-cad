
$ports = @(3000, 3001, 3002, 3003)
foreach ($port in $ports) {
    Write-Host "Checking port $port..."
    $connections = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($connections) {
        foreach ($conn in $connections) {
            $pid_val = $conn.OwningProcess
            if ($pid_val -ne 0) {
                Write-Host "Found process $pid_val on port $port. Killing..."
                try {
                    Stop-Process -Id $pid_val -Force -ErrorAction SilentlyContinue
                    Write-Host "Successfully killed process $pid_val."
                } catch {
                    Write-Host "Failed to kill process $pid_val. It might be already gone or access denied."
                }
            }
        }
    } else {
        Write-Host "Port $port is free."
    }
}
Write-Host "Cleanup completed."
