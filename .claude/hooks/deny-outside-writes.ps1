# PreToolUse hook: deny file edits outside the project directory.
# Reads the hook payload (JSON) from stdin; prints a "deny" decision when the target path is outside.

$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$path = $payload.tool_input.file_path
if (-not $path) { $path = $payload.tool_input.notebook_path }
if (-not $path) { exit 0 }

$root = [IO.Path]::GetFullPath($env:CLAUDE_PROJECT_DIR).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
$target = [IO.Path]::GetFullPath([IO.Path]::Combine($env:CLAUDE_PROJECT_DIR, $path))

# Windows paths are case-insensitive.
if (-not $target.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
    @{
        hookSpecificOutput = @{
            hookEventName            = 'PreToolUse'
            permissionDecision       = 'deny'
            permissionDecisionReason = "Writing outside the project directory is not allowed: $target"
        }
    } | ConvertTo-Json -Depth 3 -Compress
}
exit 0
