<#
.SYNOPSIS
    Compute work time from entry/exit CSV records (PowerShell version).

.DESCRIPTION
    Reads a CSV file with columns
        datetime,direction
    (the former "place" column is no longer required and is ignored).
    The `datetime` field uses the format dd.MM.yyyy HH:mm and
    `direction` contains "p\u0159\xedchod" for arrivals and "odchod" for
departures.

    Multiple in/out pairs per day are permitted; only the intervals between an
    arrival and the following departure are counted. Unmatched records generate
    warnings on stderr.

    You may restrict the calculation to a date range with -Start and -End. If
    the -Log parameter is provided, the same summary is also saved to a text
    file.

.PARAMETER Input
    Path to the CSV file containing the records. This parameter is mandatory.

.PARAMETER Start
    Optional start date (inclusive) to filter records. Accepts any value that
    [datetime] can parse (e.g. '2026-02-01').

.PARAMETER End
    Optional end date (inclusive) to filter records.

.PARAMETER Log
    Optional path to a text file where the output will be written. If omitted,
    output is only printed to the console.

.EXAMPLE
    .\calculate_work_time.ps1 -Input zaznamy_pruchodu.csv

    Calculates totals for the entire file.

.EXAMPLE
    .\calculate_work_time.ps1 -Input zaznamy_pruchodu.csv -Start 2026-02-01 -End 2026-02-28 -Log report.txt

    Restricts to February 2026 and writes the summary to report.txt.

    The automatically generated log file uses a `.txt` extension.
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [Alias('i')]
    [string]$InputFile,

    [datetime]$Start,
    [datetime]$End,

    [string]$Log
)

function Format-Timespan {
    param([TimeSpan]$ts)
    $hours = [math]::Floor($ts.TotalHours)
    $minutes = $ts.Minutes
    return "${hours}h ${minutes}m"
}

# read and parse records
$records = Import-Csv -Path $InputFile | ForEach-Object {
    try {
        $ts = [datetime]::ParseExact($_.datetime, 'dd.MM.yyyy HH:mm', $null)
    } catch {
        Write-Warning "Skipping malformed datetime '$($_.datetime)'"
        return
    }
    [pscustomobject]@{
        Timestamp = $ts
        Direction = $_.direction.Trim().ToLower()
    }
} | Sort-Object Timestamp

if (-not $records) {
    Write-Error "no records found in file"
    exit 1
}

# filter by date range
if ($Start) { $startDate = $Start.Date }
if ($End)   { $endDate   = $End.Date }

$records = $records | Where-Object {
    $d = $_.Timestamp.Date
    if ($Start -and $d -lt $startDate) { return $false }
    if ($End   -and $d -gt $endDate)   { return $false }
    return $true
}

if (-not $records) {
    Write-Error "no records in the specified period"
    exit 1
}

# compute durations per day
$perDay = @{}
$perDayAway = @{}
$perDayNet = @{}
$perDayGap = @{}
$perDayNetAfter = @{}
$perDayExtra = @{}

