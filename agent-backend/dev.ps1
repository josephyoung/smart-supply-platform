param([string]$Bin='E:\python\condaEnv\dano-backend\Library\bin',[int]$Port=55446)
$ErrorActionPreference = 'Stop'
$state = Join-Path $PSScriptRoot '.runtime'
New-Item -ItemType Directory -Path $state -Force | Out-Null
$cluster = Join-Path $state 'data'
$secret = Join-Path $state 'secret'
if (!(Test-Path $secret)) { [IO.File]::WriteAllText($secret,[guid]::NewGuid().ToString('N')) }
if (!(Test-Path (Join-Path $cluster 'PG_VERSION'))) {
  & "$Bin/initdb.exe" -D $cluster -U local_supply --encoding=UTF8 --locale=C --auth=scram-sha-256 "--pwfile=$secret"
  if ($LASTEXITCODE) { throw 'initdb failed' }
}
& "$Bin/pg_ctl.exe" status -D $cluster *> $null
if ($LASTEXITCODE) {
  & "$Bin/pg_ctl.exe" start -D $cluster -l (Join-Path $state 'postgres.log') -o "-p $Port -h 127.0.0.1" -w
  if ($LASTEXITCODE) { throw 'pg_ctl failed' }
}
$env:PGPASSWORD = [IO.File]::ReadAllText($secret).Trim()
$env:PGUSER = 'local_supply'
$env:PGHOST = '127.0.0.1'
$env:PGPORT = "$Port"
$env:PGDATABASE = 'postgres'
foreach ($name in @('agent_supply','agent_supply_test')) {
  $exists = & "$Bin/psql.exe" -Atc "SELECT 1 FROM pg_database WHERE datname='$name'"
  if ($LASTEXITCODE) { throw 'psql failed' }
  if (!$exists) {
    & "$Bin/createdb.exe" $name
    if ($LASTEXITCODE) { throw 'createdb failed' }
  }
}
$env:SUPPLY_DSN = 'dbname=agent_supply'
$env:SUPPLY_TEST_DSN = 'dbname=agent_supply_test'
$tokenFile = Join-Path $state 'admin'
if (!(Test-Path $tokenFile)) { [IO.File]::WriteAllText($tokenFile,[guid]::NewGuid().ToString('N')) }
$env:SUPPLY_ADMIN_TOKEN = [IO.File]::ReadAllText($tokenFile).Trim()
$env:PATH = "$Bin;$env:PATH"
