<#
.SYNOPSIS
  Run OpenFOAM cases on the Mac mini from this PC.

.DESCRIPTION
  Keep foam.ps1 and foam-remote.sh in the same folder. Run "setup" once.

.EXAMPLE
  .\foam.ps1 setup                              # copy the helper to the Mac (once)
  .\foam.ps1 push   C:\cfd\mySail               # send a case to ~/cases/mySail on the Mac
  .\foam.ps1 run    mySail                      # run ./Allrun there (keeps going if you disconnect)
  .\foam.ps1 run    mySail "simpleFoam"         # or any other command
  .\foam.ps1 run    mySail -Watch               # start it and follow it live
  .\foam.ps1 status mySail                      # running? newest log tail, Mac memory use
  .\foam.ps1 settled mySail                     # stop_when_settled cases: settled yet?
  .\foam.ps1 mpitest mySail                     # which Open MPI settings start a parallel run
  .\foam.ps1 watch  mySail                      # live dashboard: step, iteration, residuals, T (Ctrl+C stops watching, not the job)
  .\foam.ps1 watch  mySail log                  # the raw log stream instead
  .\foam.ps1 stop   mySail
  .\foam.ps1 pull   mySail C:\cfd               # results into C:\cfd\mySail (replaces it; old copy kept as mySail.previous)
  .\foam.ps1 list                               # cases on the Mac
  .\foam.ps1 shell                              # interactive OpenFOAM shell on the Mac
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('setup', 'push', 'run', 'status', 'settled', 'mpitest', 'watch', 'stop', 'pull', 'list', 'shell')]
    [string]$Action,

    [Parameter(Position = 1)] [string]$Target,
    [Parameter(Position = 2)] [string]$Extra,
    [switch]$Watch
)

$Mac = 'andrewcoyle@192.168.100.1'
$Helper = '~/foam-remote.sh'
$ErrorActionPreference = 'Stop'

function Invoke-Mac([string]$Command) {
    ssh $Mac $Command
    if ($LASTEXITCODE -ne 0) { throw "Command on the Mac failed (exit $LASTEXITCODE)." }
}

function Need-Target([string]$What) {
    if (-not $Target) { throw "Give the $What, e.g. .\foam.ps1 $Action <$What>" }
}

switch ($Action) {

    'setup' {
        $local = Join-Path $PSScriptRoot 'foam-remote.sh'
        if (-not (Test-Path $local)) { throw "foam-remote.sh not found next to foam.ps1 ($PSScriptRoot)." }
        scp $local "${Mac}:foam-remote.sh"
        Invoke-Mac "tr -d '\r' < ~/foam-remote.sh > ~/.foam-remote.tmp && mv ~/.foam-remote.tmp ~/foam-remote.sh && chmod +x ~/foam-remote.sh && mkdir -p ~/cases && echo 'Helper installed on the Mac.'"
    }

    'push' {
        Need-Target 'case folder'
        $src    = (Resolve-Path $Target).Path.TrimEnd('\')
        $name   = Split-Path $src -Leaf
        $parent = Split-Path $src -Parent
        $tgz    = Join-Path $env:TEMP "$name.tgz"

        Write-Host "Packing $src ..."
        tar -czf $tgz --exclude='processor*' -C $parent $name
        if ($LASTEXITCODE -ne 0) { throw 'tar failed.' }

        Write-Host 'Copying to the Mac ...'
        Invoke-Mac 'mkdir -p ~/cases'
        scp $tgz "${Mac}:cases/$name.tgz"
        Invoke-Mac "cd ~/cases && tar -xzf $name.tgz && rm $name.tgz && echo 'Case is at ~/cases/$name'"
        Remove-Item $tgz
    }

    'run' {
        Need-Target 'case name'
        if ($Extra) {
            if ($Extra.Contains('"')) { throw 'Use single quotes, not double quotes, inside the command.' }
            Invoke-Mac "$Helper run $Target '$Extra'"
        } else {
            Invoke-Mac "$Helper run $Target"
        }
        if ($Watch) { ssh -t $Mac "$Helper watch $Target" }
    }

    'watch' {
        Need-Target 'case name'
        $mode = if ($Extra -eq 'log') { ' log' } else { '' }
        ssh -t $Mac "$Helper watch $Target$mode"
    }

    'status' { Need-Target 'case name'; Invoke-Mac "$Helper status $Target" }
    'settled' { Need-Target 'case name'; Invoke-Mac "$Helper settled $Target" }
    'mpitest' { Need-Target 'case name'; Invoke-Mac "$Helper mpitest $Target" }
    'stop'   { Need-Target 'case name'; Invoke-Mac "$Helper stop $Target" }
    'list'   { Invoke-Mac "$Helper list" }
    'shell'  { ssh -t $Mac "$Helper shell" }

    'pull' {
        Need-Target 'case name'
        $dest = if ($Extra) { $Extra } else { (Get-Location).Path }
        if (-not (Test-Path $dest)) { New-Item -ItemType Directory -Path $dest | Out-Null }
        $tgz = Join-Path $env:TEMP "$Target-results.tgz"

        Invoke-Mac "$Helper pack $Target"
        Write-Host 'Copying results back ...'
        scp "${Mac}:cases/$Target-results.tgz" $tgz
        # Unpack into an empty folder, then replace the local copy rather than unpacking
        # over it: unpacking over it kept time folders from an older run (a run that
        # stopped early at 4628 came back beside the previous run's 5000).
        $stage = Join-Path $env:TEMP "foam-pull-$Target"
        if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
        New-Item -ItemType Directory -Path $stage | Out-Null
        tar -xzf $tgz -C $stage
        if ($LASTEXITCODE -ne 0) { throw 'Unpacking failed.' }
        Remove-Item $tgz
        Invoke-Mac "rm -f ~/cases/$Target-results.tgz"
        $final = Join-Path $dest $Target
        $previous = "$final.previous"
        if (Test-Path $final) {
            if (Test-Path $previous) { Remove-Item -Recurse -Force $previous }
            Rename-Item $final (Split-Path $previous -Leaf)
        }
        Move-Item (Join-Path $stage $Target) $final
        Remove-Item -Recurse -Force $stage
        Write-Host "Results are in $final"
        if (Test-Path $previous) { Write-Host "(the copy it replaced is in $previous)" }
    }
}
