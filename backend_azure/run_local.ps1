# Cargar variables desde local.env
Get-Content .\local.env | ForEach-Object {
    if ($_ -match "^\s*#") { return }
    if ($_ -match "^\s*$") { return }
    $name, $value = $_ -split "=", 2
    [System.Environment]::SetEnvironmentVariable($name.Trim(), $value.Trim(), "Process")
}

$env:FLASK_APP="app.py"
flask run
