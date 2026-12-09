$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$runtime = Join-Path $project 'instance/mysql-runtime'
$data = Join-Path $project 'instance/mysql-local-data'
$connection = Join-Path $project 'instance/local-env.ps1'
$port = 3316

if (-not (Test-Path -LiteralPath $connection) -or -not (Test-Path -LiteralPath (Join-Path $data 'mysql.ibd'))) {
    throw 'This workspace needs an initialized local MySQL database.'
}
$installations = @(Get-ChildItem -LiteralPath $runtime -Directory -Filter 'mysql-*-winx64')
if ($installations.Count -ne 1) {
    throw 'Expected one portable MySQL installation in instance/mysql-runtime.'
}
$base = $installations[0].FullName
$serverBinary = Join-Path $base 'bin/mysqld.exe'
$log = Join-Path $runtime 'server.log'
$pidFile = Join-Path $runtime 'mysql.pid'

function Test-LocalMySQLPort {
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $client.Connect('127.0.0.1', $port)
        return $true
    } catch [Net.Sockets.SocketException] {
        return $false
    } finally {
        $client.Dispose()
    }
}

if (Test-Path -LiteralPath $pidFile) {
    $serverPid = (Get-Content -LiteralPath $pidFile -TotalCount 1).Trim()
    $runningServer = if ($serverPid -match '^\d+$') { Get-Process -Id ([int]$serverPid) -ErrorAction SilentlyContinue }
    if ($runningServer -and $runningServer.ProcessName -eq 'mysqld' -and (Test-LocalMySQLPort)) {
        Write-Output "MySQL is already running on 127.0.0.1:$port."
        exit
    }
}
if (Test-LocalMySQLPort) {
    throw "Port $port already has a listener. Check the local MySQL instance before starting another."
}
$serverArguments = @(
    '--no-defaults', ('--basedir="{0}"' -f $base), ('--datadir="{0}"' -f $data),
    '--bind-address=127.0.0.1', "--port=$port", '--mysqlx=OFF',
    ('--log-error="{0}"' -f $log), ('--pid-file="{0}"' -f $pidFile)
)
$server = Start-Process -FilePath $serverBinary -ArgumentList $serverArguments -WindowStyle Hidden -PassThru
for ($attempt = 0; $attempt -lt 24 -and -not $server.HasExited; $attempt++) {
    if (Test-LocalMySQLPort) {
        Write-Output "MySQL is listening on 127.0.0.1:$port."
        exit
    }
    Start-Sleep -Milliseconds 250
}
throw 'MySQL startup could not be confirmed. See instance/mysql-runtime/server.log.'
