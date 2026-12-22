# Manual localhost smoke test. Creates a fresh evaluation user in the configured database.
$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:8000'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body '{"city":"Bangalore","diet":"veg","allergens":[],"budget":500}'
$headers = @{
    Authorization = "Bearer $($session.token)"
    Accept = 'application/json, text/event-stream'
}
$rpc = @{ Uri = "$base/mcp"; Method = 'Post'; Headers = $headers; ContentType = 'application/json'; MaximumRedirection = 0 }

function Invoke-TwiggyTool([string]$ToolName, [hashtable]$Arguments) {
    $body = @{
        jsonrpc = '2.0'; id = [guid]::NewGuid().ToString(); method = 'tools/call'
        params = @{ name = $ToolName; arguments = $Arguments }
    } | ConvertTo-Json -Depth 8 -Compress
    $response = Invoke-RestMethod @rpc -Body $body
    if ($response.error -or -not $response.result.structuredContent) { throw "RPC failed: $ToolName" }
    if ($response.result.isError) { throw $response.result.structuredContent.error.code }
    return $response.result.structuredContent
}

try {
    $init = Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"twiggy-check","version":"1"}}}'
    if (-not $init.result.capabilities.tools) { throw 'Tools not negotiated' }
    $headers['MCP-Protocol-Version'] = $init.result.protocolVersion
    Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","method":"notifications/initialized"}' | Out-Null
    $discovery = Invoke-RestMethod @rpc -Body '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
    $discovery.result.tools.name
    $menu = Invoke-TwiggyTool 'get_menu' @{ restaurant_id = 'R001'; is_open = $true }
    if ('D0001' -notin $menu.dishes.id) { throw 'Expected test dish unavailable' }
    Invoke-TwiggyTool 'add_to_cart' @{ dish_id = 'D0001'; quantity = 1 } | Out-Null
    $preview = Invoke-TwiggyTool 'preview_order' @{ max_total = 500 }
    $preview | Select-Object -Property * -ExcludeProperty confirmation_id | ConvertTo-Json -Depth 8
    if ((Read-Host 'Type PLACE to submit this simulated order, or Enter to stop') -ceq 'PLACE') {
        $order = Invoke-TwiggyTool 'place_order' @{ confirmation_id = $preview.confirmation_id }
        Invoke-TwiggyTool 'track_order' @{ order_id = $order.id } | ConvertTo-Json -Depth 8
    }
} finally {
    Remove-Variable session,headers,rpc,preview -ErrorAction SilentlyContinue
}