# group records by calendar date
$groups = $records | Group-Object { $_.Timestamp.Date }
foreach ($grp in $groups) {
    $day = [datetime]$grp.Name
    $items = $grp.Group

    # identify first arrival and last exit for this day
    $firstArrivalObj = $items | Where-Object { $_.Direction -match '^(p|př)' } | Select-Object -First 1
    $lastExitObj = $items | Where-Object { $_.Direction -match '^o' } | Select-Object -Last 1
    if (-not $firstArrivalObj -or -not $lastExitObj) {
        # nothing useful for this day
        continue
    }
    $firstArrival = $firstArrivalObj.Timestamp
    $lastExit = $lastExitObj.Timestamp

    # compute total on-site work time by pairing arrivals/departures
    # (we still calculate this so away-time = span - work, but the "work"
    # value itself is not shown: the report will display the gross span.)
    $work = [timespan]::Zero
    $currentStart = $null
    foreach ($rec in $items) {
        if ($rec.Direction -match '^(p|př)') {
            if ($currentStart) {
                Write-Warning "arrival at $currentStart without matching departure"
            }
            $currentStart = $rec.Timestamp
        } elseif ($rec.Direction -match '^o') {
            if (-not $currentStart) {
                Write-Warning "departure at $($rec.Timestamp) without previous arrival"
                continue
            }
            $work += ($rec.Timestamp - $currentStart)
            $currentStart = $null
        }
    }
    if ($currentStart) {
        Write-Warning "day $($day.ToString('yyyy-MM-dd')) ended with open arrival at $currentStart, ignoring it"
    }

    # gross span from first arrival to last exit
    $span = $lastExit - $firstArrival
    $perDay[$day.ToString('yyyy-MM-dd')] = $span

    # away time is the gap inside that span minus work
    $away = $span - $work
    if ($away -lt [timespan]::Zero) { $away = [timespan]::Zero }
    $perDayAway[$day.ToString('yyyy-MM-dd')] = $away

    # net work time defined as span minus away (equivalent to $work)
    $net = $span - $away
    $perDayNet[$day.ToString('yyyy-MM-dd')] = $net

    # check legal minimum of 30 minutes pause
    $minPause = [timespan]::FromMinutes(30)
    if ($away -lt $minPause) {
        $gap = $minPause - $away
    } else {
        $gap = [timespan]::Zero
    }
    $perDayGap[$day.ToString('yyyy-MM-dd')] = $gap

    # net after deduction
    $netAfter = ($net - $gap)
    $perDayNetAfter[$day.ToString('yyyy-MM-dd')] = $netAfter

    # extra beyond 8h threshold
    $threshold = [timespan]::FromHours(8)
    if ($netAfter -gt $threshold) {
        $perDayExtra[$day.ToString('yyyy-MM-dd')] = $netAfter - $threshold
    } else {
        $perDayExtra[$day.ToString('yyyy-MM-dd')] = [timespan]::Zero
    }
}

# prepare output lines
$lines = @()
$lines += "Date`t`tGross time`tAway time`tNet time`tGap time`tNet after"
$grandWork = [timespan]::Zero
$grandAway = [timespan]::Zero
$grandNet = [timespan]::Zero
$grandGap = [timespan]::Zero
$grandNetAfter = [timespan]::Zero
foreach ($key in ((($perDay.Keys + $perDayAway.Keys + $perDayNet.Keys + $perDayGap.Keys + $perDayNetAfter.Keys) | Sort-Object -Unique))) {
    $td = if ($perDay.ContainsKey($key)) { $perDay[$key] } else { [timespan]::Zero }
    $away = if ($perDayAway.ContainsKey($key)) { $perDayAway[$key] } else { [timespan]::Zero }
    $net = if ($perDayNet.ContainsKey($key)) { $perDayNet[$key] } else { [timespan]::Zero }
    $gap = if ($perDayGap.ContainsKey($key)) { $perDayGap[$key] } else { [timespan]::Zero }
    $netAfter = if ($perDayNetAfter.ContainsKey($key)) { $perDayNetAfter[$key] } else { [timespan]::Zero }
    $lines += "${key}`t$(Format-Timespan $td)`t$(Format-Timespan $away)`t$(Format-Timespan $net)`t$(Format-Timespan $gap)`t$(Format-Timespan $netAfter)"
    $grandWork += $td
    $grandAway += $away
    $grandNet += $net
    $grandGap += $gap
    $grandNetAfter += $netAfter
}
$grandExtra = [timespan]::Zero
foreach ($k in $perDayExtra.Keys) { $grandExtra += $perDayExtra[$k] }

# insert extra work line before totals
$lines += "Extra work:`t$(Format-Timespan $grandExtra)"
$lines += '---'
$lines += "Total work:`t$(Format-Timespan $grandWork)`tTotal away:`t$(Format-Timespan $grandAway)`tTotal net:`t$(Format-Timespan $grandNet)`tTotal gap:`t$(Format-Timespan $grandGap)`tTotal net after:`t$(Format-Timespan $grandNetAfter)"

# print
$lines | ForEach-Object { Write-Output $_ }

# if no log path was supplied, create one automatically
if (-not $Log) {
    try {
        $base = [System.IO.Path]::GetFileNameWithoutExtension($InputFile)
        $ts = (Get-Date).ToString('yyyyMMdd_HHmmss')
        # use .txt extension per user request
        $Log = "$base`_$ts.txt"
    } catch {
        Write-Warning "could not generate automatic log filename, proceeding without log"
        $Log = $null
    }
}

# optional log
if ($Log) {
    try {
        $lines | Out-File -FilePath $Log -Encoding utf8
    } catch {
        Write-Error "error writing log file: $_"
        exit 1
    }
}
